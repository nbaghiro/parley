"""Searches (`.docs/data-model.md` section 2.3): a role being filled, from draft to closed.

`brief` describes the role and `rules` how Parley works on it, so "edit the role" and "change
how Parley works" stay separate actions. Every read-modify-write of either locks the row first
(`lock`), so a chat turn and a card edit take turns rather than overwrite each other.

The moves: `draft` or `paused` to `running` (`start`, `resume`), `running` to `paused`, and any
open status to `closed` with a reason (`close`). Each writes an activity row and, after the
commit, tells the search's workflow: `start` starts it, the rest signal it.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.activity import Actor, record
from app.people import close_search_clock
from app.refusals import ActionRefused, BadArgs
from app.shapes import (
    SEARCH_RULE_KEYS,
    Brief,
    By,
    Rules,
    SearchRules,
    dump,
    search_rules_dump,
)
from app.tables import Candidate, Message, Search, User

SEARCH_WORKFLOW = "SearchWorkflow"
# Sections the recruiter and the Planner can edit. `source` is the description itself.
EDITABLE = ("role", "objective", "criteria", "rubric", "line", "guidance")
Editable = Literal["role", "objective", "criteria", "rubric", "line", "guidance"]
ClosedReason = Literal["filled", "cancelled"]
ACTIVE_STAGES = ("approved", "contacted", "replied", "interested")


async def owned(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search | None:
    return await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )


async def lock(session: AsyncSession, search: Search) -> None:
    """Re-read the search and hold its row until the transaction ends."""
    await session.flush()
    await session.refresh(search, with_for_update=True)


async def create(
    session: AsyncSession, user: User, title: str, *, actor: Actor, run_id: uuid.UUID | None = None
) -> Search:
    search = Search(user_id=user.id, title=title.strip() or "New search", brief=dump(Brief()))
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


def _errors(e: ValidationError, section: str) -> str:
    first = e.errors()[0]
    where = ".".join(str(p) for p in first["loc"] if p not in (section, "value"))
    return f"{section}{'.' + where if where else ''}: {first['msg']}"


async def edit_section(
    session: AsyncSession,
    search: Search,
    section: str,
    value: Any,
    *,
    by: By,
    run_id: uuid.UUID | None = None,
) -> Brief:
    """Replace one section's value, stamped with who set it and when. Raises `BadArgs` when
    the value doesn't fit the section. A rubric change signals `rubric_changed`."""
    if section not in EDITABLE:
        raise BadArgs(f"{section!r} isn't a section that can be edited.")
    if section == "line" and (not isinstance(value, int) or not 0 <= value <= 100):
        raise BadArgs("line: The fit line is a whole number from 0 to 100.")
    await lock(session, search)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its plan can't change.")
    raw = dump(Brief.model_validate(search.brief))
    raw[section] = {"value": value, "by": by, "at": datetime.now(UTC).isoformat()}
    try:
        brief = Brief.model_validate(raw)
    except ValidationError as e:
        raise BadArgs(_errors(e, section)) from None
    search.brief = dump(brief)
    if section == "role" and brief.role.value.title.strip() and search.title == "New search":
        search.title = brief.role.value.title.strip()
    await record(
        session,
        user_id=search.user_id,
        actor=by,
        verb="brief.changed",
        search_id=search.id,
        data={"section": section},
        run_id=run_id,
    )
    if section in ("rubric", "line"):
        from app.candidates import rescore

        await rescore(session, search)
        signals.queue(session, signals.search_workflow(search.id), "rubric_changed")
    return brief


async def set_rules(
    session: AsyncSession,
    search: Search,
    changes: dict[str, Any],
    *,
    actor: Actor,
    run_id: uuid.UUID | None = None,
) -> SearchRules:
    """Change the search's own rules. A key set to None goes back to the recruiter's
    default. Raises `BadArgs` for an unknown key or a value that doesn't fit."""
    unknown = sorted(set(changes) - set(SEARCH_RULE_KEYS))
    if unknown:
        raise BadArgs(
            f"{', '.join(unknown)} can't be set per search. Change it in Ground rules instead."
        )
    await lock(session, search)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its rules can't change.")
    merged = {**search.rules, **changes}
    try:
        rules = SearchRules.model_validate(merged)
    except ValidationError as e:
        first = e.errors()[0]
        raise BadArgs(f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from None
    before = dict(search.rules)
    search.rules = search_rules_dump(rules)
    changed = sorted(k for k in SEARCH_RULE_KEYS if before.get(k) != search.rules.get(k))
    if changed:
        await record(
            session,
            user_id=search.user_id,
            actor=actor,
            verb="rules.changed",
            search_id=search.id,
            data={"fields": changed},
            run_id=run_id,
        )
        signals.queue(session, signals.search_workflow(search.id), "rules_changed")
    if "credits" in changed:
        await _restart_waiting_intros(session, search)
    return rules


async def _restart_waiting_intros(session: AsyncSession, search: Search) -> None:
    """Restart the sequence of everyone approved who has nothing drafted yet: a Writer that ran
    out of credits gave up on them, and a raised allowance lets it try again. A sequence still
    running is left as it is."""
    from app.candidates import CANDIDATE_WORKFLOW

    waiting = await session.scalars(
        select(Candidate.id).where(
            Candidate.search_id == search.id,
            Candidate.stage == "approved",
            ~select(Message.id).where(Message.candidate_id == Candidate.id).exists(),
        )
    )
    for candidate_id in waiting.all():
        signals.start(
            session,
            CANDIDATE_WORKFLOW,
            signals.candidate_workflow(candidate_id),
            {"candidate_id": str(candidate_id)},
        )


async def start(
    session: AsyncSession, search: Search, *, actor: Actor, run_id: uuid.UUID | None = None
) -> None:
    """Start a draft search (or resume a paused one)."""
    await lock(session, search)
    if search.status == "running":
        raise ActionRefused("This search is already running.")
    if search.status == "closed":
        raise ActionRefused("This search is closed. Start a new search to hire for it again.")
    if search.status == "paused":
        await resume(session, search, actor=actor, run_id=run_id)
        return
    gaps = missing(Brief.model_validate(search.brief))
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
        rules = Rules.model_validate(user.rules)
        signals.schedule_day(session, user.id, rules.brief_at, rules.quiet_hours.tz)
    signals.start(
        session,
        SEARCH_WORKFLOW,
        signals.search_workflow(search.id),
        {"search_id": str(search.id)},
    )


async def pause(
    session: AsyncSession, search: Search, *, actor: Actor, run_id: uuid.UUID | None = None
) -> None:
    await lock(session, search)
    if search.status == "paused":
        return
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
                Candidate.search_id == search.id, Candidate.stage.in_(ACTIVE_STAGES)
            )
        )
    ).all()
    for candidate_id in active:
        signals.queue(
            session, signals.candidate_workflow(candidate_id), "stop", {"why": "Search closed"}
        )
