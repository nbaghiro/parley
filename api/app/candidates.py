"""Candidates: a person in a search, and the recruiter's approve, skip and undo decisions.

The person and people cards, the Planner's tools and the search workflow all come through here,
so a decision made on a card and one made in chat are checked and recorded the same way. Stages
change only through `app.stage.set_stage`.

- `score(...)` stores a candidate's verdicts and the fit they give against the rubric, so the
  pipeline sorts on an index; `rescore(...)` recomputes every fit when the rubric changes.
- `propose(...)` is what happens to a new candidate at or above the fit line: a `person`
  decision under Review everything and Approve intros, or approval under Autopilot.
- `decide(...)` approves, skips or undoes. Approving resolves the person decision and starts
  the candidate's workflow; moving someone back from approved cancels what hadn't gone and
  stops their workflow.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, scoring, signals
from app.activity import Actor
from app.people import engaged
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.shapes import Brief, Verdict, dump, effective_rules
from app.stage import set_stage
from app.tables import Candidate, Decision, Message, Person, Search, User

Choice = Literal["approve", "skip", "undo"]
TARGET: dict[Choice, Literal["approved", "skipped", "new"]] = {
    "approve": "approved",
    "skip": "skipped",
    "undo": "new",
}
FROM: dict[Choice, frozenset[str]] = {
    "approve": frozenset({"new", "skipped"}),
    "skip": frozenset({"new", "approved"}),
    "undo": frozenset({"approved", "skipped"}),
}
STAGE_WORDS = {
    "new": "waiting for a decision",
    "approved": "approved",
    "skipped": "skipped",
    "contacted": "already contacted",
    "replied": "already in conversation",
    "interested": "already interested",
    "declined": "declined",
    "handed_off": "handed to you",
}
VERB_WORDS = {"approve": "approved", "skip": "skipped", "undo": "moved back"}
CANDIDATE_WORKFLOW = "CandidateWorkflow"


def parse_id(raw: object) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise CardNotFound from None


async def owned(
    session: AsyncSession, user: User, candidate_id: object
) -> tuple[Candidate, Person, Search]:
    """The candidate, their person row and the search, when they belong to `user`. Raises
    `CardNotFound`."""
    found = (
        await session.execute(
            select(Candidate, Person, Search)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.id == parse_id(candidate_id), Candidate.user_id == user.id)
        )
    ).first()
    if found is None:
        raise CardNotFound
    return found[0], found[1], found[2]


def ids_from(args: dict[str, object]) -> list[uuid.UUID]:
    """`candidate_id` or `candidate_ids` from an action's arguments."""
    raw: list[object] = []
    if "candidate_ids" in args:
        many = args["candidate_ids"]
        if not isinstance(many, list):
            raise BadArgs("candidate_ids is a list of candidate ids.")
        raw.extend(many)
    if "candidate_id" in args:
        raw.append(args["candidate_id"])
    if not raw:
        raise BadArgs("Say which people: candidate_id, or candidate_ids for several.")
    if len(raw) > 100:
        raise BadArgs("Choose up to 100 people at a time.")
    try:
        return list(dict.fromkeys(uuid.UUID(str(r)) for r in raw))
    except ValueError:
        raise BadArgs("That isn't a candidate id.") from None


async def in_search(
    session: AsyncSession, search: Search, ids: Sequence[uuid.UUID]
) -> list[tuple[Candidate, Person]]:
    rows = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id, Candidate.id.in_(ids))
        )
    ).all()
    if len(rows) != len(set(ids)):
        raise CardNotFound
    order = {cid: i for i, cid in enumerate(ids)}
    return sorted(((c, p) for c, p in rows), key=lambda x: order[x[0].id])


# --- scoring ---------------------------------------------------------------------------------


def score(candidate: Candidate, verdicts: Sequence[Verdict], brief: Brief) -> int | None:
    """Store the verdicts and the fit they give."""
    candidate.verdicts = dump(list(verdicts))
    candidate.fit = scoring.fit(list(verdicts), brief.rubric.value)
    return candidate.fit


async def rescore(session: AsyncSession, search: Search) -> int:
    """Recompute every candidate's fit from their verdicts (the rubric changed). Returns how
    many fits changed."""
    brief = Brief.model_validate(search.brief)
    changed = 0
    rows = (await session.scalars(select(Candidate).where(Candidate.search_id == search.id))).all()
    for c in rows:
        value = scoring.fit(scoring.verdicts_of(c.verdicts), brief.rubric.value)
        if value != c.fit:
            c.fit = value
            changed += 1
    await session.flush()
    return changed


IN_OUTREACH = ("approved", "contacted", "replied", "interested")


async def in_outreach(session: AsyncSession, search_id: uuid.UUID) -> int:
    """People in outreach in this search, plus those waiting for the recruiter's approval."""
    await session.flush()
    working = await session.scalar(
        select(func.count())
        .select_from(Candidate)
        .where(Candidate.search_id == search_id, Candidate.stage.in_(IN_OUTREACH))
    )
    awaiting = await session.scalar(
        select(func.count())
        .select_from(Decision)
        .where(
            Decision.search_id == search_id, Decision.kind == "person", Decision.status == "open"
        )
    )
    return int(working or 0) + int(awaiting or 0)


def is_proposed(candidate: Candidate, brief: Brief) -> bool:
    return scoring.proposed(candidate.stage, candidate.fit, brief.line.value)


async def propose(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    person: Person,
    *,
    run_id: uuid.UUID | None = None,
) -> Literal["asked", "approved", "waiting", "below"]:
    """A new candidate at or above the fit line: ask the recruiter, or approve them under
    Autopilot. Autopilot keeps about `target` people in outreach: past it, the person stays
    `new` ("waiting") and the search workflow approves them when the pipeline has room."""
    brief = Brief.model_validate(search.brief)
    if not is_proposed(candidate, brief):
        return "below"
    rules = effective_rules(user.rules, search.rules)
    if rules.autonomy == "autopilot" and person.do_not_contact is None:
        if await in_outreach(session, search.id) >= rules.target:
            return "waiting"
        await approve(session, search, candidate, person, actor="parley", why="Autopilot")
        return "approved"
    await decisions.ask(
        session,
        user_id=user.id,
        kind="person",
        workflow_id=signals.search_workflow(search.id),
        key=f"person:{candidate.id}",
        search_id=search.id,
        candidate_id=candidate.id,
    )
    return "asked"


# --- decisions -------------------------------------------------------------------------------


async def approve(
    session: AsyncSession,
    search: Search,
    candidate: Candidate,
    person: Person,
    *,
    actor: Actor,
    why: str,
    run_id: uuid.UUID | None = None,
) -> bool:
    """Approve one candidate and start their workflow."""
    changed = await set_stage(
        session, candidate, "approved", actor=actor, why=why, name=person.name, run_id=run_id
    )
    if changed:
        engaged(person)
        signals.start(
            session,
            CANDIDATE_WORKFLOW,
            signals.candidate_workflow(candidate.id),
            {"candidate_id": str(candidate.id)},
        )
    return changed


async def decide(
    session: AsyncSession,
    search: Search,
    people: Sequence[tuple[Candidate, Person]],
    choice: Choice,
    *,
    actor: Actor,
    why: str,
    run_id: uuid.UUID | None = None,
) -> int:
    """Approve, skip or undo every candidate, all or none. Returns how many changed. Raises
    `ActionRefused`, naming the person, when one of them can't make the move."""
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    target = TARGET[choice]
    for c, p in people:
        if c.stage != target and c.stage not in FROM[choice]:
            raise ActionRefused(
                f"{p.name} is {STAGE_WORDS[c.stage]}, so they can't be {VERB_WORDS[choice]}."
            )
        if choice == "approve" and p.do_not_contact is not None:
            raise ActionRefused(f"{p.name} is on your never-contact list.")
    changed = 0
    for c, p in people:
        was = c.stage
        open_ = await decisions.open_one(
            session, user_id=search.user_id, kind="person", candidate_id=c.id
        )
        if open_ is not None and choice != "undo":
            await decisions.resolve(session, open_, {"approve": choice == "approve"})
        if choice == "approve":
            moved = await approve(session, search, c, p, actor=actor, why=why, run_id=run_id)
        else:
            moved = await set_stage(
                session, c, target, actor=actor, why=why, name=p.name, run_id=run_id
            )
        if not moved:
            continue
        changed += 1
        if was == "approved":
            await drop_unsent(session, c, why=why)
        if choice == "undo":
            await _ask_again(session, search, c)
    if changed:
        signals.queue(session, signals.search_workflow(search.id), "pipeline_changed")
    return changed


async def _ask_again(session: AsyncSession, search: Search, c: Candidate) -> None:
    """Moved back to review: a fresh person decision, so it's in Needs you again."""
    brief = Brief.model_validate(search.brief)
    if not is_proposed(c, brief):
        return
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    await decisions.ask(
        session,
        user_id=search.user_id,
        kind="person",
        workflow_id=signals.search_workflow(search.id),
        key=f"person:{c.id}:{stamp}",
        search_id=search.id,
        candidate_id=c.id,
    )


async def drop_unsent(session: AsyncSession, c: Candidate, *, why: str) -> int:
    """A candidate moved back from approved keeps nothing waiting to go: drafts and approved
    messages are cancelled, their decisions withdrawn and the workflow stopped."""
    waiting = (
        await session.scalars(
            select(Message).where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                Message.status.in_(("draft", "approved", "failed")),
            )
        )
    ).all()
    for m in waiting:
        m.status = "cancelled"
    await decisions.withdraw_for(
        session, user_id=c.user_id, candidate_id=c.id, kinds=("message", "reply")
    )
    c.next_step = None
    signals.queue(session, signals.candidate_workflow(c.id), "stop", {"why": why})
    return len(waiting)


def view(c: Candidate, p: Person) -> dict[str, Any]:
    """A short description for tools and logs."""
    return {
        "candidate_id": str(c.id),
        "name": p.name,
        "stage": c.stage,
        "fit": c.fit,
        "title": str(p.profile.get("title", "")),
        "company": str(p.profile.get("company", "")),
    }
