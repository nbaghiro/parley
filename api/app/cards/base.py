"""What every card module shares: the card key, the errors an action can raise, and the base
model each card's data extends.

A card in a turn is `{type, ref}`: `type` is the card type and `ref` names the row it shows, as
`kind:id[:args]` (`search:0193...`, `decision:0193...`, `file:u/...`). The cards API addresses a
card by its **key**, `type:ref`, so one string says both what to show and what to show it from:
`plan:search:0193...`, `proposal:decision:0193...`, `file:file:u/...`.
"""

from dataclasses import dataclass
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict

from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.shapes import CardType

__all__ = ["ActionRefused", "BadArgs", "CardNotFound"]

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


def key_of(card_type: str, ref: str) -> str:
    return f"{card_type}:{ref}"


class CardData(BaseModel):
    """Fields every card carries. Each card type adds its own and fixes `type`."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    key: str
    ref: str


Args = dict[str, Any]
