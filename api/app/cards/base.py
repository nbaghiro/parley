"""What every card module shares: the card key, the errors an action can raise, and the base
model each card's data extends.

A card in a message is `{type, ref}` (plan section 5): `type` is the card type and `ref` names
the row it shows, as `kind:id[:args]` (`search:0193...`, `log:0193...`, `file:9f2c...`). The cards
API addresses a card by its **key**, `type:ref`, so one string says both what to show and what
to show it from: `plan:search:0193...`, `notice:log:0193...`, `file:file:9f2c...`.
"""

from dataclasses import dataclass
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict

from app.shapes import CardType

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


class CardNotFound(Exception):
    """The row doesn't exist or belongs to another recruiter. Both read the same."""


class ActionRefused(Exception):
    """The action can't run in the card's current state; the message says why, for the
    recruiter."""


class BadArgs(Exception):
    """The action's arguments are missing or invalid; the message says which."""


class CardData(BaseModel):
    """Fields every card carries. Each card type adds its own and fixes `type`."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    key: str
    ref: str


Args = dict[str, Any]
