"""Connections (plan sections 6 and 9): the recruiter's own People Data Labs and Apollo keys.

- `GET /api/connections` lists what's connected: the provider, its status, a label (`Key
  ending 7f2a`, never the key) and when it was connected.
- `PUT /api/connections/{provider} {key}` checks the key with the provider, seals it
  (`app.crypto.seal`) and saves it, replacing any earlier key. A key the provider refuses
  answers 422 `invalid_key`; a provider that can't be reached answers 502
  `provider_unavailable`, and nothing is saved. M3 takes `pdl` and `apollo`; Gmail connects
  through its own OAuth flow in M4.
- `DELETE /api/connections/{provider}` removes the connection and its sealed secret.

The secret is never returned (plan section 10), and every change writes a log row.
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import crypto
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.log import subject, write_log
from app.providers.people import NAMES, ProviderError, SearchProvider, adapter, hint
from app.tables import Connection

router = APIRouter(prefix="/api", tags=["connections"], responses=UNAUTHENTICATED)

Provider = Literal["gmail", "pdl", "apollo", "findymail", "millionverifier"]


class ConnectionOut(BaseModel):
    provider: Provider
    status: Literal["ok", "failed"]
    # A label for Settings: the Gmail address, or the last four characters of a key.
    handle: str
    created_at: datetime


class KeyIn(BaseModel):
    key: str = Field(min_length=8, max_length=400)


def _out(c: Connection) -> ConnectionOut:
    return ConnectionOut(
        provider=c.provider,
        status=c.status,
        handle=c.handle,
        created_at=c.created_at,
    )


@router.get("/connections", response_model=list[ConnectionOut])
async def list_connections(user: CurrentUser, session: Session) -> list[ConnectionOut]:
    rows = await session.scalars(
        select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
    )
    return [_out(c) for c in rows.all()]


@router.put("/connections/{provider}", response_model=ConnectionOut, responses=errors(422, 502))
async def save_key(
    provider: SearchProvider, body: KeyIn, user: CurrentUser, session: Session
) -> ConnectionOut:
    key = body.key.strip()
    name = NAMES[provider]
    try:
        accepted = await adapter(provider, key).verify_key()
    except ProviderError:
        raise problem(
            502,
            "provider_unavailable",
            f"Parley couldn't reach {name} to check the key. Try again in a minute.",
        ) from None
    if not accepted:
        raise problem(422, "invalid_key", f"{name} didn't accept that key. Check it and try again.")
    row = await session.scalar(
        select(Connection).where(Connection.user_id == user.id, Connection.provider == provider)
    )
    replaced = row is not None
    if row is None:
        row = Connection(user_id=user.id, provider=provider, handle="", secret=b"")
        session.add(row)
    row.handle = hint(key)
    row.secret = crypto.seal(key)
    row.status = "ok"
    await session.flush()
    await session.refresh(row)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="connection.saved",
        subject=subject("connection", row.id),
        data={"provider": provider, "replaced": replaced},
    )
    return _out(row)


@router.delete("/connections/{provider}", status_code=204, responses=errors(404))
async def remove_connection(provider: Provider, user: CurrentUser, session: Session) -> Response:
    row = await session.scalar(
        select(Connection).where(Connection.user_id == user.id, Connection.provider == provider)
    )
    if row is None:
        raise not_found("That connection")
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="connection.removed",
        subject=subject("connection", row.id),
        data={"provider": provider},
    )
    await session.delete(row)
    return Response(status_code=204)
