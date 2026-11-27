"""Accounts and sessions: sign-up, verification, sign-in, lockout, password reset.

Ported from Sourcewell's `services/workspace/auth.py`, without organizations or OAuth sign-in.

- **Sessions** are sealed cookies holding the user id and their `session_epoch`. A password
  reset bumps the epoch, which retires every cookie issued before it.
- **Account links** (verify, reset) are signed tokens with an expiry, so no table is needed. Both
  carry a fingerprint of the current password hash, so they stop working the moment the
  password changes: each reset link resets once. A verify link also carries the session epoch,
  and it signs in only on the click that confirms the address. After that it does nothing, so a
  leaked link can't be replayed as a password-free sign-in.
- **Verification needs the password as well as the link.** Anyone can sign up any address with
  a password they pick, so the link alone only proves the clicker reads the inbox. If it
  confirmed and signed in on its own, an attacker could sign up someone else's address, wait for
  the owner to click, and keep signing in with the password they chose. Asking for the password
  on the verify page means nobody can confirm an account without both. Someone who gets the
  email without having signed up can't confirm it, and can take the address over with a
  password reset instead, which replaces the password and ends every session.
- **Lockout** is derived from the log: five `login.failed` rows for an address in 15 minutes,
  counted from its last successful sign-in or reset, lock it until the oldest of those five is
  15 minutes old. Locked attempts aren't counted, so the lock can't be extended by hammering.
"""

import hmac
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated

from fastapi import Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.db import Session
from app.errors import problem
from app.log import subject, write_log
from app.mail import reset_email, send_account_mail, verification_email
from app.settings import get_settings
from app.shapes import Footer, Rules, dump
from app.tables import Log, User

SESSION_COOKIE = "parley_session"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_PASSWORD = 200  # scrypt cost grows with input length; nobody needs more

LOCKOUT_FAILURES = 5
LOCKOUT_WINDOW = timedelta(minutes=15)

# Checked when no account matches, so a miss takes as long as a hit and response time doesn't
# reveal which addresses are registered.
_DUMMY_HASH = crypto.hash_password("parley-no-such-user")


def normalize_email(value: str) -> str:
    return value.strip().lower()


def _now() -> datetime:
    return datetime.now(UTC)


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    found = await session.scalars(select(User).where(User.email == normalize_email(email)))
    return found.first()


# --- sessions --------------------------------------------------------------------------------


def mint_session(user: User) -> str:
    return crypto.seal(f"{user.id}|{user.session_epoch}", purpose="session").decode()


def set_session_cookie(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=mint_session(user),
        max_age=s.session_ttl_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(
        key=SESSION_COOKIE, httponly=True, secure=s.cookie_secure, samesite="lax", path="/"
    )


async def user_from_cookie(session: AsyncSession, sealed: str | None) -> User | None:
    if not sealed:
        return None
    ttl = get_settings().session_ttl_days * 86400
    try:
        payload = crypto.unseal(sealed.encode(), purpose="session", ttl_seconds=ttl)
    except crypto.Unsealable:
        return None
    raw_id, _, raw_epoch = payload.partition("|")
    try:
        user_id, epoch = uuid.UUID(raw_id), int(raw_epoch)
    except ValueError:
        return None
    user = await session.get(User, user_id)
    if user is None or user.session_epoch != epoch or user.verified_at is None:
        return None
    return user


async def current_user(request: Request, session: Session) -> User:
    """FastAPI dependency: the signed-in recruiter, or a 401."""
    user = await user_from_cookie(session, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise problem(401, "unauthenticated", "Please sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


# --- account links ---------------------------------------------------------------------------


def _mint_link(kind: str, fields: list[str], ttl_minutes: int) -> str:
    """`kind|field|...|expiry`, signed. The kind stops one link type being used as another."""
    expires = int((_now() + timedelta(minutes=ttl_minutes)).timestamp())
    return crypto.sign("|".join([kind, *fields, str(expires)]))


def _read_link(token: str, kind: str, field_count: int) -> list[str] | None:
    payload = crypto.verify(token)
    if payload is None:
        return None
    parts = payload.split("|")
    if len(parts) != field_count + 2 or parts[0] != kind:
        return None
    try:
        if _now().timestamp() > int(parts[-1]):
            return None
    except ValueError:
        return None
    return parts[1:-1]


def _fingerprint(password_hash: str) -> str:
    return sha256(password_hash.encode()).hexdigest()[:16]


def verify_token(user: User) -> str:
    fields = [str(user.id), _fingerprint(user.password_hash), str(user.session_epoch)]
    return _mint_link("verify", fields, get_settings().verify_ttl_minutes)


def reset_token(user: User) -> str:
    fields = [str(user.id), _fingerprint(user.password_hash)]
    return _mint_link("reset", fields, get_settings().reset_ttl_minutes)


def verify_url(user: User) -> str:
    return f"{get_settings().app_url.rstrip('/')}/verify?token={verify_token(user)}"


def reset_url(user: User) -> str:
    return f"{get_settings().app_url.rstrip('/')}/reset?token={reset_token(user)}"


async def _user_from_link(session: AsyncSession, raw_id: str) -> User | None:
    try:
        return await session.get(User, uuid.UUID(raw_id))
    except ValueError:
        return None


# --- sign-up and verification ----------------------------------------------------------------


class EmailTaken(Exception):
    pass


async def signup(session: AsyncSession, *, email: str, name: str, password: str) -> User:
    """Create an unverified account. It can't sign in until the email is confirmed."""
    email = normalize_email(email)
    if await user_by_email(session, email) is not None:
        raise EmailTaken
    name = name.strip()
    rules = Rules(footer=Footer(name=name))
    user = User(
        email=email,
        name=name,
        password_hash=crypto.hash_password(password),
        rules=dump(rules),
    )
    try:
        # A savepoint, so a sign-up racing another for the same address gets EmailTaken rather
        # than a failed transaction.
        async with session.begin_nested():
            session.add(user)
    except IntegrityError:
        raise EmailTaken from None
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="user.signed_up",
        subject=subject("user", user.id),
    )
    return user


async def send_verification(user: User) -> bool:
    email = verification_email(
        name=user.name, url=verify_url(user), ttl_minutes=get_settings().verify_ttl_minutes
    )
    return await send_account_mail(to=user.email, email=email)


async def resend_verification(session: AsyncSession, email: str) -> None:
    """Send the link again if the address has an unverified account. Silent either way."""
    user = await user_by_email(session, email)
    if user is not None and user.verified_at is None:
        await send_verification(user)


class AlreadyVerified(Exception):
    """The link is genuine but the address was confirmed earlier, so it no longer signs in."""


class WrongPassword(Exception):
    """The link is genuine but the password isn't the one the account was created with."""


class Locked(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(retry_after)
        self.retry_after = retry_after


async def confirm_email(session: AsyncSession, token: str, password: str) -> User | None:
    """Confirm the address a verification token names and return the user, who may now be
    signed in. The password has to match too, so holding the link isn't enough on its own.

    Returns None for a forged or expired token, or one minted before the password changed or a
    reset ended the account's sessions. Raises `AlreadyVerified` for a valid token whose address
    is already confirmed (only the click that confirms it may sign in), `Locked` while the
    address is locked out, and `WrongPassword` for a password that doesn't match. A wrong
    password counts toward the lockout like a failed sign-in, and is committed here for the same
    reason as in `login`.
    """
    fields = _read_link(token, "verify", 3)
    if fields is None:
        return None
    user = await _user_from_link(session, fields[0])
    if user is None or not hmac.compare_digest(fields[1], _fingerprint(user.password_hash)):
        return None
    if fields[2] != str(user.session_epoch):
        return None
    if user.verified_at is not None:
        raise AlreadyVerified

    wait = await locked_for(session, user)
    if wait:
        raise Locked(wait)
    if not crypto.verify_password(password, user.password_hash):
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb="login.failed",
            subject=subject("user", user.id),
        )
        await session.commit()
        raise WrongPassword

    user.verified_at = _now()
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="email.verified",
        subject=subject("user", user.id),
    )
    return user


# --- sign-in and lockout ---------------------------------------------------------------------


@dataclass(frozen=True)
class LoginOutcome:
    user: User | None = None
    error: str | None = None  # invalid | locked | email_not_verified
    retry_after: int = 0


async def locked_for(session: AsyncSession, user: User) -> int:
    """Seconds until this address may try again; 0 when it isn't locked."""
    now = _now()
    who = subject("user", user.id)
    last_ok = await session.scalar(
        select(func.max(Log.created_at)).where(
            Log.subject == who, Log.verb.in_(("login.succeeded", "password.reset"))
        )
    )
    since = max(now - LOCKOUT_WINDOW, last_ok) if last_ok else now - LOCKOUT_WINDOW
    failures = list(
        await session.scalars(
            select(Log.created_at)
            .where(Log.subject == who, Log.verb == "login.failed", Log.created_at > since)
            .order_by(Log.created_at.desc())
            .limit(LOCKOUT_FAILURES)
        )
    )
    if len(failures) < LOCKOUT_FAILURES:
        return 0
    until = failures[-1] + LOCKOUT_WINDOW
    return max(1, int((until - now).total_seconds()) + 1)


async def login(session: AsyncSession, *, email: str, password: str) -> LoginOutcome:
    """Check an email and password.

    A failed attempt is committed here before the route raises its 401, because the request's
    session rolls back on any error and the failure has to count toward the lockout.
    """
    user = await user_by_email(session, email)
    if user is None:
        crypto.verify_password(password, _DUMMY_HASH)
        return LoginOutcome(error="invalid")

    wait = await locked_for(session, user)
    if wait:
        return LoginOutcome(error="locked", retry_after=wait)

    if not crypto.verify_password(password, user.password_hash):
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb="login.failed",
            subject=subject("user", user.id),
        )
        await session.commit()
        return LoginOutcome(error="invalid")

    # The password is right, so it's now safe to say something about the account.
    if user.verified_at is None:
        return LoginOutcome(error="email_not_verified")

    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="login.succeeded",
        subject=subject("user", user.id),
    )
    return LoginOutcome(user=user)


# --- password reset --------------------------------------------------------------------------


async def request_reset(session: AsyncSession, email: str) -> None:
    """Mail a reset link if the address has an account. Silent either way."""
    user = await user_by_email(session, email)
    if user is None:
        return
    mail = reset_email(
        name=user.name, url=reset_url(user), ttl_minutes=get_settings().reset_ttl_minutes
    )
    await send_account_mail(to=user.email, email=mail)


async def reset_password(session: AsyncSession, *, token: str, password: str) -> User | None:
    """Set a new password from a reset link and end every other session. None if the link is
    forged, expired or already used."""
    fields = _read_link(token, "reset", 2)
    if fields is None:
        return None
    user = await _user_from_link(session, fields[0])
    if user is None or not hmac.compare_digest(fields[1], _fingerprint(user.password_hash)):
        return None

    user.password_hash = crypto.hash_password(password)
    user.session_epoch += 1
    # Getting the link proves the recruiter controls the address.
    user.verified_at = user.verified_at or _now()
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="password.reset",
        subject=subject("user", user.id),
    )
    return user
