"""Who is calling: verify the bearer token and find or create the recruiter.

Sign-up, sign-in, email verification and password reset belong to Neon Auth (plan section 13,
M1a). The web app gets a short-lived JWT from Neon Auth's session and sends it on every call as
`Authorization: Bearer <jwt>`. This module checks it and turns it into a `user` row:

- **Neon tokens** are EdDSA (Ed25519) JWTs. They're verified against
  `{NEON_AUTH_URL}/.well-known/jwks.json`, and `iss` and `aud` must both be the auth URL's
  origin. The key set is cached and fetched again hourly, or when a token names a `kid` the cache
  doesn't have (Neon rotated its key), at most once every `REFRESH_FLOOR` seconds. A failed
  refresh keeps serving the cached keys.
- **Development tokens** come from a local Ed25519 key derived from `SECRET_KEY`, trusted only
  when `AUTH_DEV_ISSUER=true` (production refuses to start with it). Their `iss` and `aud` are
  `DEV_ISSUER`, their `sub` always starts with `dev:`, and a Neon token's `sub` never may, so
  neither issuer can speak for the other's users. Backend tests and Playwright sign in this way;
  nothing in a test calls Neon.
- Every token must say the email is verified (`emailVerified`, Better Auth's claim). The first
  request with a new `sub` creates the `user` row with default rules; later requests copy the
  token's email onto it, so a change made in Neon Auth shows up here.

There are no cookies, so there is no CSRF surface: a cross-site page can't attach the header.
"""

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets
import time
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Session
from app.errors import problem
from app.log import subject, write_log
from app.observability import set_user
from app.settings import get_settings
from app.shapes import Footer, Rules, dump
from app.tables import User

ALGORITHM = "EdDSA"
LEEWAY_SECONDS = 30
DEV_ISSUER = "parley-dev"
DEV_PREFIX = "dev:"
DEV_TOKEN_TTL = 15 * 60  # the same lifetime as a Neon Auth token

log = logging.getLogger("parley.auth")

JWKS_TTL = 60 * 60
REFRESH_FLOOR = 30.0
JWKS_TIMEOUT = 10.0


class InvalidToken(Exception):
    """The token is missing, malformed, forged, expired, or from an issuer we don't trust."""


class UnverifiedEmail(Exception):
    """The token is genuine but its email address hasn't been confirmed."""


class AuthUnavailable(Exception):
    """Neon Auth's key set couldn't be fetched, so no Neon token can be checked right now."""


@dataclass(frozen=True)
class Claims:
    sub: str
    email: str
    name: str


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def neon_issuer() -> str:
    return origin(get_settings().neon_auth_url)


# --- Neon Auth's key set ---------------------------------------------------------------------


class Jwks:
    """A cached JSON Web Key Set, fetched again on an unknown `kid` or after `JWKS_TTL`.

    - At most one fetch runs at a time: concurrent callers wait on the lock and share its result.
    - Fetches, failed or not, are at least `REFRESH_FLOOR` seconds apart, so an unreachable Neon
      costs one slow request per floor rather than one per request.
    - A failed refresh keeps the keys already cached (stale-while-error): a token whose `kid`
      is cached still verifies, and only a `kid` we have never seen answers `AuthUnavailable`.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched = 0.0  # the last successful fetch (monotonic), 0 when none
        self._attempted = 0.0  # the last fetch, successful or not
        self._error: AuthUnavailable | None = None  # why the last fetch failed, if it did
        self._lock = asyncio.Lock()

    async def _fetch(self) -> None:
        self._attempted = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=JWKS_TIMEOUT) as client:
                resp = await client.get(self.url)
            resp.raise_for_status()
            found = jwt.PyJWKSet.from_dict(resp.json())
        except (httpx.HTTPError, ValueError, jwt.PyJWKSetError) as e:
            self._error = AuthUnavailable(f"couldn't read {self.url}: {e}")
            raise self._error from e
        self._keys = {k.key_id: k for k in found.keys if k.key_id}
        self._fetched = time.monotonic()
        self._error = None

    def _due(self, kid: str) -> bool:
        now = time.monotonic()
        if self._attempted and now - self._attempted < REFRESH_FLOOR:
            return False
        if not self._fetched or now - self._fetched > JWKS_TTL:
            return True
        return kid not in self._keys

    async def key(self, kid: str) -> jwt.PyJWK:
        # While a fetch is running, wait for it rather than answer from a cache it may fill.
        if self._lock.locked() or self._due(kid):
            async with self._lock:
                # Another caller may have fetched while this one waited.
                if self._due(kid):
                    try:
                        await self._fetch()
                    except AuthUnavailable as e:
                        if kid not in self._keys:
                            raise
                        log.warning("using the cached Neon key set: %s", e)
        found = self._keys.get(kid)
        if found is not None:
            return found
        if self._error is not None:
            raise AuthUnavailable(str(self._error))
        raise InvalidToken(f"no key {kid!r} in {self.url}")


_jwks: Jwks | None = None


def neon_jwks() -> Jwks:
    global _jwks
    url = get_settings().neon_auth_url.rstrip("/") + "/.well-known/jwks.json"
    if _jwks is None or _jwks.url != url:
        _jwks = Jwks(url)
    return _jwks


def reset_jwks() -> None:
    """Forget the cached key set (tests)."""
    global _jwks
    _jwks = None


# --- the development issuer ------------------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def dev_private_key() -> Ed25519PrivateKey:
    """Derived from `SECRET_KEY`, so tokens survive an API restart and the tests, the API and
    the worker agree on it without sharing a file."""
    seed = hmac.new(
        get_settings().secret_key.encode(), b"parley:dev-issuer", hashlib.sha256
    ).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def _dev_public_bytes() -> bytes:
    return (
        dev_private_key()
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )


def dev_kid() -> str:
    return "parley-dev-" + hashlib.sha256(_dev_public_bytes()).hexdigest()[:12]


def dev_jwk() -> dict[str, str]:
    return {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": _b64url(_dev_public_bytes()),
        "kid": dev_kid(),
        "alg": ALGORITHM,
        "use": "sig",
    }


def normalize_email(value: str) -> str:
    return value.strip().lower()


def dev_sub(email: str) -> str:
    """The `sub` a development token carries for an address, and so the demo rows' `auth_id`."""
    return DEV_PREFIX + normalize_email(email)


def mint_dev_token(
    email: str, name: str = "", *, verified: bool = True, ttl: int = DEV_TOKEN_TTL
) -> str:
    """A development token shaped like Neon Auth's: `sub`, `email`, `name`, `emailVerified`.

    Each token carries a fresh `jti`. EdDSA signatures are deterministic, so without it two
    tokens minted for the same address in the same second would be byte-for-byte identical and
    a refresh couldn't be told apart from the token it replaces."""
    now = int(time.time())
    payload = {
        "iss": DEV_ISSUER,
        "aud": DEV_ISSUER,
        "sub": dev_sub(email),
        "email": normalize_email(email),
        "name": name.strip(),
        "emailVerified": verified,
        "iat": now,
        "exp": now + ttl,
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, dev_private_key(), algorithm=ALGORITHM, headers={"kid": dev_kid()})


# --- verification ----------------------------------------------------------------------------


def _decode(token: str, key: Any, issuer: str) -> dict[str, Any]:
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key=key,
            algorithms=[ALGORITHM],
            issuer=issuer,
            audience=issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as e:
        raise InvalidToken(str(e)) from e
    return claims


async def verify_token(token: str) -> Claims:
    """Check a bearer token and return who it speaks for.

    Raises `InvalidToken`, `UnverifiedEmail`, or `AuthUnavailable` when Neon's key set can't
    be fetched.
    """
    try:
        header = jwt.get_unverified_header(token)
        unverified = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as e:
        raise InvalidToken(str(e)) from e
    if header.get("alg") != ALGORITHM:
        raise InvalidToken(f"algorithm {header.get('alg')!r} isn't accepted")
    issuer = unverified.get("iss")

    if issuer == DEV_ISSUER and get_settings().auth_dev_issuer:
        claims = _decode(token, dev_private_key().public_key(), DEV_ISSUER)
        if not str(claims["sub"]).startswith(DEV_PREFIX):
            raise InvalidToken("a development token must carry a dev: subject")
    elif issuer == neon_issuer():
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise InvalidToken("the token names no key")
        key = await neon_jwks().key(kid)
        claims = _decode(token, key, issuer)
        if str(claims["sub"]).startswith(DEV_PREFIX):
            raise InvalidToken("a Neon token can't carry a dev: subject")
    else:
        raise InvalidToken(f"issuer {issuer!r} isn't trusted")

    if claims.get("emailVerified", claims.get("email_verified")) is not True:
        raise UnverifiedEmail
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        raise InvalidToken("the token carries no email")
    email = normalize_email(email)
    name = claims.get("name")
    name = name.strip() if isinstance(name, str) else ""
    return Claims(sub=str(claims["sub"]), email=email, name=name or email.split("@")[0])


# --- the recruiter ---------------------------------------------------------------------------


async def provision(session: AsyncSession, claims: Claims) -> User:
    """The `user` row for these claims, created on the first request. Two first requests in
    parallel both land on the same row."""
    user = await session.scalar(select(User).where(User.auth_id == claims.sub))
    if user is None:
        created = await session.scalar(
            insert(User)
            .values(
                auth_id=claims.sub,
                email=claims.email,
                name=claims.name,
                rules=dump(Rules(footer=Footer(name=claims.name))),
            )
            .on_conflict_do_nothing(index_elements=[User.auth_id])
            .returning(User.id)
        )
        user = await session.scalar(select(User).where(User.auth_id == claims.sub))
        if user is None:  # pragma: no cover - the row was just inserted or already there
            raise InvalidToken("the user row vanished")
        if created is not None:
            await write_log(
                session,
                user_id=user.id,
                actor="system",
                verb="user.created",
                subject=subject("user", user.id),
            )
    if user.email != claims.email:
        await write_log(
            session,
            user_id=user.id,
            actor="system",
            verb="user.email_changed",
            subject=subject("user", user.id),
            data={"from": user.email, "to": claims.email},
        )
        user.email = claims.email
    return user


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise InvalidToken("no bearer token")
    return token.strip()


_CHALLENGE = {"WWW-Authenticate": "Bearer"}


async def current_user(request: Request, session: Session) -> User:
    """FastAPI dependency: the signed-in recruiter, or a 401."""
    try:
        claims = await verify_token(bearer(request))
    except InvalidToken:
        raise problem(
            401, "unauthenticated", "Please sign in to continue.", headers=_CHALLENGE
        ) from None
    except UnverifiedEmail:
        raise problem(
            401,
            "email_not_verified",
            "Please confirm your email address, then sign in again.",
            headers=_CHALLENGE,
        ) from None
    except AuthUnavailable:
        raise problem(
            503, "auth_unavailable", "Sign-in is unavailable right now. Please try again shortly."
        ) from None
    user = await provision(session, claims)
    set_user(user.id)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
