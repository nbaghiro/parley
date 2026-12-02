"""The signed-in recruiter: `GET /api/me`, and `DELETE /api/me` to delete the account.

Sign-up, sign-in, sign-out, verification and password reset are Neon Auth's (plan section 13,
M1a), so the API has no routes for them. The first call with a new token creates the recruiter.
"""

import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import select

from app import auth, crypto, signals
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.providers import gmail, storage
from app.providers.gmail import GmailError
from app.shapes import Rules
from app.tables import Candidate, Connection, Search, User

log = logging.getLogger("parley.account")

router = APIRouter(prefix="/api", tags=["auth"])


class UserOut(BaseModel):
    id: str
    # From the Neon Auth token; it changes there, not in Parley.
    email: str
    name: str
    # "Pause everything" is on.
    paused_at: datetime | None
    plan: Literal["trial", "monthly", "annual", "ended"]
    trial_ends_at: datetime
    created_at: datetime


class ConnectionSummary(BaseModel):
    """Only the provider and status are ever returned (plan section 10)."""

    provider: Literal[
        "gmail", "linkedin", "calendar", "pdl", "apollo", "findymail", "millionverifier"
    ]
    status: Literal["ok", "failed"]


class Me(BaseModel):
    user: UserOut
    rules: Rules
    connections: list[ConnectionSummary]


async def build_me(session: Session, user: User) -> Me:
    rows = await session.scalars(
        select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
    )
    return Me(
        user=UserOut(
            id=str(user.id),
            email=user.email,
            name=user.name,
            paused_at=user.paused_at,
            plan=user.plan,
            trial_ends_at=user.trial_ends_at,
            created_at=user.created_at,
        ),
        rules=Rules.model_validate(user.rules),
        connections=[ConnectionSummary.model_validate(c, from_attributes=True) for c in rows.all()],
    )


@router.get("/me", response_model=Me, responses=UNAUTHENTICATED)
async def me(user: auth.CurrentUser, session: Session) -> Me:
    return await build_me(session, user)


@router.delete("/me", status_code=204, responses=UNAUTHENTICATED)
async def delete_account(user: auth.CurrentUser, session: Session) -> Response:
    """Delete the account (`.docs/data-model.md` section 6): every workflow and the daily
    schedule stop, Google's grant is revoked, the files go, and the user row goes with
    everything that hangs off it. Signing in again starts a new, empty account."""
    why = "The recruiter deleted their account"
    searches = (await session.scalars(select(Search.id).where(Search.user_id == user.id))).all()
    for search_id in searches:
        signals.terminate(session, signals.search_workflow(search_id), why)
    people = (await session.scalars(select(Candidate.id).where(Candidate.user_id == user.id))).all()
    for candidate_id in people:
        signals.terminate(session, signals.candidate_workflow(candidate_id), why)
    connections = (
        await session.scalars(select(Connection).where(Connection.user_id == user.id))
    ).all()
    client = gmail.gmail_client()
    for c in connections:
        if c.provider != "gmail":
            continue
        signals.terminate(session, signals.mailbox_workflow(c.id), why)
        try:
            token = gmail.refresh_token_of(c.secret)
        except crypto.Unsealable:
            continue
        if client is not None:
            try:
                await client.revoke(token)
            except GmailError as e:
                log.warning("revoking Gmail for a deleted account failed: %s", e.message)
    signals.unschedule_day(session, user.id)
    await session.delete(user)
    await session.flush()
    storage.delete_user(user.id)
    return Response(status_code=204)
