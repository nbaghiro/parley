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
"""

import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, Field

from app import auth, demo
from app.db import Session
from app.errors import errors, not_found
from app.settings import get_settings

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
