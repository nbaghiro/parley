"""Candidates: a person in a search, and the recruiter's approve, skip and undo decisions.

The person and people cards, the Planner's tools and the search workflow all come through here,
so a decision made on a card and one made in chat are checked and recorded the same way. Stages
change only through `app.stage.set_stage`.

- `score(...)` stores a candidate's verdicts and the fit they give against the rubric, so the
  pipeline sorts on an index; `rescore(...)` recomputes every fit when the rubric changes.
- `propose(...)` is what happens to a new candidate at or above the fit line: a `person`
  decision under Review everything and Approve intros, or approval under Autopilot. Someone on
  the never-contact list, ruled out by the account's exclusions, or whom another search has
  (`people.elsewhere`: one search at a time, then 90 days) is left out.
  `withdraw_below(...)` takes back the open ones a raised line or a new rubric leaves below it.
- `decide(...)` approves, skips or undoes. Approving resolves the person decision, withdraws
  the other searches' open asks about the person and starts the candidate's workflow, and is
  refused for someone Parley may not contact; moving someone back from approved cancels what
  hadn't gone and stops their workflow. `set_aside` puts back someone another search reached
  first.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, scoring, signals
from app.people import elsewhere, engaged, excluded
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.shapes import Brief, NextStep, Verdict, effective_rules
from app.stage import IN_OUTREACH, set_stage
from app.tables import Actor, Candidate, Decision, Json, Message, Person, Search, Stage, User

Choice = Literal["approve", "skip", "undo"]
TARGET: dict[Choice, Literal["approved", "skipped", "new"]] = {
    "approve": "approved",
    "skip": "skipped",
    "undo": "new",
}
FROM: dict[Choice, frozenset[Stage]] = {
    "approve": frozenset({"new", "skipped"}),
    "skip": frozenset({"new", "approved"}),
    "undo": frozenset({"approved", "skipped"}),
}
# The next step of someone just approved, before their workflow's first look.
WRITING_INTRO = "Writing the intro"
STAGE_WORDS: dict[Stage, str] = {
    "new": "waiting for a decision",
    "approved": "approved",
    "skipped": "skipped",
    "contacted": "already contacted",
    "replied": "already in conversation",
    "interested": "already interested",
    "declined": "declined",
    "bounced": "unreachable at every address",
    "handed_off": "handed to you",
}
VERB_WORDS = {"approve": "approved", "skip": "skipped", "undo": "moved back"}


def parse_id(raw: object) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise CardNotFound from None


def is_paused(user: User, search: Search, candidate: Candidate) -> bool:
    """Nothing runs for this candidate: everything is paused, their search is, or they are. The
    candidate workflow, the person sheet and the People list all read it from here."""
    return (
        user.paused_at is not None
        or user.plan_ended(datetime.now(UTC))
        or search.status == "paused"
        or candidate.paused_at is not None
    )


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


async def lock(session: AsyncSession, ids: Sequence[uuid.UUID]) -> None:
    """Hold these candidates' rows, in id order, and read them afresh. Every action on a person
    takes this first, so two at once queue here and the second sees the first's stage. The lock
    is FOR NO KEY UPDATE, so rows that only point at a candidate can still be written."""
    if ids:
        rows = await session.scalars(
            select(Candidate)
            .where(Candidate.id.in_(ids))
            .order_by(Candidate.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        rows.all()


def ids_from(args: Mapping[str, object]) -> list[uuid.UUID]:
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


async def by_stage(session: AsyncSession, search: Search) -> dict[str, int]:
    rows = await session.execute(
        select(Candidate.stage, func.count())
        .where(Candidate.search_id == search.id)
        .group_by(Candidate.stage)
    )
    return dict(rows.all())


async def next_steps(session: AsyncSession, search: Search, limit: int = 5) -> list[Json]:
    """The candidates' next steps, soonest first and undated last, then by name, so the list
    reads the same on every call (it sits in a cached prompt prefix)."""
    rows = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id, Candidate.next_step.is_not(None))
        )
    ).all()
    out: list[Json] = [
        {"candidate_id": str(c.id), "name": p.name, **c.next_step.model_dump(mode="json")}
        for c, p in rows
        if c.next_step is not None and c.next_step.kind != "none"
    ]
    out.sort(
        key=lambda s: (s["at"] is None, str(s["at"] or ""), str(s["name"]), str(s["candidate_id"]))
    )
    return out[:limit]


def score(candidate: Candidate, verdicts: Sequence[Verdict], brief: Brief) -> int | None:
    """Store the verdicts and the fit they give."""
    candidate.verdicts = list(verdicts)
    candidate.fit = scoring.fit(list(verdicts), brief.rubric.value)
    return candidate.fit


async def rescore(session: AsyncSession, search: Search) -> int:
    """Recompute every candidate's fit from their verdicts (the rubric changed). Returns how
    many fits changed."""
    brief = search.brief
    changed = 0
    rows = (await session.scalars(select(Candidate).where(Candidate.search_id == search.id))).all()
    for c in rows:
        value = scoring.fit(c.verdicts, brief.rubric.value)
        if value != c.fit:
            c.fit = value
            changed += 1
    await session.flush()
    return changed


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


async def withdraw_below(session: AsyncSession, search: Search) -> int:
    """After a rescore: the open person decisions about people now below the fit line are
    withdrawn, so a raised line takes them out of Needs you. Anyone already approved stays
    approved. Returns how many were withdrawn."""
    rows = (
        await session.execute(
            select(Decision, Candidate)
            .join(Candidate, Candidate.id == Decision.candidate_id)
            .where(
                Decision.search_id == search.id,
                Decision.kind == "person",
                Decision.status == "open",
            )
            .order_by(Decision.id)
        )
    ).all()
    withdrawn = 0
    for d, c in rows:
        if not is_proposed(c, search.brief) and await decisions.withdraw(session, d):
            withdrawn += 1
    return withdrawn


async def propose(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    person: Person,
    *,
    again: bool = False,
    run_id: uuid.UUID | None = None,
) -> Literal["asked", "approved", "waiting", "below", "left_out"]:
    """A new candidate at or above the fit line: ask the recruiter, or approve them under
    Autopilot. Autopilot keeps about `target` people in outreach: past it, the person stays
    `new` ("waiting") and the search workflow approves them when the pipeline has room. Someone
    Parley may not contact stays `new` without a decision ("left_out"). `again` asks afresh
    about someone whose earlier decision was withdrawn."""
    brief = search.brief
    if not is_proposed(candidate, brief):
        return "below"
    rules = effective_rules(user.rules, search.rules)
    if person.do_not_contact is not None or excluded(rules, person) is not None:
        return "left_out"
    if await elsewhere(session, candidate, approved=True) is not None:
        return "left_out"
    if rules.autonomy == "autopilot":
        if await in_outreach(session, search.id) >= rules.target:
            return "waiting"
        await approve(session, candidate, person, actor="parley", why="Autopilot", run_id=run_id)
        return "approved"
    stamp = f":{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')}" if again else ""
    await decisions.ask(
        session,
        user_id=user.id,
        kind="person",
        workflow_id=signals.search_workflow(search.id),
        key=f"person:{candidate.id}{stamp}",
        search_id=search.id,
        candidate_id=candidate.id,
    )
    return "asked"


async def approve(
    session: AsyncSession,
    candidate: Candidate,
    person: Person,
    *,
    actor: Actor,
    why: str,
    run_id: uuid.UUID | None = None,
) -> bool:
    """Approve one candidate and start their workflow. Until the workflow says what it's
    waiting for, the next step reads as the intro being written, which is its first move."""
    changed = await set_stage(
        session, candidate, "approved", actor=actor, why=why, name=person.name, run_id=run_id
    )
    if changed:
        engaged(person)
        candidate.next_step = NextStep(kind="none", label=WRITING_INTRO)
        signals.start_candidate(session, candidate.id)
        # One search at a time: the other searches stop asking about them.
        others = await session.scalars(
            select(Decision)
            .join(Candidate, Candidate.id == Decision.candidate_id)
            .where(
                Candidate.person_id == person.id,
                Candidate.id != candidate.id,
                Decision.kind == "person",
                Decision.status == "open",
            )
            .order_by(Decision.id)
        )
        for d in others.all():
            await decisions.withdraw(session, d)
    return changed


async def set_aside(session: AsyncSession, c: Candidate, p: Person, *, why: str) -> None:
    """Another search got to the person first (`people.elsewhere`, say two searches approved
    them at once): back to waiting in this one, with nothing of theirs left to go, and the
    workflow stopped."""
    if c.stage == "approved":
        await set_stage(session, c, "new", actor="parley", why=why, name=p.name)
    await drop_unsent(session, c, why=why)


async def decide(
    session: AsyncSession,
    search: Search,
    people: Sequence[tuple[Candidate, Person]],
    choice: Choice,
    *,
    actor: Actor,
    why: str = "",
    run_id: uuid.UUID | None = None,
) -> int:
    """Approve, skip or undo every candidate, all or none. Returns how many changed. Raises
    `ActionRefused`, naming the person, when one of them can't make the move."""
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    target = TARGET[choice]
    await lock(session, [c.id for c, _ in people])
    owner = await session.get(User, search.user_id)
    assert owner is not None
    for c, p in people:
        if c.stage != target and c.stage not in FROM[choice]:
            raise ActionRefused(
                f"{p.name} is {STAGE_WORDS[c.stage]}, so they can't be {VERB_WORDS[choice]}."
            )
        if choice == "approve" and p.do_not_contact is not None:
            raise ActionRefused(f"{p.name} is on your never-contact list.")
        ruled_out = excluded(owner.rules, p) if choice == "approve" else None
        if ruled_out is not None:
            raise ActionRefused(ruled_out)
        held = await elsewhere(session, c, approved=True) if choice == "approve" else None
        if held is not None:
            raise ActionRefused(held.note(p.name, owner.rules.quiet_hours.tz))
    changed = 0
    for c, p in people:
        was = c.stage
        open_ = await decisions.open_one(
            session, user_id=search.user_id, kind="person", candidate_id=c.id
        )
        if open_ is not None and choice != "undo":
            await decisions.resolve(session, open_, {"approve": choice == "approve"})
        if choice == "approve":
            moved = await approve(session, c, p, actor=actor, why=why, run_id=run_id)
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
            await _ask_again(session, owner, search, c, p)
    if changed:
        signals.queue(session, signals.search_workflow(search.id), "pipeline_changed")
    return changed


async def _ask_again(
    session: AsyncSession, owner: User, search: Search, c: Candidate, p: Person
) -> None:
    """Moved back to review: a fresh person decision, so it's in Needs you again, unless
    they're someone Parley may not contact (as `propose` leaves them out)."""
    if not is_proposed(c, search.brief):
        return
    rules = effective_rules(owner.rules, search.rules)
    if p.do_not_contact is not None or excluded(rules, p) is not None:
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
    # Held, so a send that moved one to `sending` first keeps it: the lock waits for that send,
    # and the row then no longer matches.
    waiting = (
        await session.scalars(
            select(Message)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                Message.status.in_(("draft", "approved", "failed")),
            )
            .with_for_update()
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
