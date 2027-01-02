"""Who is calling: find the session or the development token, verify it, and find or create the
recruiter.

The browser signs in through the API's own routes (`app.routes.auth`), which talk to Neon Auth
(`app.identity`, `.docs/neon-auth-plan.md`). The API keeps Neon's session in the first-party
`parley_session` cookie, and each request is checked like this:

- **The session cookie.** The API asks the provider for the session's JWT and checks it with
  `verify_token`, so the issuer, audience, key rotation and verified-email rules are the same
  as when the browser sent the JWT itself. The verified claims are cached per session until a
  minute before the JWT expires (Neon's last 15 minutes), so a busy session costs one call to
  Neon every 14 minutes. A session Neon no longer knows is a 401 and the cookie is cleared;
  Neon down or unreachable is a 503 (`AuthUnavailable`), never a sign-out. When Neon renews a
  session, the cookie takes the new expiry.
- **Neon tokens** are EdDSA (Ed25519) JWTs. They're verified against
  `{NEON_AUTH_URL}/.well-known/jwks.json`, and `iss` and `aud` must both be the auth URL's
  origin. The key set is cached and fetched again hourly, or when a token names a `kid` the cache
  doesn't have (Neon rotated its key), at most once every `REFRESH_FLOOR` seconds. A failed
  refresh keeps serving the cached keys. They arrive only through the session: a Neon JWT sent
  as `Authorization: Bearer` is refused.
- **Stand-in tokens** come from `app.identity.StandIn`, trusted only while `AUTH_STAND_IN=true`
  (production refuses to start with it). Their `sub` always starts with `stand-in:`.
- **Development tokens** come from a local Ed25519 key derived from `SECRET_KEY`, trusted only
  when `AUTH_DEV_ISSUER=true` (production refuses to start with it), and sent as
  `Authorization: Bearer`. Their `iss` and `aud` are `DEV_ISSUER`, their `sub` always starts
  with `dev:`, and no other issuer's `sub` may start with `dev:` or `stand-in:`, so no issuer
  can speak for another's users. Backend tests and Playwright's `openAs` sign in this way.
- Every token must say the email is verified (`emailVerified`, Better Auth's claim). The first
  request with a new `sub` creates the `user` row with default rules; later requests copy the
  token's email onto it, so a change made in Neon Auth shows up here.

**CSRF.** The cookie brings back the risk a bearer header didn't have, so `SessionCookies`
refuses a POST, PUT, PATCH or DELETE that carries `parley_session` unless its `Origin` is
APP_URL's (or one of `TRUSTED_ORIGINS`). Requests without the cookie, such as mail providers'
one-click unsubscribe, are unaffected; `SameSite=Lax` is the second line. The sign-in routes
also refuse a foreign `Origin` when one is sent, so another site can't sign a visitor in to an
account of its choosing.
"""

import asyncio
import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Annotated
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import identity
from app.db import Session
from app.errors import problem
from app.observability import set_user
from app.settings import get_settings
from app.shapes import Footer, QuietHours, Rules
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
    """Neon Auth couldn't be asked (its key set, or the session), so nobody can be checked
    right now."""


@dataclass(frozen=True)
class Claims:
    sub: str
    email: str
    name: str
    # The profile photo, when the token carries one (Google sign-ins do).
    image: str | None = None


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def neon_issuer() -> str:
    return origin(get_settings().neon_auth_url)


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
        self.fetched = 0.0  # the last successful fetch (monotonic), 0 when none
        self.attempted = 0.0  # the last fetch, successful or not
        self._error: AuthUnavailable | None = None  # why the last fetch failed, if it did
        self._lock = asyncio.Lock()

    async def _fetch(self) -> None:
        self.attempted = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=JWKS_TIMEOUT) as client:
                resp = await client.get(self.url)
            resp.raise_for_status()
            found = jwt.PyJWKSet.from_dict(resp.json())
        except (httpx.HTTPError, ValueError, jwt.PyJWKSetError) as e:
            self._error = AuthUnavailable(f"couldn't read {self.url}: {e}")
            raise self._error from e
        self._keys = {k.key_id: k for k in found.keys if k.key_id}
        self.fetched = time.monotonic()
        self._error = None

    def _due(self, kid: str) -> bool:
        now = time.monotonic()
        if self.attempted and now - self.attempted < REFRESH_FLOOR:
            return False
        if not self.fetched or now - self.fetched > JWKS_TTL:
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


def dev_sub(email: str) -> str:
    """The `sub` a development token carries for an address, and so the demo rows' `auth_id`."""
    return DEV_PREFIX + identity.normalize_email(email)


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
        "email": identity.normalize_email(email),
        "name": name.strip(),
        "emailVerified": verified,
        "iat": now,
        "exp": now + ttl,
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, dev_private_key(), algorithm=ALGORITHM, headers={"kid": dev_kid()})


def _decode(token: str, key: Ed25519PublicKey | jwt.PyJWK, issuer: str) -> dict[str, object]:
    try:
        claims: dict[str, object] = jwt.decode(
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
    """Check a token and return who it speaks for.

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

    settings = get_settings()
    if issuer == DEV_ISSUER and settings.auth_dev_issuer:
        claims = _decode(token, dev_private_key().public_key(), DEV_ISSUER)
        if not str(claims["sub"]).startswith(DEV_PREFIX):
            raise InvalidToken("a development token must carry a dev: subject")
    elif issuer == identity.STAND_IN_ISSUER and settings.auth_stand_in:
        claims = _decode(token, identity.stand_in_public_key(), identity.STAND_IN_ISSUER)
        if not str(claims["sub"]).startswith(identity.STAND_IN_PREFIX):
            raise InvalidToken("a stand-in token must carry a stand-in: subject")
    elif issuer == neon_issuer():
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise InvalidToken("the token names no key")
        key = await neon_jwks().key(kid)
        claims = _decode(token, key, issuer)
        if str(claims["sub"]).startswith((DEV_PREFIX, identity.STAND_IN_PREFIX)):
            raise InvalidToken("a Neon token can't carry a dev: or stand-in: subject")
    else:
        raise InvalidToken(f"issuer {issuer!r} isn't trusted")

    if claims.get("emailVerified", claims.get("email_verified")) is not True:
        raise UnverifiedEmail
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        raise InvalidToken("the token carries no email")
    email = identity.normalize_email(email)
    name = claims.get("name")
    name = name.strip() if isinstance(name, str) else ""
    image = claims.get("image", claims.get("picture"))
    image = image if isinstance(image, str) and image.startswith("https://") else None
    return Claims(
        sub=str(claims["sub"]), email=email, name=name or email.split("@")[0], image=image
    )


# The web app names the browser's IANA time zone on every request, so a new account starts in
# it rather than in `QuietHours`' default.
ZONE_HEADER = "x-time-zone"


def starting_hours(zone: str | None) -> QuietHours:
    """A new account's quiet hours: the default hours in the browser's zone, or the default
    zone when the browser named none or one Python doesn't know."""
    if zone and len(zone) <= 64:
        try:
            return QuietHours(tz=zone)
        except ValidationError:
            pass
    return QuietHours()


async def provision(session: AsyncSession, claims: Claims, zone: str | None = None) -> User:
    """The `user` row for these claims, created on the first request, in the browser's time
    `zone`. Two first requests in parallel both land on the same row. Raises `InvalidToken`
    rather than make a row for an account that is being deleted or was just deleted
    (`SessionCache.retire_sub`). An existing row's zone is never changed here."""
    user = await session.scalar(select(User).where(User.auth_id == claims.sub))
    if user is None:
        if sessions.retired(claims.sub):
            raise InvalidToken("the account was deleted")
        await session.scalar(
            insert(User)
            .values(
                auth_id=claims.sub,
                email=claims.email,
                name=claims.name,
                image=claims.image,
                rules=Rules(footer=Footer(name=claims.name), quiet_hours=starting_hours(zone)),
            )
            .on_conflict_do_nothing(index_elements=[User.auth_id])
            .returning(User.id)
        )
        user = (await session.scalars(select(User).where(User.auth_id == claims.sub))).one()
    if user.email != claims.email:
        user.email = claims.email
    # A token without a photo leaves the stored one alone (dev tokens carry none).
    if claims.image and user.image != claims.image:
        user.image = claims.image
    return user


SESSION_COOKIE = "parley_session"
# What may sit in a cookie value unquoted (RFC 6265's cookie-octet). Neon's value is URL-encoded.
_COOKIE_VALUE = re.compile(r"^[!#-+\--:<-\[\]-~]{1,4096}$")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SLOT_KEY = "parley.session"
JWT_MARGIN = 60  # seconds before a cached JWT expires that it's fetched again
CACHE_SIZE = 10_000
# How long a deleted account's `sub` is refused: longer than a cached session lasts (Neon's
# JWTs live 15 minutes) and than a deletion takes.
RETIRED_SECONDS = 3600


def cookie_header(value: str, expires_at: datetime | None) -> str:
    """A `Set-Cookie` value for `parley_session`; `expires_at=None` clears it."""
    secure = "; Secure" if get_settings().cookie_secure else ""
    if expires_at is None:
        return (
            f"{SESSION_COOKIE}=; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/; "
            f"HttpOnly; SameSite=Lax{secure}"
        )
    if not _COOKIE_VALUE.match(value):
        raise ValueError("a session token that can't go in a cookie")
    max_age = max(0, int((expires_at - datetime.now(UTC)).total_seconds()))
    expires = format_datetime(expires_at.astimezone(UTC), usegmt=True)
    return (
        f"{SESSION_COOKIE}={value}; Max-Age={max_age}; Expires={expires}; Path=/; HttpOnly; "
        f"SameSite=Lax{secure}"
    )


class SessionSlot:
    """What this response should do to `parley_session`, written by the routes and
    `current_user` and turned into a `Set-Cookie` header by `SessionCookies`. A slot rather
    than `response.set_cookie`, so it works whatever the route returns."""

    def __init__(self) -> None:
        self.header: str | None = None

    def issue(self, session: identity.NewSession) -> None:
        self.header = cookie_header(session.token, session.expires_at)

    def renew(self, token: str, expires_at: datetime) -> None:
        self.header = cookie_header(token, expires_at)

    def clear(self) -> None:
        self.header = cookie_header("", None)


def slot_of(request: Request) -> SessionSlot:
    found = request.scope.get(SLOT_KEY)
    if isinstance(found, SessionSlot):
        return found
    # Outside the middleware (a route called directly): a slot nobody reads.
    slot = SessionSlot()
    request.scope[SLOT_KEY] = slot
    return slot


def allowed_origins() -> set[str]:
    settings = get_settings()
    return {origin(settings.app_url), *settings.trusted_origins}


def _bad_origin() -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "detail": {
                "code": "bad_origin",
                "message": "This request came from another site, so Parley refused it.",
            }
        },
    )


class SessionCookies:
    """Pure ASGI middleware: the Origin check for requests that carry `parley_session` (and
    for the sign-in routes), and the `Set-Cookie` header from the request's `SessionSlot`."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if scope.get("method") in UNSAFE_METHODS:
            sent_origin = headers.get("origin")
            has_cookie = SESSION_COOKIE in cookie_parser(headers.get("cookie", ""))
            signing_in = str(scope.get("path", "")).startswith("/api/auth/")
            if (has_cookie or (signing_in and sent_origin is not None)) and (
                sent_origin not in allowed_origins()
            ):
                await _bad_origin()(scope, receive, send)
                return
        slot = SessionSlot()
        scope[SLOT_KEY] = slot

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start" and slot.header is not None:
                out = list(message.get("headers", []))
                out.append((b"set-cookie", slot.header.encode("latin-1")))
                message = {**message, "headers": out}
            await send(message)

        await self.app(scope, receive, send_with_cookie)


@dataclass
class _Cached:
    claims: Claims
    fresh_until: float  # epoch seconds


class SessionCache:
    """Verified claims per session, keyed by a hash of the cookie so the cache never holds a
    usable token. Bounded, oldest out first. One process holds it; more API instances would
    each keep their own, which only costs extra calls to Neon."""

    def __init__(self, size: int = CACHE_SIZE) -> None:
        self.size = size
        self._entries: OrderedDict[str, _Cached] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        self._retired: dict[str, float] = {}

    @staticmethod
    def key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def get(self, token: str) -> Claims | None:
        found = self._entries.get(self.key(token))
        if found is None or found.fresh_until <= time.time():
            return None
        return found.claims

    def put(self, token: str, claims: Claims, fresh_until: float) -> None:
        key = self.key(token)
        self._entries[key] = _Cached(claims, fresh_until)
        self._entries.move_to_end(key)
        while len(self._entries) > self.size:
            self._entries.popitem(last=False)

    def lock(self, token: str) -> asyncio.Lock:
        key = self.key(token)
        if len(self._locks) > self.size:
            self._locks = {k: v for k, v in self._locks.items() if v.locked()}
        return self._locks.setdefault(key, asyncio.Lock())

    def forget(self, token: str) -> None:
        self._entries.pop(self.key(token), None)

    def forget_email(self, email: str) -> None:
        """Every cached session of this address: a password reset ends them all."""
        email = identity.normalize_email(email)
        for key in [k for k, v in self._entries.items() if v.claims.email == email]:
            del self._entries[key]

    def retire_sub(self, sub: str) -> None:
        """Forget every cached session of this account and refuse it for `RETIRED_SECONDS`:
        deleting an account calls this before its commit, so a request on the same session
        that arrives meanwhile is signed out instead of making the row again. Only this process
        knows; another API instance refuses the account once Neon has ended its sessions."""
        now = time.time()
        self._retired = {s: until for s, until in self._retired.items() if until > now}
        self._retired[sub] = now + RETIRED_SECONDS
        for key in [k for k, v in self._entries.items() if v.claims.sub == sub]:
            del self._entries[key]

    def restore_sub(self, sub: str) -> None:
        """Undo `retire_sub` for a deletion that failed before its commit."""
        self._retired.pop(sub, None)

    def retired(self, sub: str) -> bool:
        return self._retired.get(sub, 0) > time.time()

    def clear(self) -> None:
        self._entries.clear()
        self._locks.clear()
        self._retired.clear()


sessions = SessionCache()


async def session_claims(token: str, slot: SessionSlot) -> Claims:
    """Who the session cookie speaks for. Raises `InvalidToken` (and clears the cookie) when the
    session has ended, `AuthUnavailable` when Neon can't be asked."""
    cached = sessions.get(token)
    if cached is not None:
        return cached
    async with sessions.lock(token):
        cached = sessions.get(token)
        if cached is not None:
            return cached
        try:
            state = await identity.get_identity().session(token)
        except identity.Unavailable as e:
            raise AuthUnavailable(str(e)) from None
        except identity.IdentityError as e:
            raise InvalidToken(type(e).__name__) from None
        if state is None:
            sessions.forget(token)
            slot.clear()
            raise InvalidToken("the session has ended")
        try:
            unverified = jwt.decode(state.jwt, options={"verify_signature": False})
        except jwt.PyJWTError as e:
            raise InvalidToken(str(e)) from None
        if unverified.get("iss") == DEV_ISSUER:
            raise InvalidToken("a session can't carry a development token")
        claims = await verify_token(state.jwt)
        exp = unverified.get("exp")
        if isinstance(exp, int | float):
            sessions.put(token, claims, float(exp) - JWT_MARGIN)
        if state.renewed:
            slot.renew(token, state.expires_at)
        return claims


def reset_sessions() -> None:
    """Forget every cached session (tests)."""
    sessions.clear()


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise InvalidToken("no bearer token")
    return token.strip()


async def verify_bearer(token: str) -> Claims:
    """A bearer token is a development token or nothing: Neon's JWTs now come only through
    the session cookie."""
    try:
        issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
    except jwt.PyJWTError as e:
        raise InvalidToken(str(e)) from e
    if issuer != DEV_ISSUER:
        raise InvalidToken("only development tokens are accepted as a bearer")
    return await verify_token(token)


async def identify(request: Request) -> Claims:
    """The claims for this request: the bearer header when there is one, else the session.
    An account being deleted is signed out."""
    if request.headers.get("authorization"):
        claims = await verify_bearer(bearer(request))
    elif token := request.cookies.get(SESSION_COOKIE):
        claims = await session_claims(token, slot_of(request))
    else:
        raise InvalidToken("not signed in")
    if sessions.retired(claims.sub):
        raise InvalidToken("the account was deleted")
    return claims


_CHALLENGE = {"WWW-Authenticate": "Bearer"}
AUTH_UNAVAILABLE = "Sign-in is unavailable right now. Please try again shortly."


async def current_user(request: Request, session: Session) -> User:
    """FastAPI dependency: the signed-in recruiter, or a 401."""
    try:
        claims = await identify(request)
        user = await provision(session, claims, request.headers.get(ZONE_HEADER))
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
        raise problem(503, "auth_unavailable", AUTH_UNAVAILABLE) from None
    set_user(user.id)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
