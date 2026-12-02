"""The `plan` card: a search's brief (what the role is) and its rules (how Parley runs it).

Ref: `search:<id>`. Data: the brief with who set each section and when, the search's own rule
overrides, the effective rules (the recruiter's defaults with those overrides), what's missing
before Start works, and the status.

Actions:

- `edit_section {section, value}` replaces one brief section's value, stamped `by: "you"`, so
  the Planner leaves it alone unless asked.
- `set_rules {autonomy?, target?, sequence?, answers?, handoff?}` changes the search's rules; a
  key set to null goes back to the recruiter's default.
- `start` takes a draft search to running (or resumes a paused one) once the brief has what
  sourcing needs.

The Planner's tools call the same functions (`app.searches`).
"""

import uuid
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app import searches
from app.cards.base import Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.searches import Editable, missing
from app.shapes import Brief, Rules, SearchRules, effective_rules
from app.tables import Search, User

TYPE = "plan"
EDITABLE = searches.EDITABLE
SearchStatus = Literal["draft", "running", "paused", "closed"]

__all__ = ["EDITABLE", "Editable", "PlanCard", "missing"]


class PlanCard(CardData):
    type: Literal["plan"] = "plan"
    search_id: str
    title: str
    status: SearchStatus
    brief: Brief
    # The search's own overrides; a null key uses the recruiter's default.
    rules: SearchRules
    # What Parley works with: the recruiter's defaults with this search's overrides on top.
    effective: Rules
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
    search = await searches.owned(session, user, search_id)
    if search is None:
        raise CardNotFound
    return search


def card(search: Search, user: User) -> PlanCard:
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
        rules=SearchRules.model_validate(search.rules),
        effective=effective_rules(user.rules, search.rules),
        missing=gaps,
        can_start=not gaps and search.status in ("draft", "paused"),
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PlanCard:
    return card(await owned(session, user, ref), user)


async def _edit_section(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    if "section" not in args or "value" not in args:
        raise BadArgs("Send the section to change and its new value.")
    search = await owned(session, user, ref)
    await searches.edit_section(session, search, str(args["section"]), args["value"], by="you")


async def _set_rules(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    if not args:
        raise BadArgs("Send the rules to change.")
    search = await owned(session, user, ref)
    await searches.set_rules(session, search, dict(args), actor="you")


async def _start(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await searches.start(session, await owned(session, user, ref), actor="you")


ACTIONS = {"edit_section": _edit_section, "set_rules": _set_rules, "start": _start}
