"""The `plan` card: a search's brief (what the role is) and its rules (how Parley runs it).

Ref: `search:<id>`. Data: the brief with who set each section and when, the search's own rule
overrides, the effective rules (the recruiter's defaults with those overrides), what's missing
before Start works, and the status.

Actions:

- `edit_section {section, value, at?}` replaces one brief section's value, stamped `by: "you"`,
  so the Planner leaves it alone unless asked. `at` is the section's stamp the editor opened
  with; when the section has been set since, the edit answers 409 `changed`.
- `set_rules {autonomy?, target?, sequence?, answers?, handoff?, credits?, was?}` changes the
  search's rules; a key set to null goes back to the recruiter's default. `was` holds each
  rule as the editor showed it, and a rule that has moved since answers 409 `changed`.
- `start` takes a draft search to running (or resumes a paused one) once the brief has what
  sourcing needs.

The Planner's tools call the same functions (`app.searches`).
"""

from datetime import datetime
from typing import Literal

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app import searches
from app.cards.base import Args, CardData, Ref, card_search, key_of, ref_uuid
from app.refusals import BadArgs
from app.searches import missing
from app.shapes import Brief, Rules, SearchRules, effective_rules
from app.tables import Search, SearchStatus, User

TYPE = "plan"

_STAMP = TypeAdapter(datetime | None)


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
    return await card_search(session, user, ref_uuid(ref, "search"))


def card(search: Search, user: User) -> PlanCard:
    brief = search.brief
    gaps = missing(brief)
    ref = ref_of(search)
    return PlanCard(
        key=key_of(TYPE, ref),
        ref=ref,
        search_id=str(search.id),
        title=search.title,
        status=search.status,
        brief=brief,
        rules=search.rules,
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
    section = str(args["section"])
    if "at" in args:
        try:
            at = _STAMP.validate_python(args["at"])
        except ValidationError:
            raise BadArgs("at: Send the section's time as the card showed it.") from None
        await searches.unchanged_section(session, search, section, at)
    await searches.edit_section(session, search, section, args["value"], by="you")


async def _set_rules(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    changes = {k: v for k, v in args.items() if k != "was"}
    if not changes:
        raise BadArgs("Send the rules to change.")
    search = await owned(session, user, ref)
    was = args.get("was")
    if was is not None:
        if not isinstance(was, dict):
            raise BadArgs("was: Send each rule as the card showed it.")
        await searches.unchanged_rules(session, search, user, was)
    await searches.set_rules(session, search, changes, actor="you")


async def _start(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await searches.start(session, await owned(session, user, ref), actor="you")


ACTIONS = {"edit_section": _edit_section, "set_rules": _set_rules, "start": _start}
