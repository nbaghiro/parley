"""The card registry (plan section 5): load a card by its key, and run a card action.

Each card type is a module here with a Pydantic model, `load(session, user, ref)` and an
`ACTIONS` table of plain functions. An action either returns the refreshed card or returns
None, in which case the card is loaded again after it runs. Routes and agent tools both come
through here (or call the modules' functions directly), so a card behaves the same wherever it
appears.

M2 built `plan`, `file` and `notice`; M3 added `people` and `person`, M4 `draft`, M5 `reply`,
and M6 `needs` and `stats`, which completes the list in plan section 5. A key naming a type
Parley doesn't know loads as an `UnavailableCard` with reason `unsupported`, and the web app
shows it as a link.
"""

from collections.abc import Awaitable, Callable
from types import ModuleType
from typing import Annotated, Any, Literal

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.cards import draft, file, needs, notice, people, person, plan, reply, stats
from app.cards.base import (
    CARD_TYPES,
    ActionRefused,
    Args,
    BadArgs,
    BadKey,
    CardData,
    CardKey,
    CardNotFound,
    parse_key,
)
from app.tables import User

__all__ = [
    "ActionRefused",
    "BadArgs",
    "BadKey",
    "Card",
    "CardNotFound",
    "UnavailableCard",
    "UnknownAction",
    "act",
    "load",
    "load_many",
]

MODULES: dict[str, ModuleType] = {
    plan.TYPE: plan,
    file.TYPE: file,
    notice.TYPE: notice,
    people.TYPE: people,
    person.TYPE: person,
    draft.TYPE: draft,
    reply.TYPE: reply,
    needs.TYPE: needs,
    stats.TYPE: stats,
}


class UnavailableCard(CardData):
    """A card that can't be shown: its row is gone or isn't yours (`not_found`), or its type
    isn't built yet (`unsupported`)."""

    type: Literal["unavailable"] = "unavailable"
    card_type: str
    reason: Literal["not_found", "unsupported"]
    message: str


Card = Annotated[
    plan.PlanCard
    | file.FileCard
    | notice.NoticeCard
    | people.PeopleCard
    | person.PersonCard
    | draft.DraftCard
    | reply.ReplyCard
    | needs.NeedsCard
    | stats.StatsCard
    | UnavailableCard,
    Field(discriminator="type"),
]

Action = Callable[[AsyncSession, User, Any, Args], Awaitable[Any]]


class UnknownAction(Exception):
    pass


def _module(key: CardKey) -> ModuleType | None:
    return MODULES.get(key.type)


async def load(session: AsyncSession, user: User, raw_key: str) -> Any:
    """The card for `raw_key`, or an `UnavailableCard`. Raises `BadKey` for a malformed key."""
    key = parse_key(raw_key)
    module = _module(key)
    if module is None:
        known = key.type in CARD_TYPES
        return UnavailableCard(
            key=str(key),
            ref=str(key.ref),
            card_type=key.type,
            reason="unsupported",
            message="This card isn't available yet." if known else "Parley doesn't know this card.",
        )
    try:
        return await module.load(session, user, key.ref)
    except CardNotFound:
        return UnavailableCard(
            key=str(key),
            ref=str(key.ref),
            card_type=key.type,
            reason="not_found",
            message="This item couldn't be found. It may have been deleted.",
        )


async def load_many(session: AsyncSession, user: User, keys: list[str]) -> list[Any]:
    return [await load(session, user, k) for k in keys]


async def act(session: AsyncSession, user: User, verb: str, raw_key: str, args: Args) -> Any:
    """Run `verb` on the card. Raises `BadKey`, `CardNotFound`, `UnknownAction`, `BadArgs` or
    `ActionRefused`; the caller owns the transaction."""
    key = parse_key(raw_key)
    module = _module(key)
    if module is None:
        raise CardNotFound
    actions: dict[str, Action] = module.ACTIONS
    action = actions.get(verb)
    if action is None:
        raise UnknownAction(verb)
    result = await action(session, user, key.ref, args)
    if result is not None:
        return result
    return await module.load(session, user, key.ref)
