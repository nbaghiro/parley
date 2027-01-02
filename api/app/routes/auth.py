"""Signing in, and the signed-in recruiter (`.docs/auth.md`, section 4).

The browser calls these routes on its own origin, and the API talks to Neon Auth
(`app.identity`). A session that opens is kept in the `parley_session` cookie
(`app.auth.SessionSlot`); Parley never stores a password and never logs one.

- `POST /api/auth/sign-up {name, email, password}` answers `code` (a code was emailed) or
  `sign-in` (the address already has an account). Neon's sign-up answers alike for a new and
  a known address, so the route asks `sign-in/email` with the same password first (plan
  section 9, item 1): a verified account answers `sign-in`, an unverified one gets a fresh
  code, and otherwise it signs up and asks again, so a known address with another password
  answers `sign-in` without a code.
- `POST /api/auth/verify {email, code}` verifies the address from sign-up and signs in.
- `POST /api/auth/sign-in {email, password}` signs in. An address that never entered its code
  answers `verify` and gets a fresh one. A wrong password and an unknown address get the same
  answer.
- `POST /api/auth/code {email}` emails a sign-in code, and `POST /api/auth/code/sign-in
  {email, code}` signs in with it. Neon makes an account for an address it hasn't seen, the
  same outcome as signing up and verifying. The first sign-in by code or Google removes any
  password the account was given before its address was proven (`_proven`).
- `POST /api/auth/reset {email}` emails a reset code; `{email, code, password}` sets the new
  password and signs in. Every other session of the account ends.
- `GET /api/auth/session` answers `{user, expired}` and clears a cookie whose session ended.
- `POST /api/auth/sign-out` ends the session and clears the cookie.
- `GET /api/auth/google?return=&origin=` starts Google; `GET /api/auth/google/callback`
  finishes it and goes to the return path, or to `/signin?error=...`.
- `GET /api/me`, and `DELETE /api/me` to delete the account, the Neon account included.

The code and reset routes answer 202 whatever the address, so no route says who has signed up
beyond what sign-up itself has to. Every sign-in route counts against the per-IP and
per-address limits (`app.limits`).
"""

import asyncio
import html
import logging
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import stripe
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import AfterValidator, BaseModel, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app import auth, billing, crypto, identity, limits, signals
from app.billing import BillingOut, billing_out
from app.db import Session
from app.errors import UNAUTHENTICATED, collided, errors, not_found, problem
from app.identity import IdentityError, NewSession
from app.providers import gmail, storage
from app.settings import get_settings
from app.shapes import Rules
from app.tables import (
    Candidate,
    Connection,
    ConnectionStatus,
    PausedBy,
    Person,
    Provider,
    Search,
    User,
)

log = logging.getLogger("parley.account")

router = APIRouter(prefix="/api", tags=["auth"])

GOOGLE_STATE = "parley_google_state"
GOOGLE_CHALLENGE = "parley_google_challenge"
GOOGLE_ZONE = "parley_google_zone"
GOOGLE_RETURN = "parley_google_return"
GOOGLE_COOKIE_PATH = "/api/auth/google"
GOOGLE_COOKIE_AGE = 600  # Neon's challenge lasts ten minutes
SIGN_IN_PAGE = "/signin"
# Left by a reset that answers `verify`: the address was proven by the reset's code, so the code
# that confirms it doesn't keep the name a sign-up chose, which may have been a stranger's.
RESET_PROOF = "parley_reset_proof"
RESET_PROOF_PATH = "/api/auth/verify"
RESET_PROOF_AGE = 900

WRONG_PASSWORD = "That email and password don't match."


def _email(value: str) -> str:
    value = identity.normalize_email(value)
    local, at, domain = value.partition("@")
    if not (local and at and "." in domain) or len(value) > 320 or " " in value:
        raise ValueError("Enter a valid email address")
    return value


EmailField = Annotated[str, AfterValidator(_email)]
NewPassword = Annotated[str, Field(min_length=8, max_length=200)]
AnyPassword = Annotated[str, Field(min_length=1, max_length=200)]
Code = Annotated[str, Field(pattern=r"^\d{6}$")]


class SignUpIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailField
    password: NewPassword


class EmailIn(BaseModel):
    email: EmailField


class CodeIn(BaseModel):
    email: EmailField
    code: Code


class SignInIn(BaseModel):
    email: EmailField
    password: AnyPassword


class ResetIn(BaseModel):
    """`{email}` asks for a code; `{email, code, password}` sets the new password."""

    email: EmailField
    code: Code | None = None
    password: NewPassword | None = None

    @model_validator(mode="after")
    def _both_or_neither(self) -> "ResetIn":
        if (self.code is None) != (self.password is None):
            raise ValueError("Send the code and the new password together")
        return self


class SessionUser(BaseModel):
    """Who the session speaks for, from Neon Auth's token."""

    email: str
    name: str


class SignUpOut(BaseModel):
    # `code`: a code was emailed, enter it at /api/auth/verify. `sign-in`: the address has an
    # account already.
    next: Literal["code", "sign-in"]


class SignedIn(BaseModel):
    # `signed-in`: the cookie is set. `verify`: the address was never verified; a fresh code
    # was emailed, enter it at /api/auth/verify.
    next: Literal["signed-in", "verify"]
    user: SessionUser | None = None


class Accepted(BaseModel):
    # A code was emailed if the address can use one; the answer is the same either way.
    next: Literal["code"] = "code"


class ResetOut(BaseModel):
    # `code`: a reset code was emailed if the address has an account. `signed-in`: the new
    # password is set and the cookie is too. `verify`: as for sign-in.
    next: Literal["code", "signed-in", "verify"]
    user: SessionUser | None = None


class SessionOut(BaseModel):
    user: SessionUser | None
    # A cookie came in but its session had ended; the cookie has been cleared.
    expired: bool


def _refused(e: IdentityError | identity.Unavailable) -> HTTPException:
    """The problem response for what Neon said. Never says whether an address has an account."""
    match e:
        case identity.WrongPassword():
            return problem(401, "wrong_password", WRONG_PASSWORD)
        case identity.WrongCode():
            return problem(400, "wrong_code", "That code isn't right. Check it and try again.")
        case identity.CodeExpired():
            return problem(400, "code_expired", "That code has expired. Ask for a new one.")
        case identity.TooManyAttempts():
            return problem(
                400, "too_many_attempts", "That's too many wrong codes. Ask for a new one."
            )
        case identity.WeakPassword():
            return problem(
                422, "weak_password", "That password isn't accepted. Please choose another."
            )
        case identity.Throttled():
            return problem(
                429,
                "rate_limited",
                "Too many attempts. Please wait a few minutes and try again.",
                headers={"Retry-After": "60"},
            )
        case _:
            return problem(503, "auth_unavailable", auth.AUTH_UNAVAILABLE)


AUTH_ERRORS = errors(400, 401, 403, 422, 429, 503)


async def _open(request: Request, new: NewSession) -> auth.Claims:
    """Set the cookie for a session that just opened, and say whose it is."""
    slot = auth.slot_of(request)
    slot.issue(new)
    try:
        claims = await auth.session_claims(new.token, slot)
    except auth.AuthUnavailable:
        slot.clear()
        raise problem(503, "auth_unavailable", auth.AUTH_UNAVAILABLE) from None
    except (auth.InvalidToken, auth.UnverifiedEmail):
        slot.clear()
        log.warning("a session Neon Auth just opened didn't verify")
        raise problem(503, "auth_unavailable", auth.AUTH_UNAVAILABLE) from None
    return claims


async def _signed_in(request: Request, session: Session, new: NewSession) -> SessionUser:
    """Set the cookie, and make the recruiter's row now rather than on their first request:
    the row is how `_proven` knows an account has been signed in to with a proven address."""
    claims = await _open(request, new)
    await _provision(request, session, claims)
    return SessionUser(email=claims.email, name=claims.name)


async def _provision(request: Request, session: AsyncSession, claims: auth.Claims) -> None:
    """`auth.provision` for a session that just opened. An account deleted in the last hour
    (`auth.SessionCache.retire_sub`) isn't made again; the sign-in answers as if Neon were
    unavailable, and works again once the hour is up."""
    zone = request.headers.get(auth.ZONE_HEADER) or request.cookies.get(GOOGLE_ZONE)
    try:
        await auth.provision(session, claims, zone)
    except auth.InvalidToken:
        auth.slot_of(request).clear()
        raise problem(503, "auth_unavailable", auth.AUTH_UNAVAILABLE) from None


async def _proven(request: Request, session: Session, new: NewSession) -> SessionUser:
    """As `_signed_in`, for a session opened by proving the address (a code or Google).

    Sign-up stores a password before its code is entered, so a stranger can sign up with
    someone else's address and wait. Proving the address by code or Google marks that same
    account verified and keeps the stranger's password. So when an account is proven for the
    first time (no Parley row yet), any password it holds is removed, with every other session,
    and the name the sign-up chose. The owner can set a password with "Forgot password".

    When Neon's tables can't be reached, production refuses the sign-in (503) rather than
    leave a password nobody proved; elsewhere it logs a warning and goes on, so local sign-in
    works before NEON_AUTH_DATABASE_URL is set."""
    claims = await _open(request, new)
    known = await session.scalar(select(User.id).where(User.auth_id == claims.sub))
    if known is None:
        name = claims.email.split("@")[0]
        try:
            dropped = await identity.get_identity().drop_unproven_password(
                claims.sub, new.token, name
            )
        except identity.Unavailable as e:
            if get_settings().environment != "production":
                # Locally DATABASE_URL isn't the `dev` branch unless NEON_AUTH_DATABASE_URL
                # says where it is; sign-in still works, without this check.
                log.warning(
                    "couldn't check a newly proven account for an unproven password (set "
                    "NEON_AUTH_DATABASE_URL to the branch's database): %s",
                    e,
                )
                dropped = False
            else:
                log.error("couldn't check a newly proven account for an unproven password: %s", e)
                auth.slot_of(request).clear()
                auth.sessions.forget(new.token)
                await _close_quietly(new.token)
                raise problem(503, "auth_unavailable", auth.AUTH_UNAVAILABLE) from None
        if dropped:
            log.info("removed a password set before its address was proven")
            auth.sessions.forget(new.token)
            claims = auth.Claims(sub=claims.sub, email=claims.email, name=name)
    await _provision(request, session, claims)
    return SessionUser(email=claims.email, name=claims.name)


async def _close_quietly(token: str) -> None:
    try:
        await identity.get_identity().sign_out(token)
    except (IdentityError, identity.Unavailable) as e:
        log.warning("closing a session failed: %s", type(e).__name__)


@router.post("/auth/sign-up", response_model=SignUpOut, responses=AUTH_ERRORS)
async def sign_up(body: SignUpIn, request: Request) -> SignUpOut:
    limits.check(request, body.email)
    provider = identity.get_identity()
    try:
        try:
            await _close_quietly((await provider.sign_in(body.email, body.password)).token)
            return SignUpOut(next="sign-in")
        except identity.EmailNotVerified:
            await provider.send_code(body.email, "email-verification")
            return SignUpOut(next="code")
        except identity.WrongPassword:
            pass
        await provider.sign_up(body.name.strip(), body.email, body.password)
        try:
            await _close_quietly((await provider.sign_in(body.email, body.password)).token)
        except identity.EmailNotVerified:
            # The account is new and sign-up emailed its code.
            return SignUpOut(next="code")
        except identity.WrongPassword:
            # The address belongs to an account with another password.
            return SignUpOut(next="sign-in")
        return SignUpOut(next="sign-in")
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None


def _reset_proof(response: Response, email: str | None) -> None:
    secure = get_settings().cookie_secure
    if email is None:
        response.delete_cookie(
            RESET_PROOF, path=RESET_PROOF_PATH, secure=secure, httponly=True, samesite="lax"
        )
        return
    until = int(datetime.now(UTC).timestamp()) + RESET_PROOF_AGE
    response.set_cookie(
        RESET_PROOF,
        crypto.sign(f"{until}|{email}"),
        max_age=RESET_PROOF_AGE,
        path=RESET_PROOF_PATH,
        secure=secure,
        httponly=True,
        samesite="lax",
    )


def _proven_by_reset(request: Request, email: str) -> bool:
    payload = crypto.verify(request.cookies.get(RESET_PROOF) or "")
    until, _, proven = (payload or "").partition("|")
    return proven == email and until.isdigit() and int(until) > datetime.now(UTC).timestamp()


async def _reset_then_confirmed(request: Request, session: Session, new: NewSession) -> SessionUser:
    """As `_signed_in`, for an address the recruiter proved with a reset and then confirmed. An
    account with no Parley row yet is named from its address, as `_proven` does, rather than by
    whoever signed up with it, in Neon Auth as well so the name doesn't come back with the next
    session's token."""
    claims = await _open(request, new)
    known = await session.scalar(select(User.id).where(User.auth_id == claims.sub))
    if known is None:
        name = claims.email.split("@")[0]
        try:
            await identity.get_identity().rename(new.token, name)
            auth.sessions.forget(new.token)
        except (IdentityError, identity.Unavailable) as e:
            # Parley's row still takes the address's name; only Neon's copy stays behind.
            log.warning("couldn't rename an account after its reset: %s", type(e).__name__)
        claims = auth.Claims(sub=claims.sub, email=claims.email, name=name)
    await _provision(request, session, claims)
    return SessionUser(email=claims.email, name=claims.name)


@router.post("/auth/verify", response_model=SignedIn, responses=AUTH_ERRORS)
async def verify(body: CodeIn, request: Request, response: Response, session: Session) -> SignedIn:
    limits.check(request, body.email)
    try:
        new = await identity.get_identity().verify_email(body.email, body.code)
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None
    if _proven_by_reset(request, body.email):
        _reset_proof(response, None)
        return SignedIn(next="signed-in", user=await _reset_then_confirmed(request, session, new))
    return SignedIn(next="signed-in", user=await _signed_in(request, session, new))


async def _sign_in(request: Request, session: Session, email: str, password: str) -> SignedIn:
    provider = identity.get_identity()
    try:
        try:
            new = await provider.sign_in(email, password)
        except identity.EmailNotVerified:
            await provider.send_code(email, "email-verification")
            return SignedIn(next="verify")
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None
    return SignedIn(next="signed-in", user=await _signed_in(request, session, new))


@router.post("/auth/sign-in", response_model=SignedIn, responses=AUTH_ERRORS)
async def sign_in(body: SignInIn, request: Request, session: Session) -> SignedIn:
    limits.check(request, body.email)
    return await _sign_in(request, session, body.email, body.password)


@router.post("/auth/code", status_code=202, response_model=Accepted, responses=AUTH_ERRORS)
async def send_code(body: EmailIn, request: Request) -> Accepted:
    limits.check(request, body.email)
    try:
        await identity.get_identity().send_code(body.email, "sign-in")
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None
    return Accepted()


@router.post("/auth/code/sign-in", response_model=SignedIn, responses=AUTH_ERRORS)
async def sign_in_with_code(body: CodeIn, request: Request, session: Session) -> SignedIn:
    limits.check(request, body.email)
    try:
        new = await identity.get_identity().sign_in_with_code(body.email, body.code)
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None
    return SignedIn(next="signed-in", user=await _proven(request, session, new))


@router.post(
    "/auth/reset",
    response_model=ResetOut,
    responses={**AUTH_ERRORS, 202: {"model": ResetOut}},
)
async def reset(body: ResetIn, request: Request, response: Response, session: Session) -> ResetOut:
    """Without a code, emails one (202, whatever the address). With the code and a new password,
    sets it, ends every other session of the account, and signs in."""
    limits.check(request, body.email)
    provider = identity.get_identity()
    if body.code is None or body.password is None:
        try:
            await provider.send_code(body.email, "forget-password")
        except (IdentityError, identity.Unavailable) as e:
            raise _refused(e) from None
        response.status_code = 202
        return ResetOut(next="code")
    try:
        await provider.reset_password(body.email, body.code, body.password)
    except (IdentityError, identity.Unavailable) as e:
        raise _refused(e) from None
    # Sessions Neon revokes on reset may still be cached here; drop them so they're asked again.
    auth.sessions.forget_email(body.email)
    signed = await _sign_in(request, session, body.email, body.password)
    if signed.next == "verify":
        _reset_proof(response, body.email)
    return ResetOut(next=signed.next, user=signed.user)


@router.get("/auth/session", response_model=SessionOut, responses=errors(503))
async def session_status(request: Request, response: Response) -> SessionOut:
    """Who the cookie speaks for, if anyone. A cookie whose session ended is cleared."""
    response.headers["Cache-Control"] = "no-store"
    token = request.cookies.get(auth.SESSION_COOKIE)
    if not token:
        return SessionOut(user=None, expired=False)
    slot = auth.slot_of(request)
    try:
        claims = await auth.session_claims(token, slot)
    except auth.AuthUnavailable:
        raise problem(
            503, "auth_unavailable", auth.AUTH_UNAVAILABLE, headers={"Cache-Control": "no-store"}
        ) from None
    except (auth.InvalidToken, auth.UnverifiedEmail):
        slot.clear()
        return SessionOut(user=None, expired=True)
    return SessionOut(user=SessionUser(email=claims.email, name=claims.name), expired=False)


@router.post("/auth/sign-out", status_code=204)
async def sign_out(request: Request) -> Response:
    """Ends the session at Neon and clears the cookie. The cookie goes even if Neon can't be
    reached, so signing out on this device always works."""
    token = request.cookies.get(auth.SESSION_COOKIE)
    if token:
        auth.sessions.forget(token)
        await _close_quietly(token)
        auth.slot_of(request).clear()
    return Response(status_code=204)


def safe_return(value: str | None) -> str | None:
    """A return path on this site: starts with `/`, not `//`, and has no backslash or control
    character a browser might read as another host. None when it isn't one."""
    if not value:
        return "/"
    if (
        len(value) > 2000
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)
    ):
        return None
    return value


def _sign_in_page(error: str) -> RedirectResponse:
    return RedirectResponse(f"{SIGN_IN_PAGE}?error={error}", status_code=303)


def _google_cookie(response: Response, name: str, value: str | None) -> None:
    secure = get_settings().cookie_secure
    if value is None:
        response.delete_cookie(
            name, path=GOOGLE_COOKIE_PATH, secure=secure, httponly=True, samesite="lax"
        )
    else:
        response.set_cookie(
            name,
            value,
            max_age=GOOGLE_COOKIE_AGE,
            path=GOOGLE_COOKIE_PATH,
            secure=secure,
            httponly=True,
            samesite="lax",
        )


def callback_origin(request: Request, claimed: str | None = None) -> str:
    """Where Google comes back to: the origin the browser started on when it's APP_URL's or
    one of TRUSTED_ORIGINS, so the cookies set on it are there to read on the way back (the
    onrender.com web address beside parleyhq.ai, or http://parley.localhost while APP_URL names
    localhost:8030). The web app names its origin in `claimed`; failing that, the Host and
    Render's X-Forwarded-Proto say it (uvicorn runs without proxy headers, since the client's
    address must come from CLIENT_IP_HEADER, so the scheme behind Render's TLS reads http).
    Only an allowed origin is ever chosen, so none of these can send Google anywhere else;
    anything else gets APP_URL's origin."""
    allowed = auth.allowed_origins()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    proto = request.headers.get("x-forwarded-proto")
    candidates = [claimed.rstrip("/") if claimed else None]
    if host:
        host = host.split(",")[0].strip()
        if proto:
            candidates.append(f"{proto.split(',')[0].strip()}://{host}")
        candidates.append(f"{request.url.scheme}://{host}")
    return next((c for c in candidates if c in allowed), identity.app_origin())


@router.get(
    "/auth/google",
    response_class=RedirectResponse,
    status_code=303,
    responses=errors(400),
)
async def google_start(
    request: Request,
    return_to: Annotated[str | None, Query(alias="return")] = None,
    origin: Annotated[str | None, Query(max_length=200)] = None,
    zone: Annotated[str | None, Query(max_length=64)] = None,
) -> RedirectResponse:
    """Sends the browser to Google by way of Neon, keeping Neon's challenge, a CSRF state, the
    return path and the browser's time zone (for a new account) in short-lived cookies for the
    callback."""
    path = safe_return(return_to)
    if path is None:
        raise problem(400, "bad_return", "That return address isn't on this site.")
    try:
        limits.check(request)
    except HTTPException:
        return _sign_in_page("rate_limited")
    state = secrets.token_urlsafe(24)
    callback = f"{callback_origin(request, origin)}/api/auth/google/callback?state={state}"
    try:
        started = await identity.get_identity().google_start(callback)
    except (IdentityError, identity.Unavailable) as e:
        log.warning("starting Google failed: %s", type(e).__name__)
        return _sign_in_page("auth_unavailable")
    response = RedirectResponse(started.url, status_code=303)
    _google_cookie(response, GOOGLE_STATE, state)
    _google_cookie(response, GOOGLE_CHALLENGE, started.challenge)
    _google_cookie(response, GOOGLE_RETURN, path)
    if zone:
        _google_cookie(response, GOOGLE_ZONE, zone)
    return response


@router.get("/auth/google/callback", response_class=RedirectResponse, status_code=303)
async def google_callback(
    request: Request,
    session: Session,
    state: str | None = None,
    error: str | None = None,
    verifier: Annotated[str | None, Query(alias="neon_auth_session_verifier")] = None,
) -> RedirectResponse:
    """Where Neon sends the browser back. Checks the state against its cookie, trades the
    verifier and the challenge for a session, sets `parley_session` and goes to the return
    path. A cancel or a mismatch goes to the sign-in page with `error`."""
    expected = request.cookies.get(GOOGLE_STATE)
    challenge = request.cookies.get(GOOGLE_CHALLENGE)
    path = safe_return(request.cookies.get(GOOGLE_RETURN)) or "/"

    def finish(response: RedirectResponse) -> RedirectResponse:
        for name in (GOOGLE_STATE, GOOGLE_CHALLENGE, GOOGLE_RETURN, GOOGLE_ZONE):
            _google_cookie(response, name, None)
        return response

    if error is not None:
        return finish(_sign_in_page("google_cancelled"))
    if not (state and expected and secrets.compare_digest(state, expected)):
        log.warning("a Google callback's state didn't match its cookie")
        return finish(_sign_in_page("google_failed"))
    if not (verifier and challenge):
        return finish(_sign_in_page("google_failed"))
    try:
        new = await identity.get_identity().google_finish(verifier, challenge)
    except identity.Unavailable:
        return finish(_sign_in_page("auth_unavailable"))
    except IdentityError:
        return finish(_sign_in_page("google_failed"))
    try:
        await _proven(request, session, new)
    except HTTPException:
        return finish(_sign_in_page("auth_unavailable"))
    return finish(RedirectResponse(path, status_code=303))


# The stand-in's Google page (AUTH_STAND_IN=true only, left out of the schema).

STAND_IN_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Google (stand-in)</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; margin: 0; padding: 48px 20px; color: #1f1d1a; }}
main {{ max-width: 380px; margin: 0 auto; }}
label {{ display: block; margin: 12px 0 4px; }}
input {{ width: 100%; box-sizing: border-box; padding: 8px; font: inherit; }}
button {{ margin: 20px 8px 0 0; padding: 8px 16px; font: inherit; }}
</style>
</head>
<body><main>
<h1>Continue with Google</h1>
<p>This page stands in for Google while AUTH_STAND_IN is on.</p>
<form method="get" action="/api/auth/stand-in/google/answer">
<input type="hidden" name="token" value="{token}">
<label for="email">Email</label>
<input id="email" name="email" type="email" autocomplete="off">
<label for="name">Name</label>
<input id="name" name="name" type="text" autocomplete="off">
<button type="submit" name="answer" value="approve">Approve</button>
<button type="submit" name="answer" value="cancel" formnovalidate>Cancel</button>
</form>
</main></body>
</html>
"""


@router.get("/auth/stand-in/google", include_in_schema=False)
async def stand_in_google(token: str) -> HTMLResponse:
    stand_in = identity.stand_in()
    if stand_in is None or stand_in.google_leg(token) is None:
        raise not_found("That page")
    return HTMLResponse(
        STAND_IN_PAGE.format(token=html.escape(token)), headers={"Cache-Control": "no-store"}
    )


@router.get("/auth/stand-in/google/answer", include_in_schema=False)
async def stand_in_google_answer(
    token: str, answer: Literal["approve", "cancel"], email: str = "", name: str = ""
) -> RedirectResponse:
    stand_in = identity.stand_in()
    if stand_in is None:
        raise not_found("That page")
    if answer == "approve":
        try:
            address: str | None = _email(email)
        except ValueError:
            raise problem(400, "bad_email", "Enter a valid email address.") from None
    else:
        address = None
    target = stand_in.google_answer(token, email=address, name=name[:100])
    if target is None:
        raise not_found("That page")
    return RedirectResponse(target, status_code=303)


class UserOut(BaseModel):
    id: str
    # From Neon Auth's token; it changes there, not in Parley.
    email: str
    name: str
    # A profile photo URL, or null for initials.
    image: str | None
    # "Pause everything" is on.
    paused_at: datetime | None
    # Who paused everything: `billing` when the trial or plan ended.
    paused_by: PausedBy | None
    billing: BillingOut
    created_at: datetime


class ConnectionSummary(BaseModel):
    """Only the provider and status are ever returned (product.md, Privacy and compliance)."""

    provider: Provider
    status: ConnectionStatus


class Me(BaseModel):
    user: UserOut
    rules: Rules
    connections: list[ConnectionSummary]


async def build_me(session: AsyncSession, user: User) -> Me:
    rows = await session.scalars(
        select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
    )
    return Me(
        user=UserOut(
            id=str(user.id),
            email=user.email,
            name=user.name,
            image=user.image,
            paused_at=user.paused_at,
            paused_by=user.paused_by,
            billing=billing_out(user, datetime.now(UTC)),
            created_at=user.created_at,
        ),
        rules=user.rules,
        connections=[ConnectionSummary.model_validate(c, from_attributes=True) for c in rows.all()],
    )


@router.get("/me", response_model=Me, responses=UNAUTHENTICATED)
async def me(user: auth.CurrentUser, session: Session) -> Me:
    await billing.settle(session, user)
    return await build_me(session, user)


async def delete_identity(request: Request, auth_id: str) -> None:
    """Delete the account at Neon Auth too. Neon's `delete-user` isn't enabled (auth.md section 9),
    so when it refuses, the row in `neon_auth."user"` goes instead, which takes its sessions and
    linked accounts with it. That row is in NEON_AUTH_DATABASE_URL's database, or DATABASE_URL's
    when that's the branch Neon Auth runs on; the role needs DELETE on it. A development account
    has nothing to delete."""
    if auth_id.startswith(auth.DEV_PREFIX):
        return
    token = request.cookies.get(auth.SESSION_COOKIE)
    try:
        if await identity.get_identity().delete_user(token, auth_id):
            return
    except identity.Unavailable as e:
        log.warning("Neon Auth couldn't delete the account, removing its row instead: %s", e)
    if auth_id.startswith(identity.STAND_IN_PREFIX):
        return
    try:
        await identity.delete_neon_auth_user(auth_id)
    except identity.Unavailable as e:
        # The Parley account still goes; signing in again would start a new, empty one.
        log.error("the Neon Auth account of a deleted recruiter is still there: %s", e)


DELETE_ATTEMPTS = 5


async def _delete_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Delete the user row, which cascades to everything they own, taking the locks in the
    order the account's own work takes them. A Writer step holds its search (`FOR NO KEY
    UPDATE`), then its candidate, then inserts rows that need the user row; a cascade that
    took the user row first would wait on that search while the step waits on the user row.
    So the searches are held first (which waits for any step under way, and keeps new ones
    out), then the candidates and their people (a step holds a candidate before their person), then
    the user row goes.

    A send holds the user row before its candidate, so it can still collide with this. Postgres
    then rolls one side back; when that's this delete, it waits a moment and runs again.
    Nothing else is written before it in this transaction, so the rollback loses nothing; the
    signals it queued are kept on the session and still go after the commit."""
    for attempt in range(DELETE_ATTEMPTS):
        try:
            await session.execute(
                select(Search.id)
                .where(Search.user_id == user_id)
                .order_by(Search.id)
                .with_for_update(key_share=True)
            )
            await session.execute(
                select(Candidate.id)
                .where(Candidate.user_id == user_id)
                .order_by(Candidate.id)
                .with_for_update()
            )
            await session.execute(
                select(Person.id)
                .where(Person.user_id == user_id)
                .order_by(Person.id)
                .with_for_update()
            )
            await session.execute(delete(User).where(User.id == user_id))
            return
        except DBAPIError as e:
            if not collided(e) or attempt == DELETE_ATTEMPTS - 1:
                raise
            log.warning("deleting an account collided with a running step, trying again")
            await session.rollback()
            await asyncio.sleep(0.1 * (attempt + 1))


@router.delete("/me", status_code=204, responses={**UNAUTHENTICATED, **errors(502)})
async def delete_account(user: auth.CurrentUser, session: Session, request: Request) -> Response:
    """Delete the account (`.docs/data-model.md` section 6): the Stripe subscription is
    cancelled first (when Stripe can't be reached nothing is deleted, so nobody is charged for an
    account that's gone), every workflow and the daily schedule stop, Google's grant is revoked,
    the files go, the user row goes with everything that hangs off it, and so does the Neon Auth
    account and its sessions. The cookie is cleared."""
    try:
        await billing.cancel_for_deletion(user)
    except (billing.BillingUnavailable, stripe.StripeError) as e:
        log.warning("cancelling a deleted account's subscription failed: %s", type(e).__name__)
        raise problem(
            502,
            "billing_failed",
            "Your plan couldn't be cancelled, so your account wasn't deleted. Try again in a "
            "minute.",
        ) from e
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
    tokens: list[str] = []
    for c in connections:
        if c.provider != "gmail":
            continue
        signals.terminate(session, signals.mailbox_workflow(c.id), why)
        try:
            tokens.append(gmail.refresh_token_of(c.secret))
        except crypto.Unsealable:
            continue
    user_id, auth_id = user.id, user.auth_id
    signals.unschedule_day(session, user_id)
    # From here a request on any of the account's sessions is signed out, so none can write
    # files or make the row again while it goes. The files go first: if that fails, nothing
    # else has, and deleting again finishes it. Google's grant and the Neon account go only
    # once the deletion has committed.
    auth.sessions.retire_sub(auth_id)
    try:
        await run_in_threadpool(storage.delete_user, user_id)
        await _delete_user(session, user_id)
        await session.commit()
    except BaseException:
        auth.sessions.restore_sub(auth_id)
        raise
    # Sent now, so a failure below can't drop them: the request session discards what's queued
    # when the route raises, and the account is already gone.
    await signals.deliver(session)
    client = gmail.gmail_client()
    try:
        if client is not None:
            for token in tokens:
                await client.revoke(token)
    except Exception:
        log.exception("revoking a deleted account's Google grant failed")
    try:
        await delete_identity(request, auth_id)
    except Exception:
        log.exception("deleting a deleted account's Neon Auth identity failed")
    if request.cookies.get(auth.SESSION_COOKIE):
        auth.slot_of(request).clear()
    return Response(status_code=204)
