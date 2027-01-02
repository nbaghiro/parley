"""The `connection` card: a connection that stopped working, with its fix.

Ref: `connection:<provider>`. Data: the provider, its label, its status and why it failed, in
words for the recruiter. It shows in Needs you straight from the `connection` table while its
status is `failed`; it needs no decision row. Action: `reconnect`, which checks the connection
is the recruiter's; the web app then starts the provider's connect flow (for Gmail,
`GET /api/connections/gmail/start`).
"""

from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import PROVIDERS
from app.cards.base import Args, CardData, Ref, key_of
from app.refusals import CardNotFound
from app.tables import Connection, ConnectionStatus, User

TYPE = "connection"


class ConnectionCard(CardData):
    type: Literal["connection"] = "connection"
    provider: str
    # The provider's name, for the recruiter.
    name: str
    handle: str
    status: ConnectionStatus
    failure: str | None
    checked_at: datetime | None


def ref_of(provider: str) -> str:
    return f"connection:{provider}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> Connection:
    if ref.kind != "connection":
        raise CardNotFound
    row = await session.scalar(
        select(Connection).where(Connection.user_id == user.id, Connection.provider == ref.id)
    )
    if row is None:
        raise CardNotFound
    return row


async def load(session: AsyncSession, user: User, ref: Ref) -> ConnectionCard:
    c = await _owned(session, user, ref)
    r = ref_of(c.provider)
    return ConnectionCard(
        key=key_of(TYPE, r),
        ref=r,
        provider=c.provider,
        name=PROVIDERS.get(c.provider, c.provider),
        handle=c.handle,
        status=c.status,
        failure=c.failure,
        checked_at=c.checked_at,
    )


async def reconnect(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _owned(session, user, ref)


ACTIONS = {"reconnect": reconnect}
