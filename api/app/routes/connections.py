"""Connections: the recruiter's Gmail. People Data Labs, Findymail and MillionVerifier run on
Parley's own keys, so they're never connected here.

- `GET /api/connections` lists what's connected: the provider, its status, a label (the Gmail
  address) and when it was connected. For Gmail, `other_mailboxes` names any other address
  Parley sent from in the last 90 days: after reconnecting as someone else, replies to those
  emails arrive in the old mailbox, which Parley can't read, and Settings says so.
- `DELETE /api/connections/{provider}` removes the connection and its sealed secret. For Gmail
  it also asks Google to revoke the grant (best effort).

Gmail connects through Google's consent screen (M4):

- `GET /api/connections/gmail/start?return_to=/settings&origin=` (bearer) answers `{url}`, the
  consent screen. The web app sends the browser there. `state` is signed and carries the
  recruiter, the path to come back to, the web origin to come back to (the one the web app
  names when it's allowed, as for Google sign-in, else APP_URL's), an expiry ten minutes out
  and a random nonce.
- Google sends the browser back to the web app (`{origin}/connect/gmail`, a registered
  redirect URI), which posts what Google sent to `POST /api/connections/gmail/callback
  {state, code, error}` with the recruiter's bearer token. The route checks the state, requires
  the signed-in recruiter to be the one who started the flow, and refuses a state that was
  already used. Then it exchanges the code for a refresh token, seals it and saves the
  connection with the mailbox's address as its label, and starts its mailbox workflow. It
  answers `{outcome, reason, location}`:
  `connected`, `denied` (the recruiter declined, `reason=access_denied`, or left a permission
  unticked, `reason=scope`) or `failed` (`reason=expired` for a stale link, `state` for a forged
  one, `account` when the flow was started from another Parley account, `used` for a replay).
  `location` is the path to go to, with `?gmail=` and `reason=` added. Reconnecting a failed
  connection takes it out of Needs you, and approved emails held while Gmail was missing or
  failing are tried again at once.

Why the callback isn't a public API route: a signed state names the Parley account that started
the flow but not the browser that comes back. If Google redirected to the API and the API
trusted the state alone, anyone could start a flow on their own account, send the consent link to
someone else, and receive that person's Gmail grant when they approved it. Requiring the bearer
of the signed-in recruiter to match the state's recruiter closes that, and the nonce (recorded
the first time it's used) keeps a state from being used twice.

The secret is never returned, and every change writes an activity row.
"""

import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto, mail, signals
from app.activity import record
from app.auth import CurrentUser, allowed_origins
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.providers import gmail
from app.routes.auth import callback_origin, safe_return
from app.tables import Activity, Connection, ConnectionStatus, Message, Provider, User

log = logging.getLogger("parley.connections")

router = APIRouter(prefix="/api", tags=["connections"], responses=UNAUTHENTICATED)


class ConnectionOut(BaseModel):
    provider: Provider
    status: ConnectionStatus
    handle: str
    failure: str | None
    checked_at: datetime | None
    created_at: datetime
    # Other Gmail addresses Parley sent from recently. Replies to those emails arrive in that
    # mailbox, so they aren't read while this one is connected (`app.mail.other_mailboxes`).
    other_mailboxes: list[str]


@router.get("/connections", response_model=list[ConnectionOut])
async def list_connections(user: CurrentUser, session: Session) -> list[ConnectionOut]:
    rows = await session.scalars(
        select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
    )
    return [
        ConnectionOut(
            provider=c.provider,
            status=c.status,
            handle=c.handle,
            failure=c.failure,
            checked_at=c.checked_at,
            created_at=c.created_at,
            other_mailboxes=await mail.other_mailboxes(session, user.id, c.handle)
            if c.provider == "gmail"
            else [],
        )
        for c in rows.all()
    ]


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
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="connection.removed",
        data={"provider": provider},
    )
    if provider == "gmail":
        signals.queue(session, signals.mailbox_workflow(row.id), "stop")
    await session.delete(row)
    return Response(status_code=204)


STATE_TTL = 10 * 60
DEFAULT_RETURN = "/settings"


class GmailStart(BaseModel):
    url: str


def _safe_path(value: str | None) -> str:
    """A same-site path to come back to; anything else is Settings."""
    return (value and safe_return(value)) or DEFAULT_RETURN


def gmail_state(user: User, return_to: str, origin: str = "", *, ttl: int = STATE_TTL) -> str:
    payload = {
        "k": "gmail",
        "u": str(user.id),
        "r": return_to,
        "o": origin,
        "e": int(time.time()) + ttl,
        "n": secrets.token_urlsafe(16),
    }
    return crypto.sign(json.dumps(payload, separators=(",", ":")))


@dataclass(frozen=True)
class _State:
    user_id: uuid.UUID
    return_to: str
    redirect: str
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
        origin = str(data.get("o", ""))
    except (ValueError, KeyError, TypeError):
        return "state"
    if data.get("k") != "gmail" or not nonce:
        return "state"
    if expires < time.time():
        return "expired"
    redirect = gmail.redirect_uri(origin if origin in allowed_origins() else None)
    return _State(user_id=user_id, return_to=return_to, redirect=redirect, nonce=nonce)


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


# Recorded on the first use of a consent state's nonce. It has no wording, so the Activity
# screen doesn't show it.
CONSENT_USED = "gmail.consent_returned"


async def _used(session: AsyncSession, user_id: uuid.UUID, nonce: str) -> bool:
    found = await session.scalar(
        select(Activity.id)
        .where(
            Activity.user_id == user_id,
            Activity.verb == CONSENT_USED,
            Activity.data["n"].astext == nonce,
        )
        .limit(1)
    )
    return found is not None


@router.get("/connections/gmail/start", response_model=GmailStart, responses=errors(503))
async def gmail_start(
    request: Request,
    user: CurrentUser,
    return_to: Annotated[str | None, Query(max_length=500)] = None,
    origin: Annotated[str | None, Query(max_length=200)] = None,
) -> GmailStart:
    client = gmail.gmail_client()
    if client is None:
        raise problem(
            503,
            "gmail_unavailable",
            "Gmail can't be connected on this server yet. Ask whoever runs Parley to set it up.",
        )
    here = callback_origin(request, origin)
    state = gmail_state(user, _safe_path(return_to), here)
    return GmailStart(url=client.authorize_url(state, user.email, gmail.redirect_uri(here)))


async def connect_gmail(session: AsyncSession, user: User, grant: gmail.Grant) -> Connection:
    """Save the grant as the recruiter's Gmail connection, start (or wake) its mailbox
    workflow, and wake the sequences whose approved emails wait for Gmail."""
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
    row.failure = None
    await session.flush()
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="connection.connected",
        data={"provider": "gmail", "replaced": replaced},
    )
    if replaced:
        signals.queue(session, signals.mailbox_workflow(row.id), "reconnected")
    else:
        signals.start_mailbox(session, row.id)
    # Approved emails held while Gmail was missing or failing are tried again now, not when
    # their hold runs out.
    held = await session.scalars(
        select(Message.candidate_id)
        .where(
            Message.user_id == user.id,
            Message.channel == "email",
            Message.direction == "out",
            Message.status == "approved",
            Message.due_at > datetime.now(UTC),
        )
        .distinct()
    )
    for candidate_id in held.all():
        signals.queue(session, signals.candidate_workflow(candidate_id), "rules_changed")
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
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb=CONSENT_USED,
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
        grant = await client.exchange(body.code, hint=user.email, redirect=read.redirect)
    except gmail.GmailError as e:
        log.warning("gmail connect failed for a recruiter: %s", e.message)
        return _back(read.return_to, "failed")
    if not grant.complete:
        await client.revoke(grant.refresh_token)
        return _back(read.return_to, "denied", "scope")
    await connect_gmail(session, user, grant)
    return _back(read.return_to, "connected")
