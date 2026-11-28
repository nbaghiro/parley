"""The `plan` card (plan section 5): a search's brief, every section with who set it and when.

Ref: `search:<id>`. Actions:

- `edit_section {section, value}` replaces one section's value. The recruiter's edits are
  stamped `by: "user"`, so the Planner leaves them alone unless asked.
- `start` takes a draft or paused search live once the brief has what sourcing needs.

The Planner's `set_brief_section` and `start_search` tools call the same functions.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.log import subject, write_log
from app.shapes import Brief, dump
from app.tables import Search, User

TYPE = "plan"

# Sections the recruiter and the Planner can edit. `source` is the description itself.
EDITABLE = ("role", "objective", "criteria", "rubric", "line", "sequence", "handoff")
Editable = Literal["role", "objective", "criteria", "rubric", "line", "sequence", "handoff"]
SearchStatus = Literal["draft", "live", "paused", "closed"]


class PlanCard(CardData):
    type: Literal["plan"] = "plan"
    search_id: str
    title: str
    status: SearchStatus
    brief: Brief
    # What has to be filled in before Start works, written for the recruiter. Empty when ready.
    missing: list[str]
    can_start: bool


def ref_of(search: Search) -> str:
    return f"search:{search.id}"


async def owned(session: AsyncSession, user: User, ref: Ref) -> Search:
    if ref.kind != "search":
        raise CardNotFound
    try:
        search_id = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    search = await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )
    if search is None:
        raise CardNotFound
    return search


async def lock(session: AsyncSession, search: Search) -> None:
    """Re-read the search and hold its row until the transaction ends.

    The brief is one JSONB column written whole, and a Planner run keeps its `Search` loaded for
    as long as it works. Every read-modify-write of the brief or status locks the row first, so
    a run and a card edit take turns and each starts from the other's committed change instead
    of writing back a stale copy."""
    await session.flush()
    await session.refresh(search, with_for_update=True)


def missing(brief: Brief) -> list[str]:
    gaps: list[str] = []
    if not brief.role.value.title.strip():
        gaps.append("Add the job title.")
    if not brief.rubric.value:
        gaps.append("Add at least one rubric line.")
    elif sum(line.weight for line in brief.rubric.value) <= 0:
        gaps.append("Give at least one rubric line a weight.")
    return gaps


def card(search: Search) -> PlanCard:
    brief = Brief.model_validate(search.brief)
    gaps = missing(brief)
    ref = ref_of(search)
    return PlanCard(
        key=key_of(TYPE, ref),
        ref=ref,
        search_id=str(search.id),
        title=search.title,
        status=search.status,
        brief=brief,
        missing=gaps,
        can_start=not gaps and search.status in ("draft", "paused"),
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PlanCard:
    return card(await owned(session, user, ref))


def _errors(e: ValidationError, section: str) -> str:
    first = e.errors()[0]
    where = ".".join(str(p) for p in first["loc"] if p not in (section, "value"))
    return f"{section}{'.' + where if where else ''}: {first['msg']}"


async def edit_section(
    session: AsyncSession,
    user: User,
    search: Search,
    section: str,
    value: Any,
    *,
    by: Literal["user", "planner"],
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Brief:
    """Replace one section's value, stamped with who set it and when. Raises `BadArgs` when
    the value doesn't fit the section."""
    if section not in EDITABLE:
        raise BadArgs(f"{section!r} isn't a section that can be edited.")
    if section == "line" and (not isinstance(value, int) or not 0 <= value <= 100):
        raise BadArgs("line: The bar is a whole number from 0 to 100.")
    await lock(session, search)
    raw = dump(Brief.model_validate(search.brief))
    before = raw.get(section, {}).get("value")
    raw[section] = {"value": value, "by": by, "at": datetime.now(UTC).isoformat()}
    try:
        brief = Brief.model_validate(raw)
    except ValidationError as e:
        raise BadArgs(_errors(e, section)) from None
    search.brief = dump(brief)
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb="brief.section_set",
        subject=subject("search", search.id),
        run_id=run_id,
        data={"section": section, "by": by, "from": before, "to": dump(brief)[section]["value"]},
    )
    return brief


async def start(
    session: AsyncSession,
    user: User,
    search: Search,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> None:
    """Take the search live. Sourcing picks it up from `next_source_at` (the source job, M3)."""
    await lock(session, search)
    if search.status == "live":
        raise ActionRefused("This search is already running.")
    if search.status == "closed":
        raise ActionRefused("This search is closed. Start a new search to hire for it again.")
    gaps = missing(Brief.model_validate(search.brief))
    if gaps:
        raise ActionRefused("Before starting: " + " ".join(gaps))
    old = search.status
    search.status = "live"
    search.next_source_at = datetime.now(UTC)
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb="search.started",
        subject=subject("search", search.id),
        run_id=run_id,
        data={"from": old},
    )


async def _edit_section(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    if "section" not in args or "value" not in args:
        raise BadArgs("Send the section to change and its new value.")
    search = await owned(session, user, ref)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its plan can't change.")
    await edit_section(
        session, user, search, str(args["section"]), args["value"], by="user", actor="user"
    )


async def _start(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await start(session, user, await owned(session, user, ref), actor="user")


ACTIONS = {"edit_section": _edit_section, "start": _start}
