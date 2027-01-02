"""Searches (`.docs/data-model.md` section 2.3): a role being filled, from draft to closed.

`brief` describes the role and `rules` how Parley works on it, so "edit the role" and "change
how Parley works" stay separate actions. Every read-modify-write of either locks the row first
(`lock`), so a chat turn and a card edit take turns rather than overwrite each other.

The moves: `draft` or `paused` to `running` (`start`, `resume`), `running` to `paused`, and any
open status to `closed` with a reason (`close`). Each writes an activity row and, after the
commit, tells the search's workflow: `start` starts it, the rest signal it. `resume` and
`close` also signal the workflows of the people in outreach.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, drafts, outreach, signals
from app.activity import record
from app.candidates import rescore, withdraw_below
from app.people import close_search_clock
from app.refusals import ActionRefused, BadArgs, Changed
from app.shapes import (
    EDITABLE,
    SEARCH_RULE_KEYS,
    Brief,
    By,
    NextStep,
    ProposalPayload,
    Rules,
    SearchRules,
    Step,
    effective_rules,
    search_rules_dump,
)
from app.stage import IN_OUTREACH
from app.tables import Actor, Candidate, ClosedReason, Decision, Message, Person, Search, User


async def owned(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search | None:
    return await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )


async def lock(session: AsyncSession, search: Search) -> None:
    """Re-read the search and hold its row until the transaction ends. The lock is FOR NO KEY
    UPDATE, so rows that only point at the search (activity, messages) can still be written."""
    await session.flush()
    await session.refresh(search, with_for_update={"key_share": True})


async def wake_account(session: AsyncSession, user_id: uuid.UUID) -> None:
    """After "Pause everything" lifts: wake the workflows of every open search and of everyone
    still in a sequence, so they carry on straight away."""
    open_ = (
        await session.scalars(
            select(Search.id).where(Search.user_id == user_id, Search.status != "closed")
        )
    ).all()
    for search_id in open_:
        signals.queue(session, signals.search_workflow(search_id), "resume")
    working = await session.scalars(
        select(Candidate.id).where(
            Candidate.user_id == user_id,
            Candidate.search_id.in_(open_),
            Candidate.stage.in_(IN_OUTREACH),
        )
    )
    for candidate_id in working.all():
        signals.queue(session, signals.candidate_workflow(candidate_id), "resume")


async def create(
    session: AsyncSession, user: User, title: str, *, actor: Actor, run_id: uuid.UUID | None = None
) -> Search:
    search = Search(user_id=user.id, title=title.strip() or "New search", brief=Brief())
    session.add(search)
    await session.flush()
    await session.refresh(search)
    await record(
        session,
        user_id=user.id,
        actor=actor,
        verb="search.created",
        search_id=search.id,
        data={"title": search.title},
        run_id=run_id,
    )
    return search


def missing(brief: Brief) -> list[str]:
    """What has to be filled in before Start works, written for the recruiter."""
    gaps: list[str] = []
    if not brief.role.value.title.strip():
        gaps.append("Add the job title.")
    if not brief.rubric.value:
        gaps.append("Add at least one rubric line.")
    elif sum(line.weight for line in brief.rubric.value) <= 0:
        gaps.append("Give at least one rubric line a weight.")
    return gaps


def follow_role_title(search: Search, before: Brief, *, name: str = "") -> None:
    """The search's title follows the role's title while it still reads "New search" or the
    role title it had before, so renaming the role renames the search. A search still called
    "New search" takes `name` (the planner's short name) when there is one."""
    after = search.brief.role.value.title.strip()
    current = search.title.strip()
    if current in ("", "New search"):
        search.title = name.strip() or after or search.title
    elif after and current == before.role.value.title.strip():
        search.title = after


def _errors(e: ValidationError, section: str) -> str:
    first = e.errors()[0]
    where = ".".join(str(p) for p in first["loc"] if p not in (section, "value"))
    return f"{section}{'.' + where if where else ''}: {first['msg']}"


async def edit_section(
    session: AsyncSession,
    search: Search,
    section: str,
    value: object,
    *,
    by: By,
    run_id: uuid.UUID | None = None,
) -> Brief:
    """Replace one section's value, stamped with who set it and when. Raises `BadArgs` when
    the value doesn't fit the section. A rubric or fit line change rescores everyone,
    withdraws the open asks about people it leaves below the line and signals
    `rubric_changed`."""
    if section not in EDITABLE:
        raise BadArgs(f"{section!r} isn't a section that can be edited.")
    if section == "line" and (
        not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100
    ):
        raise BadArgs("line: The fit line is a whole number from 0 to 100.")
    await lock(session, search)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its plan can't change.")
    raw = search.brief.model_dump(mode="json", by_alias=True)
    raw[section] = {"value": value, "by": by, "at": datetime.now(UTC).isoformat()}
    try:
        brief = Brief.model_validate(raw)
    except ValidationError as e:
        raise BadArgs(_errors(e, section)) from None
    before, search.brief = search.brief, brief
    follow_role_title(search, before)
    await record(
        session,
        user_id=search.user_id,
        actor=by,
        verb="brief.changed",
        search_id=search.id,
        data={"section": section},
        run_id=run_id,
    )
    await withdraw_overtaken(session, search, [section])
    if section in SCORED:
        await rescored(session, search)
    return brief


CHANGED = "This part of the plan changed after you opened it. Here's the latest."


async def unchanged_section(
    session: AsyncSession, search: Search, section: str, at: datetime | None
) -> None:
    """Refuse a card edit opened from a section another tab or Parley has set since: `at` is
    the section's stamp the editor opened with. Holds the row, so the edit that follows in the
    same transaction can't be overtaken either."""
    if section not in EDITABLE:
        raise BadArgs(f"{section!r} isn't a section that can be edited.")
    await lock(session, search)
    current = getattr(search.brief, section)
    if current.at != at:
        raise Changed(CHANGED)


async def unchanged_rules(
    session: AsyncSession, search: Search, user: User, seen: Mapping[str, object]
) -> None:
    """Refuse a card rules edit opened from values that have moved since: `seen` holds each
    rule as the editor showed it (the search's own value, or the default it followed)."""
    await lock(session, search)
    current = effective_rules(user.rules, search.rules).model_dump(mode="json", by_alias=True)
    if any(current.get(key) != value for key, value in seen.items()):
        raise Changed(CHANGED)


# The brief sections fits are scored against.
SCORED = ("rubric", "line")


async def rescored(session: AsyncSession, search: Search) -> None:
    """The rubric or the fit line changed: every fit is recomputed, the open asks about people
    now below the line are withdrawn, and the workflow is told so it proposes anyone newly at
    the line. A draft has no workflow yet, so nothing is told."""
    await rescore(session, search)
    await withdraw_below(session, search)
    if search.status != "draft":
        signals.queue(session, signals.search_workflow(search.id), "rubric_changed")


async def set_rules(
    session: AsyncSession,
    search: Search,
    changes: Mapping[str, object],
    *,
    actor: Actor,
    run_id: uuid.UUID | None = None,
) -> SearchRules:
    """Change the search's own rules. A key set to None goes back to the recruiter's
    default. A change to the autonomy or `answers` puts the emails the gate approved alone
    through it again (`drafts.regate`), and a sequence change reaches the people already on it.
    Raises `BadArgs` for an unknown key or a value that doesn't fit."""
    unknown = sorted(set(changes) - set(SEARCH_RULE_KEYS))
    if unknown:
        raise BadArgs(
            f"{', '.join(unknown)} can't be set per search. Change it in Ground rules instead."
        )
    await lock(session, search)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its rules can't change.")
    merged = {**search_rules_dump(search.rules), **changes}
    try:
        rules = SearchRules.model_validate(merged)
    except ValidationError as e:
        first = e.errors()[0]
        raise BadArgs(f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from None
    before, search.rules = search.rules, rules
    changed = sorted(k for k in SEARCH_RULE_KEYS if getattr(before, k) != getattr(rules, k))
    if changed:
        await record(
            session,
            user_id=search.user_id,
            actor=actor,
            verb="rules.changed",
            search_id=search.id,
            data={"fields": list(changed)},
            run_id=run_id,
        )
        signals.queue(session, signals.search_workflow(search.id), "rules_changed")
        await withdraw_overtaken(session, search, changed)
    if {"autonomy", "answers"} & set(changed):
        user = await session.get(User, search.user_id)
        assert user is not None
        await drafts.regate(session, user, [search])
    if "credits" in changed:
        await _restart_waiting_intros(session, search)
    if "sequence" in changed:
        owner = await session.get(User, search.user_id)
        assert owner is not None
        await _wake_sequences(
            session,
            search,
            effective_rules(owner.rules, before).sequence,
            effective_rules(owner.rules, rules).sequence,
            actor=actor,
        )
    return rules


async def lock_open(session: AsyncSession, user: User) -> list[Search]:
    """Hold the recruiter's open searches, in one order. A Writer step gating a draft holds
    its search the same way, so a change to the defaults and a gate decision take turns."""
    await session.flush()
    found = await session.scalars(
        select(Search)
        .where(Search.user_id == user.id, Search.status != "closed")
        .order_by(Search.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return list(found.all())


async def defaults_changed(
    session: AsyncSession,
    user: User,
    open_: Sequence[Search],
    before: Rules,
    changed: Iterable[str],
) -> None:
    """The recruiter changed defaults their open searches (held by `lock_open`) inherit. Each
    search that doesn't override a changed key hears about it like a change of its own: its
    workflow is told, suggestions made against the old value are withdrawn, emails the gate
    approved alone go through it again, a higher credit allowance restarts anyone waiting
    for their intro, and a new sequence reaches the people already on it."""
    keys = set(changed) & set(SEARCH_RULE_KEYS)
    regated: list[Search] = []
    for search in open_:
        inherited = sorted(k for k in keys if getattr(search.rules, k) is None)
        if not inherited:
            continue
        signals.queue(session, signals.search_workflow(search.id), "rules_changed")
        await withdraw_overtaken(session, search, inherited)
        if {"autonomy", "answers"} & set(inherited):
            regated.append(search)
        if "credits" in inherited and user.rules.credits > before.credits:
            await _restart_waiting_intros(session, search)
        if "sequence" in inherited:
            await _wake_sequences(
                session,
                search,
                effective_rules(before, search.rules).sequence,
                effective_rules(user.rules, search.rules).sequence,
                actor="you",
            )
    await drafts.regate(session, user, regated)


# Why a step that hasn't gone was cancelled when the sequence changed. It isn't a discard: the
# step now in its place is written afresh (`activities.candidate`).
STEP_GONE = "Taken out of the sequence"


async def _wake_sequences(
    session: AsyncSession, search: Search, before: list[Step], after: list[Step], *, actor: Actor
) -> None:
    """The sequence changed: everyone whose sequence is still running looks again, so a step
    they're waiting for moves to its new day. A finished sequence isn't started again.

    A step that hasn't gone is cancelled when its place in the sequence is gone or the step
    there now goes on another channel (or changes between a LinkedIn note and an InMail), so it
    neither waits in Needs you nor goes on the wrong channel. A new label alone keeps it: its
    words and channel are as they were approved."""

    def kept(number: int | None) -> bool:
        if number is None:
            return True
        old, new = outreach.step_info(before, number), outreach.step_info(after, number)
        if new is None:
            return False
        return old is None or (old.channel, old.inmail) == (new.channel, new.inmail)

    waiting = await _unsent(session, search, outreach.steps_only())
    gone = [(m, p) for m, p in waiting if not kept(outreach.step_number(m.key))]
    await _cancel(session, search, gone, actor=actor, why=STEP_GONE, sequence=before)
    running = await session.scalars(
        select(Candidate.id).where(
            Candidate.search_id == search.id, Candidate.stage.in_(IN_OUTREACH)
        )
    )
    for candidate_id in running.all():
        signals.queue(session, signals.candidate_workflow(candidate_id), "edit")


async def withdraw_overtaken(session: AsyncSession, search: Search, keys: Iterable[str]) -> None:
    """Withdraw the open suggestions that change a section or rule that has just changed: they
    were made against the old value, so accepting one later would undo the newer change (a
    suggestion to raise the credit allowance after the recruiter raised it further)."""
    changed = set(keys)
    open_ = await session.scalars(
        select(Decision)
        .where(
            Decision.search_id == search.id,
            Decision.kind == "proposal",
            Decision.status == "open",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for d in open_.all():
        if changed & set(ProposalPayload.model_validate(d.payload).change):
            await decisions.withdraw(session, d)


async def _restart_waiting_intros(session: AsyncSession, search: Search) -> None:
    """Restart the sequence of everyone approved who has nothing drafted yet: a Writer that ran
    out of credits gave up on them, and a raised allowance lets it try again. A sequence still
    running is left as it is."""
    waiting = await session.scalars(
        select(Candidate.id).where(
            Candidate.search_id == search.id,
            Candidate.stage == "approved",
            ~select(Message.id).where(Message.candidate_id == Candidate.id).exists(),
        )
    )
    for candidate_id in waiting.all():
        signals.start_candidate(session, candidate_id)


CLOSED = "This search is closed. Start a new search to hire for it again."


async def start(
    session: AsyncSession, search: Search, *, actor: Actor, run_id: uuid.UUID | None = None
) -> None:
    """Start a draft search (or resume a paused one)."""
    await lock(session, search)
    if search.status == "running":
        raise ActionRefused("This search is already running.")
    if search.status == "closed":
        raise ActionRefused(CLOSED)
    if search.status == "paused":
        await resume(session, search, actor=actor, run_id=run_id)
        return
    gaps = missing(search.brief)
    if gaps:
        raise ActionRefused("Before starting: " + " ".join(gaps))
    search.status = "running"
    search.started_at = datetime.now(UTC)
    await record(
        session,
        user_id=search.user_id,
        actor=actor,
        verb="search.started",
        search_id=search.id,
        run_id=run_id,
    )
    user = await session.get(User, search.user_id)
    if user is not None:
        rules = user.rules
        signals.schedule_day(session, user.id, rules.brief_at, rules.quiet_hours.tz)
    signals.start_search(session, search.id)


async def pause(
    session: AsyncSession, search: Search, *, actor: Actor, run_id: uuid.UUID | None = None
) -> None:
    await lock(session, search)
    if search.status == "paused":
        return
    if search.status == "closed":
        raise ActionRefused(CLOSED)
    if search.status != "running":
        raise ActionRefused("Only a running search can be paused.")
    search.status = "paused"
    await record(
        session,
        user_id=search.user_id,
        actor=actor,
        verb="search.paused",
        search_id=search.id,
        run_id=run_id,
    )
    signals.queue(session, signals.search_workflow(search.id), "pause")


async def resume(
    session: AsyncSession, search: Search, *, actor: Actor, run_id: uuid.UUID | None = None
) -> None:
    await lock(session, search)
    if search.status == "running":
        return
    if search.status == "closed":
        raise ActionRefused(CLOSED)
    if search.status != "paused":
        raise ActionRefused("Only a paused search can be resumed.")
    search.status = "running"
    await record(
        session,
        user_id=search.user_id,
        actor=actor,
        verb="search.resumed",
        search_id=search.id,
        run_id=run_id,
    )
    signals.queue(session, signals.search_workflow(search.id), "resume")
    # The candidates look again now rather than at their next recheck, hours away.
    working = await session.scalars(
        select(Candidate.id).where(
            Candidate.search_id == search.id, Candidate.stage.in_(IN_OUTREACH)
        )
    )
    for candidate_id in working.all():
        signals.queue(session, signals.candidate_workflow(candidate_id), "resume")


async def close(
    session: AsyncSession,
    search: Search,
    reason: ClosedReason,
    *,
    actor: Actor,
    run_id: uuid.UUID | None = None,
) -> None:
    """Close the search: every sequence stops and its untouched people get the 30-day
    retention clock."""
    await lock(session, search)
    if search.status == "closed":
        return
    now = datetime.now(UTC)
    search.status = "closed"
    search.closed_reason = reason
    search.closed_at = now
    await close_search_clock(session, search, now)
    await record(
        session,
        user_id=search.user_id,
        actor=actor,
        verb="search.closed",
        search_id=search.id,
        data={"reason": reason},
        run_id=run_id,
    )
    signals.queue(session, signals.search_workflow(search.id), "close", {"reason": reason})
    active = (
        await session.scalars(
            select(Candidate.id).where(
                Candidate.search_id == search.id, Candidate.stage.in_(IN_OUTREACH)
            )
        )
    ).all()
    for candidate_id in active:
        signals.queue(
            session, signals.candidate_workflow(candidate_id), "stop", {"why": "Search closed"}
        )
    # Nothing more goes from a closed search but its final notes.
    unsent = [(m, p) for m, p in await _unsent(session, search) if not outreach.is_final_note(m)]
    user = await session.get(User, search.user_id)
    assert user is not None
    await _cancel(
        session,
        search,
        unsent,
        actor=actor,
        why="Search closed",
        sequence=effective_rules(user.rules, search.rules).sequence,
        run_id=run_id,
    )


async def _unsent(
    session: AsyncSession, search: Search, *where: ColumnElement[bool]
) -> list[tuple[Message, Person]]:
    """The search's outbound messages that haven't gone, held. One a send has already taken
    (`sending`) isn't among them, even if it took it while this waited for the lock."""
    rows = await session.execute(
        select(Message, Person)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .join(Person, Person.id == Candidate.person_id)
        .where(
            Candidate.search_id == search.id,
            Message.direction == "out",
            Message.status.in_(outreach.PENDING),
            *where,
        )
        .order_by(Message.id)
        .with_for_update(of=Message)
    )
    return [(m, p) for m, p in rows.all()]


async def _cancel(
    session: AsyncSession,
    search: Search,
    rows: Sequence[tuple[Message, Person]],
    *,
    actor: Actor,
    why: str,
    sequence: list[Step],
    run_id: uuid.UUID | None = None,
) -> None:
    """Cancel these messages, withdraw the decisions about them, and say why. A next step about
    one of them ends here too, so the person's line doesn't wait for their workflow to look."""
    for m, p in rows:
        m.status = "cancelled"
        await decisions.withdraw_for(session, user_id=search.user_id, message_id=m.id)
        candidate = await session.get(Candidate, m.candidate_id)
        step = candidate.next_step if candidate is not None else None
        if candidate is not None and step is not None and step.message_id == str(m.id):
            candidate.next_step = NextStep(kind="none")
        await record(
            session,
            user_id=search.user_id,
            actor=actor,
            verb="message.cancelled",
            search_id=search.id,
            candidate_id=m.candidate_id,
            data={
                "message_id": str(m.id),
                "label": outreach.label_of(m, sequence),
                "name": p.name,
                "why": why,
            },
            run_id=run_id,
        )
