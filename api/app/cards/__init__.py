"""The card registry: load a card by its key, and run a card action.

Each card type is a module here with a Pydantic model, `load(session, user, ref)` and an
`ACTIONS` table of plain functions. An action either returns the refreshed card or returns
None, in which case the card is loaded again after it runs. Routes and agent tools both come
through here (or call the modules' functions directly), so a card behaves the same wherever it
appears.

A key naming a type Parley doesn't know loads as an `UnavailableCard` with reason
`unsupported`, and the web app shows it as a link.
"""

import uuid
from collections.abc import Awaitable, Mapping
from typing import Annotated, Literal, Protocol

from pydantic import Field
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.cards import (
    connection,
    draft,
    file,
    needs,
    people,
    person,
    plan,
    proposal,
    reply,
    resume,
    stats,
)
from app.cards.base import CARD_TYPES, Action, Args, CardData, Ref, parse_key
from app.refusals import CardNotFound
from app.tables import Activity, User


class CardModule(Protocol):
    """What each card module provides."""

    @property
    def ACTIONS(self) -> Mapping[str, Action]: ...

    async def load(self, session: AsyncSession, user: User, ref: Ref) -> CardData: ...


MODULES: dict[str, CardModule] = {
    plan.TYPE: plan,
    file.TYPE: file,
    proposal.TYPE: proposal,
    resume.TYPE: resume,
    connection.TYPE: connection,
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
    | proposal.ProposalCard
    | resume.ResumeCard
    | connection.ConnectionCard
    | people.PeopleCard
    | person.PersonCard
    | draft.DraftCard
    | reply.ReplyCard
    | needs.NeedsCard
    | stats.StatsCard
    | UnavailableCard,
    Field(discriminator="type"),
]


async def _in_run[T](session: AsyncSession, run_id: uuid.UUID, work: Awaitable[T]) -> T:
    """Await `work`, then stamp `run_id` on the activity rows it wrote."""
    written: list[Activity] = []

    def collect(_: Session, row: object) -> None:
        if isinstance(row, Activity):
            written.append(row)

    event.listen(session.sync_session, "transient_to_pending", collect)
    try:
        result = await work
    finally:
        event.remove(session.sync_session, "transient_to_pending", collect)
    for row in written:
        row.run_id = row.run_id or run_id
    await session.flush()
    return result


class UnknownAction(Exception):
    pass


async def load(session: AsyncSession, user: User, raw_key: str) -> CardData:
    """The card for `raw_key`, or an `UnavailableCard`. Raises `BadKey` for a malformed key."""
    key = parse_key(raw_key)
    module = MODULES.get(key.type)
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


async def load_many(session: AsyncSession, user: User, keys: list[str]) -> list[CardData]:
    return [await load(session, user, k) for k in keys]


async def act(
    session: AsyncSession,
    user: User,
    verb: str,
    raw_key: str,
    args: Args,
    *,
    run_id: uuid.UUID | None = None,
) -> CardData:
    """Run `verb` on the card. Raises `BadKey`, `CardNotFound`, `UnknownAction`, `BadArgs` or
    `ActionRefused`; the caller owns the transaction. `run_id` is the chat run that asked for
    it: the activity rows the action writes are still the recruiter's, and carry the run."""
    key = parse_key(raw_key)
    module = MODULES.get(key.type)
    if module is None:
        raise CardNotFound
    action = module.ACTIONS.get(verb)
    if action is None:
        raise UnknownAction(verb)
    run = action(session, user, key.ref, args)
    result = await run if run_id is None else await _in_run(session, run_id, run)
    if result is not None:
        return result
    return await module.load(session, user, key.ref)
