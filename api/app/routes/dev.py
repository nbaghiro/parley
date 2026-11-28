"""The development issuer (plan section 13, M1a): sign in without Neon Auth.

Every route here answers 404 unless `AUTH_DEV_ISSUER=true`, which production refuses at
startup. They're always mounted, so the OpenAPI schema and the web app's generated types
include them either way. With the flag on:

- `GET /api/dev/jwks.json` serves the local issuer's public key, in the same shape as Neon
  Auth's key set.
- `POST /api/dev/token {email, name}` mints a token for any address, shaped like a Neon Auth
  token. The recruiter row is created on the first call that uses it, as with Neon.
- `GET /api/dev/accounts` lists the demo accounts from `make seed`, for the web app's
  "Sign in as" list.
- `POST /api/dev/accounts {stage}` creates a fresh account at one of those stages under a new
  address and returns a token for it, so each Playwright spec gets rows of its own.
- `GET /api/dev/outbox` (signed in) lists the emails sent for the signed-in recruiter, newest
  first, rendered as Gmail was given them: the body with the footer and the unsubscribe link.
  The end-to-end specs read the link from here and follow it.
- `GET /api/dev/gmail/expired-state` (signed in) answers a Gmail consent `state` for the
  signed-in recruiter that has already expired, so a spec can run the real callback on a stale
  link without waiting ten minutes.
"""

import secrets
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select

from app import auth, demo
from app.checks import gmail_connection
from app.db import Session
from app.errors import errors, not_found
from app.outreach import render
from app.settings import get_settings
from app.shapes import Rules
from app.tables import Candidate, Message

router = APIRouter(prefix="/api/dev", tags=["dev"], responses=errors(404))


async def dev_only() -> None:
    if not get_settings().auth_dev_issuer:
        raise not_found("That page")


DevOnly = Depends(dev_only)


def _email(value: str) -> str:
    value = auth.normalize_email(value)
    local, at, domain = value.partition("@")
    if not (local and at and "." in domain) or len(value) > 320 or " " in value:
        raise ValueError("Enter a valid email address")
    return value


EmailField = Annotated[str, AfterValidator(_email)]
Stage = demo.Stage


class Jwk(BaseModel):
    kty: str
    crv: str
    x: str
    kid: str
    alg: str
    use: str


class Jwks(BaseModel):
    keys: list[Jwk]


class TokenRequest(BaseModel):
    email: EmailField
    name: str = Field("", max_length=100)
    # False mints a token for an unconfirmed address, which every private route refuses.
    verified: bool = True


class Token(BaseModel):
    token: str
    expires_in: int


class DemoAccount(BaseModel):
    key: Stage
    email: str
    name: str
    stage: str
    lands: Literal["today", "search"]


class NewAccount(BaseModel):
    stage: Stage


class SeededAccount(DemoAccount):
    token: str
    expires_in: int


@router.get("/jwks.json", response_model=Jwks, dependencies=[DevOnly])
async def dev_jwks() -> Jwks:
    return Jwks(keys=[Jwk.model_validate(auth.dev_jwk())])


@router.post("/token", response_model=Token, dependencies=[DevOnly])
async def dev_token(body: TokenRequest) -> Token:
    return Token(
        token=auth.mint_dev_token(body.email, body.name, verified=body.verified),
        expires_in=auth.DEV_TOKEN_TTL,
    )


@router.get("/accounts", response_model=list[DemoAccount], dependencies=[DevOnly])
async def dev_accounts() -> list[DemoAccount]:
    return [
        DemoAccount(key=a.key, email=a.email, name=a.name, stage=a.stage, lands=a.lands)
        for a in demo.ACCOUNTS
    ]


@router.post("/accounts", status_code=201, response_model=SeededAccount, dependencies=[DevOnly])
async def dev_seed_account(body: NewAccount, session: Session) -> SeededAccount:
    template = demo.account_for(body.stage)
    email = f"e2e.{body.stage}.{secrets.token_hex(4)}@{demo.DOMAIN}"
    user = await demo.seed_stage(session, body.stage, email=email, name=template.name)
    return SeededAccount(
        key=body.stage,
        email=user.email,
        name=user.name,
        stage=template.stage,
        lands=template.lands,
        token=auth.mint_dev_token(user.email, user.name),
        expires_in=auth.DEV_TOKEN_TTL,
    )


class OutboxEmail(BaseModel):
    message_id: str
    candidate_id: str
    to: str
    sender: str
    subject: str
    # The body as sent: the message, the footer and the unsubscribe link.
    text: str
    unsubscribe_url: str
    thread_id: str | None
    sent_at: datetime


class GmailState(BaseModel):
    state: str


@router.get("/gmail/expired-state", response_model=GmailState, dependencies=[DevOnly])
async def dev_expired_gmail_state(user: auth.CurrentUser) -> GmailState:
    from app.routes.connections import gmail_state

    return GmailState(state=gmail_state(user, "/settings", ttl=-60))


@router.get("/outbox", response_model=list[OutboxEmail], dependencies=[DevOnly])
async def dev_outbox(user: auth.CurrentUser, session: Session) -> list[OutboxEmail]:
    rows = (
        await session.execute(
            select(Message, Candidate)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .where(
                Message.user_id == user.id,
                Message.channel == "email",
                Message.speaker != "candidate",
                Message.status == "sent",
                Candidate.email.is_not(None),
            )
            .order_by(Message.sent_at.desc())
            .limit(50)
        )
    ).all()
    connection = await gmail_connection(session, user)
    sender = connection.handle if connection else user.email
    rules = Rules.model_validate(user.rules)
    out: list[OutboxEmail] = []
    for message, candidate in rows:
        rendered = render(
            user=user, rules=rules, sender=sender, candidate=candidate, message=message
        )
        out.append(
            OutboxEmail(
                message_id=str(message.id),
                candidate_id=str(candidate.id),
                to=candidate.email or "",
                sender=sender,
                subject=message.subject or "",
                text=rendered.text,
                unsubscribe_url=rendered.unsubscribe,
                thread_id=message.thread_id,
                sent_at=message.sent_at or message.created_at,
            )
        )
    return out
