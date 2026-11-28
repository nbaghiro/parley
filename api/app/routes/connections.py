"""Connections (plan sections 6 and 9): the recruiter's Gmail, and their own People Data Labs
and Apollo keys.

- `GET /api/connections` lists what's connected: the provider, its status, a label (the Gmail
  address, or `Key ending 7f2a`, never the key) and when it was connected.
- `PUT /api/connections/{provider} {key}` checks the key with the provider, seals it
  (`app.crypto.seal`) and saves it, replacing any earlier key. A key the provider refuses
  answers 422 `invalid_key`; a provider that can't be reached answers 502
  `provider_unavailable`, and nothing is saved. It takes `pdl` and `apollo`. Findymail and
  MillionVerifier run on Parley's own keys, so they're never connected here.
- `DELETE /api/connections/{provider}` removes the connection and its sealed secret. For Gmail
  it also asks Google to revoke the grant (best effort).

Gmail connects through Google's consent screen (M4):

- `GET /api/connections/gmail/start?return_to=/settings` (bearer) answers `{url}`, the consent
  screen. The web app sends the browser there. `state` is signed and carries the recruiter, the
  path to come back to, an expiry ten minutes out and a random nonce.
- Google sends the browser back to the web app (`{APP_URL}/connect/gmail`, the registered
  redirect URI), which posts what Google sent to `POST /api/connections/gmail/callback
  {state, code, error}` with the recruiter's bearer token. The route checks the state, requires
  the signed-in recruiter to be the one who started the flow, and refuses a state that was
  already used. Then it exchanges the code for a refresh token, seals it and saves the
  connection with the mailbox's address as its label. It answers `{outcome, reason, location}`:
  `connected`, `denied` (the recruiter declined, `reason=access_denied`, or left a permission
  unticked, `reason=scope`) or `failed` (`reason=expired` for a stale link, `state` for a forged
  one, `account` when the flow was started from another Parley account, `used` for a replay).
  `location` is the path to go to, with `?gmail=` and `reason=` added. Connecting resolves any
  `reconnect_gmail` notice and makes the approved emails that were waiting on Gmail due at once
  (not a follow-up approved for a later day).

Why the callback isn't a public API route: a signed state names the Parley account that started
the flow but not the browser that comes back. If Google redirected to the API and the API
trusted the state alone, anyone could start a flow on their own account, send the consent link to
someone else, and receive that person's Gmail grant when they approved it. Requiring the bearer
of the signed-in recruiter to match the state's recruiter closes that, and the nonce (recorded in
the log the first time it's used) keeps a state from being used twice.

The secret is never returned (plan section 10), and every change writes a log row.
"""

import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import crypto
from app.auth import CurrentUser
from app.cards import notice
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.log import subject, write_log
from app.providers import gmail
from app.providers.people import NAMES, ProviderError, SearchProvider, adapter, hint
from app.tables import Connection, Log, User

log = logging.getLogger("parley.connections")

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
    if provider == "gmail":
        client = gmail.gmail_client()
        try:
            token = gmail.refresh_token_of(row.secret)
        except crypto.Unsealable:
            token = None
        if client is not None and token:
            await client.revoke(token)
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


# --- Gmail -----------------------------------------------------------------------------------

STATE_TTL = 10 * 60
DEFAULT_RETURN = "/settings"


class GmailStart(BaseModel):
    # Google's consent screen. Send the browser here.
    url: str


def _safe_path(value: str | None) -> str:
    """A same-site path to come back to; anything else is Settings."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return DEFAULT_RETURN
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return DEFAULT_RETURN
    return value


def gmail_state(user: User, return_to: str, *, ttl: int = STATE_TTL) -> str:
    payload = {
        "k": "gmail",
        "u": str(user.id),
        "r": return_to,
        "e": int(time.time()) + ttl,
        "n": secrets.token_urlsafe(16),
    }
    return crypto.sign(json.dumps(payload, separators=(",", ":")))


@dataclass(frozen=True)
class _State:
    user_id: uuid.UUID
    return_to: str
    nonce: str


def _read_state(state: str) -> _State | str:
    """What the state carries, or the reason it's no good."""
    raw = crypto.verify(state)
    if raw is None:
        return "state"
    try:
        data = json.loads(raw)
        user_id = uuid.UUID(str(data["u"]))
        expires = int(data["e"])
        nonce = str(data["n"])
        return_to = _safe_path(str(data.get("r", DEFAULT_RETURN)))
    except (ValueError, KeyError, TypeError):
        return "state"
    if data.get("k") != "gmail" or not nonce:
        return "state"
    if expires < time.time():
        return "expired"
    return _State(user_id=user_id, return_to=return_to, nonce=nonce)


Outcome = Literal["connected", "denied", "failed"]


class GmailCallbackIn(BaseModel):
    # What Google put on the redirect to the web app, passed through as it came.
    state: str = Field(default="", max_length=2000)
    code: str = Field(default="", max_length=2000)
    error: str = Field(default="", max_length=200)


class GmailOutcome(BaseModel):
    outcome: Outcome
    # Why it didn't connect, when there's a reason worth showing: `scope`, `access_denied`,
    # `expired`, `state`, `account`, `used`, or Google's own error code.
    reason: str | None = None
    # The same-site path to go to now, with `gmail=` and `reason=` in its query.
    location: str


def _back(return_to: str, outcome: Outcome, reason: str | None = None) -> GmailOutcome:
    parts = urlsplit(return_to)
    query = [p for p in parts.query.split("&") if p and not p.startswith(("gmail=", "reason="))]
    extra = {"gmail": outcome, **({"reason": reason} if reason else {})}
    query.append(urlencode(extra))
    path = urlunsplit(("", "", parts.path, "&".join(query), parts.fragment))
    return GmailOutcome(outcome=outcome, reason=reason, location=path)


CONSENT_USED = "gmail.consent_returned"


async def _used(session: Session, user_id: uuid.UUID, nonce: str) -> bool:
    found = await session.scalar(
        select(Log.id)
        .where(
            Log.user_id == user_id,
            Log.verb == CONSENT_USED,
            Log.data["n"].astext == nonce,
        )
        .limit(1)
    )
    return found is not None


@router.get("/connections/gmail/start", response_model=GmailStart, responses=errors(503))
async def gmail_start(
    user: CurrentUser,
    return_to: Annotated[str | None, Query(max_length=500)] = None,
) -> GmailStart:
    client = gmail.gmail_client()
    if client is None:
        raise problem(
            503,
            "gmail_unavailable",
            "Gmail can't be connected on this server yet. Ask whoever runs Parley to set it up.",
        )
    return GmailStart(
        url=client.authorize_url(gmail_state(user, _safe_path(return_to)), user.email)
    )


async def connect_gmail(session: Session, user: User, grant: gmail.Grant) -> Connection:
    """Save the grant as the recruiter's Gmail connection, resolve any notice asking them to
    reconnect, and make the emails that were waiting due now."""
    row = await session.scalar(
        select(Connection).where(Connection.user_id == user.id, Connection.provider == "gmail")
    )
    replaced = row is not None
    if row is None:
        row = Connection(user_id=user.id, provider="gmail", handle="", secret=b"")
        session.add(row)
    row.handle = grant.email
    row.secret = gmail.secret_for(grant)
    row.status = "ok"
    await session.flush()
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="connection.saved",
        subject=subject("connection", row.id),
        data={"provider": "gmail", "replaced": replaced},
    )
    for open_notice in await notice.open_with_fix(session, user, "reconnect_gmail"):
        await notice.resolve_row(session, user, open_notice, "reconnected")
    # Only the emails that were waiting on Gmail come forward. A follow-up approved for its day
    # keeps its due_at, and the send checks run again at send time, so quiet hours and the
    # daily limit still hold.
    from app.sending import release_held

    await release_held(session, user.id, {"gmail"})
    return row


@router.post("/connections/gmail/callback", response_model=GmailOutcome)
async def gmail_callback(
    body: GmailCallbackIn, user: CurrentUser, session: Session
) -> GmailOutcome:
    read = _read_state(body.state) if body.state else "state"
    if isinstance(read, str):
        return _back(DEFAULT_RETURN, "failed", read)
    if read.user_id != user.id:
        # The consent was started from another Parley account: never attach this grant to it.
        log.warning("gmail callback for another account refused")
        return _back(DEFAULT_RETURN, "failed", "account")
    if await _used(session, user.id, read.nonce):
        return _back(read.return_to, "failed", "used")
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb=CONSENT_USED,
        subject=subject("user", user.id),
        data={"n": read.nonce, "error": body.error[:40] or None},
    )
    # The nonce is spent whatever happens next, so commit it before calling Google.
    await session.commit()
    if body.error:
        outcome: Outcome = "denied" if body.error == "access_denied" else "failed"
        return _back(read.return_to, outcome, body.error[:40])
    client = gmail.gmail_client()
    if client is None or not body.code:
        return _back(read.return_to, "failed")
    try:
        grant = await client.exchange(body.code, hint=user.email)
    except gmail.GmailError as e:
        log.warning("gmail connect failed for a recruiter: %s", e.message)
        return _back(read.return_to, "failed")
    if not grant.complete:
        await client.revoke(grant.refresh_token)
        return _back(read.return_to, "denied", "scope")
    await connect_gmail(session, user, grant)
    return _back(read.return_to, "connected")
