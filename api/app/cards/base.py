"""What every card module shares: the card key and the base model each card's data extends.

A card in a turn is `{type, ref}`: `type` is the card type and `ref` names the row it shows, as
`kind:id[:args]` (`search:0193...`, `decision:0193...`, `file:u/...`). The cards API addresses a
card by its **key**, `type:ref`, so one string says both what to show and what to show it from:
`plan:search:0193...`, `proposal:decision:0193...`, `file:file:u/...`.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import get_args

from pydantic import BaseModel, ConfigDict, JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import searches
from app.refusals import BadArgs, CardNotFound
from app.shapes import CardType, DecisionKind
from app.tables import Decision, Search, User

CARD_TYPES: tuple[str, ...] = get_args(CardType)


@dataclass(frozen=True)
class Ref:
    kind: str
    id: str
    args: tuple[str, ...] = ()

    def __str__(self) -> str:
        return ":".join([self.kind, self.id, *self.args])


@dataclass(frozen=True)
class CardKey:
    type: str
    ref: Ref

    def __str__(self) -> str:
        return f"{self.type}:{self.ref}"


class BadKey(ValueError):
    """The key isn't `type:kind:id[:args]`."""


def parse_ref(value: str) -> Ref:
    kind, _, rest = value.partition(":")
    ident, _, args = rest.partition(":")
    if not kind or not ident:
        raise BadKey(f"{value!r} isn't a reference like search:<id>")
    return Ref(kind, ident, tuple(a for a in args.split(":") if a))


def parse_key(value: str) -> CardKey:
    card_type, _, ref = value.partition(":")
    if not card_type or not ref:
        raise BadKey(f"{value!r} isn't a card key like plan:search:<id>")
    return CardKey(card_type, parse_ref(ref))


def ref_uuid(ref: Ref, kind: str) -> uuid.UUID:
    """The id of the row a `kind` ref names; `CardNotFound` for any other ref."""
    if ref.kind != kind:
        raise CardNotFound
    try:
        return uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None


async def owned_decision(
    session: AsyncSession, user: User, ref: Ref, kind: DecisionKind
) -> Decision:
    """The recruiter's `kind` decision a `decision` ref names; `CardNotFound` for anyone else's."""
    d = await session.scalar(
        select(Decision).where(
            Decision.id == ref_uuid(ref, "decision"),
            Decision.user_id == user.id,
            Decision.kind == kind,
        )
    )
    if d is None:
        raise CardNotFound
    return d


async def card_search(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search:
    """The recruiter's search; `CardNotFound` when it's missing or someone else's."""
    search = await searches.owned(session, user, search_id)
    if search is None:
        raise CardNotFound
    return search


def key_of(card_type: str, ref: str) -> str:
    return f"{card_type}:{ref}"


class CardData(BaseModel):
    """Fields every card carries. Each card type adds its own and fixes `type`."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    key: str
    ref: str


Args = dict[str, JsonValue]

# A card action: the refreshed card, or None to have the card loaded again.
Action = Callable[[AsyncSession, User, Ref, Args], Awaitable[CardData | None]]


def text_arg(args: Args, name: str, what: str) -> str | None:
    """`args[name]` when it's text, None when it's missing or null; `BadArgs` otherwise."""
    value = args.get(name)
    if value is not None and not isinstance(value, str):
        raise BadArgs(f"{what} must be text.")
    return value
