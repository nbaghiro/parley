"""Auth routes (plan section 6): sign-up, sign-in, sign-out, verification, reset, and `me`.

Every route here except `me` and `logout` is open to anonymous callers, so each is throttled
per IP, and the ones that send mail are also throttled per address. None of them reveal whether
an address has an account, except sign-up, which has to say the address is taken.
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import select

from app import auth, throttle
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem
from app.shapes import Rules
from app.tables import Connection, User

router = APIRouter(prefix="/api", tags=["auth"])


def _email(value: str) -> str:
    value = auth.normalize_email(value)
    if len(value) > 320 or not auth.EMAIL_RE.match(value):
        raise ValueError("Enter a valid email address")
    return value


EmailField = Annotated[str, AfterValidator(_email)]
Password = Annotated[str, Field(min_length=auth.MIN_PASSWORD, max_length=auth.MAX_PASSWORD)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Token = Annotated[str, Field(min_length=1, max_length=2000)]


# --- shapes ----------------------------------------------------------------------------------


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    verified: bool
    created_at: datetime


class ConnectionSummary(BaseModel):
    """Only the provider and status are ever returned (plan section 10)."""

    provider: Literal["gmail", "pdl", "apollo", "findymail", "millionverifier"]
    status: Literal["ok", "failed"]


class Me(BaseModel):
    user: UserOut
    rules: Rules
    connections: list[ConnectionSummary]


class SignupBody(BaseModel):
    email: EmailField
    name: Name
    password: Password


class SignupResult(BaseModel):
    """No session yet: the account can't be used until the email is confirmed. `email_sent` is
    false when the mail couldn't be delivered, so the web app can lead with "send it again"."""

    email: str
    email_sent: bool


class LoginBody(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=auth.MAX_PASSWORD)


class VerifyToken(BaseModel):
    """The link alone isn't enough: the password the account was created with proves the person
    clicking also created the account (see `app.auth`)."""

    token: Token
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


class ResendVerification(BaseModel):
    email: EmailField


class ResetRequest(BaseModel):
    email: EmailField


class ResetConfirm(BaseModel):
    token: Token
    password: Password


class Accepted(BaseModel):
    status: Literal["sent"] = "sent"


# --- helpers ---------------------------------------------------------------------------------


async def build_me(session: Session, user: User) -> Me:
    rows = await session.scalars(
        select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
    )
    return Me(
        user=UserOut(
            id=str(user.id),
            email=user.email,
            name=user.name,
            verified=user.verified_at is not None,
            created_at=user.created_at,
        ),
        rules=Rules.model_validate(user.rules),
        connections=[ConnectionSummary.model_validate(c, from_attributes=True) for c in rows.all()],
    )


_INVALID_LINK = problem(
    400, "link_invalid", "This link has expired or was already used. Please request a new one."
)


# --- routes ----------------------------------------------------------------------------------


@router.post(
    "/signup",
    status_code=201,
    response_model=SignupResult,
    responses=errors(409, 429),
    dependencies=[Depends(throttle.signup_limit)],
)
async def signup(body: SignupBody, session: Session) -> SignupResult:
    try:
        user = await auth.signup(session, email=body.email, name=body.name, password=body.password)
    except auth.EmailTaken:
        raise problem(
            409,
            "email_taken",
            "An account with this email already exists. Sign in, or reset your password.",
        ) from None
    sent = await auth.send_verification(user)
    return SignupResult(email=user.email, email_sent=sent)


def _locked(retry_after: int) -> HTTPException:
    minutes = max(1, round(retry_after / 60))
    return problem(
        429,
        "locked",
        f"Too many failed attempts. Please try again in {minutes} "
        f"minute{'' if minutes == 1 else 's'}, or reset your password.",
        headers={"Retry-After": str(retry_after)},
    )


@router.post(
    "/login",
    response_model=Me,
    responses=errors(401, 403, 429),
    dependencies=[Depends(throttle.login_limit)],
)
async def login(body: LoginBody, response: Response, session: Session) -> Me:
    outcome = await auth.login(session, email=body.email, password=body.password)
    if outcome.error == "locked":
        raise _locked(outcome.retry_after)
    if outcome.error == "email_not_verified":
        raise problem(
            403,
            "email_not_verified",
            "Please confirm your email first. We can send the link again.",
        )
    if outcome.user is None:
        raise problem(401, "invalid_credentials", "That email and password don't match.")
    auth.set_session_cookie(response, outcome.user)
    return await build_me(session, outcome.user)


@router.post("/logout", status_code=204)
async def logout(response: Response) -> None:
    """Clear the session cookie. Works whether or not anyone is signed in."""
    auth.clear_session_cookie(response)


@router.post(
    "/verify",
    response_model=Me,
    responses={202: {"model": Accepted}, **errors(400, 401, 409, 429)},
    dependencies=[Depends(throttle.mail_limit)],
)
async def verify(
    body: Annotated[VerifyToken | ResendVerification, Body()],
    response: Response,
    session: Session,
) -> Me | Response:
    """`{token, password}` confirms the email and signs the recruiter in. The password must be the
    one the account was created with: a wrong one answers 401 `wrong_password` and counts
    toward the lockout. A link for an address that is already confirmed answers 409
    `already_verified` without a session, so the recruiter signs in with their password.
    `{email}` sends the link again and always answers 202, whether or not the address has an
    account."""
    if isinstance(body, ResendVerification):
        throttle.per_address("verify", body.email)
        await auth.resend_verification(session, body.email)
        return Response(
            status_code=202, content=Accepted().model_dump_json(), media_type="application/json"
        )
    try:
        user = await auth.confirm_email(session, body.token, body.password)
    except auth.AlreadyVerified:
        raise problem(
            409, "already_verified", "Your email is already confirmed. Please sign in."
        ) from None
    except auth.Locked as locked:
        raise _locked(locked.retry_after) from None
    except auth.WrongPassword:
        raise problem(
            401,
            "wrong_password",
            "That password doesn't match this account.",
        ) from None
    if user is None:
        raise _INVALID_LINK
    auth.set_session_cookie(response, user)
    return await build_me(session, user)


@router.post(
    "/reset",
    response_model=Me,
    responses={202: {"model": Accepted}, **errors(400, 429)},
    dependencies=[Depends(throttle.mail_limit)],
)
async def reset(
    body: Annotated[ResetConfirm | ResetRequest, Body()],
    response: Response,
    session: Session,
) -> Me | Response:
    """`{email}` mails a reset link and always answers 202. `{token, password}` sets the new
    password, signs out every other session and signs this one in."""
    if isinstance(body, ResetRequest):
        throttle.per_address("reset", body.email)
        await auth.request_reset(session, body.email)
        return Response(
            status_code=202, content=Accepted().model_dump_json(), media_type="application/json"
        )
    user = await auth.reset_password(session, token=body.token, password=body.password)
    if user is None:
        raise _INVALID_LINK
    auth.set_session_cookie(response, user)
    return await build_me(session, user)


@router.get("/me", response_model=Me, responses=UNAUTHENTICATED)
async def me(user: auth.CurrentUser, session: Session) -> Me:
    return await build_me(session, user)
