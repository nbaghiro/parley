"""The signed-in recruiter (plan section 6): `GET /api/me`.

Sign-up, sign-in, sign-out, verification and password reset are Neon Auth's (plan section 13,
M1a), so the API has no routes for them. The first call with a new token creates the recruiter.
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app import auth
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.shapes import Rules
from app.tables import Connection, User

router = APIRouter(prefix="/api", tags=["auth"])


class UserOut(BaseModel):
    id: str
    # From the Neon Auth token; it changes there, not in Parley.
    email: str
    name: str
    created_at: datetime


class ConnectionSummary(BaseModel):
    """Only the provider and status are ever returned (plan section 10)."""

    provider: Literal["gmail", "pdl", "apollo", "findymail", "millionverifier"]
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
        user=UserOut(id=str(user.id), email=user.email, name=user.name, created_at=user.created_at),
        rules=Rules.model_validate(user.rules),
        connections=[ConnectionSummary.model_validate(c, from_attributes=True) for c in rows.all()],
    )


@router.get("/me", response_model=Me, responses=UNAUTHENTICATED)
async def me(user: auth.CurrentUser, session: Session) -> Me:
    return await build_me(session, user)
