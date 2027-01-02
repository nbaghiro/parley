"""Who someone is: the conversation with Neon Auth, held by the API (`.docs/auth.md`).

Neon Auth (Better Auth, run by Neon) keeps every account: addresses, passwords, codes, Google
links and sessions. Parley never stores a password. The browser talks only to the API's own
routes (`app.routes.auth`), and the API talks to Neon, so the session lives in a first-party
cookie (`parley_session`) instead of Neon's, which Safari would block as third-party once the
app runs on its own domain.

Two providers sit behind one interface, `Identity`:

- **`Neon`** calls the handful of Better Auth endpoints the plan pins (section 9), over httpx.
  Every call sends `Origin: APP_URL`, which the branch must list as trusted. The session is the
  signed value of Neon's `__Secure-neon-auth.session_token` cookie, sent back on its own; the
  bare `token` in the JSON bodies isn't enough. Neon answering 5xx, or not answering, raises
  `Unavailable` (a 503, never a sign-out). A fresh `httpx.AsyncClient` per call keeps one
  person's cookies from ever reaching another's request.
- **`StandIn`** (`AUTH_STAND_IN=true`) keeps accounts in memory for tests and Playwright: any
  address, passwords hashed with scrypt, the code is always `000000`, three wrong codes spend
  it, and Google is a page the API serves with Approve and Cancel. Its JWTs come from a local
  issuer keyed from `SECRET_KEY`, which `app.auth.verify_token` trusts only while the flag is
  on. Production refuses to start with it.

Both answer the same way where Neon's behaviour matters to the routes: an existing address
signing up again gets no code and no change, a wrong password and an unknown address raise the
same `WrongPassword`, an unverified address with the right password raises `EmailNotVerified`,
sending a code never says whether the address has an account, and signing in with a code on
an unknown address creates a verified account with no password.

**A password set before the address was proven isn't trusted.** Sign-up stores the password
before the code is entered, so anyone can sign up with someone else's address. If the owner
later proves the address by code or Google, Neon (and the stand-in) mark that same account
verified and keep the stranger's password, which would then sign in. So the first time an
account is proven that way and Parley has no `user` row for it yet (the row is made at the
first verified sign-in, `app.routes.auth`), `drop_unproven_password` removes the password, ends
every other session and resets the name. On Neon that's SQL on its `neon_auth` tables, through
`NEON_AUTH_DATABASE_URL` (or `DATABASE_URL`, when that's the branch Neon Auth runs on). An
owner who proves the address with a reset instead keeps the new password, and `rename` (Better
Auth's `update-user`) replaces the name sign-up chose.
"""

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from urllib.parse import unquote, urlencode, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.db import get_engine
from app.settings import engine_options, get_settings

log = logging.getLogger("parley.identity")

CodeKind = Literal["email-verification", "sign-in", "forget-password"]

NEON_TIMEOUT = 15.0
NEON_SESSION = "__Secure-neon-auth.session_token"
# Neon sets the Google challenge under its own name and a misspelled twin; either may be the
# one it reads back.
NEON_CHALLENGES = ("__Secure-neon-auth.session_challenge", "__Secure-neon-auth.session_challange")
SESSION_DAYS = 7  # Neon's lifetime, which the stand-in copies
RENEW_AFTER = timedelta(days=1)  # Neon renews a session once a day of its seven has gone

STAND_IN_ISSUER = "parley-stand-in"
STAND_IN_PREFIX = "stand-in:"
STAND_IN_CODE = "000000"
CODE_TRIES = 3  # wrong codes allowed; the next one spends the code, as on Neon
CODE_TTL = 300
JWT_TTL = 15 * 60


class IdentityError(Exception):
    """Neon (or the stand-in) refused the request for a reason the person can act on."""


class WrongPassword(IdentityError):
    """A wrong password or an unknown address: deliberately the same."""


class EmailNotVerified(IdentityError):
    """The password is right but the address never entered its code."""


class WrongCode(IdentityError):
    """The code doesn't match, or there's no code waiting for that address."""


class CodeExpired(IdentityError):
    pass


class TooManyAttempts(IdentityError):
    """Three wrong codes: this one is spent, and a new one has to be sent."""


class WeakPassword(IdentityError):
    """Neon's own password rules refused it (Parley checks 8 to 200 characters first)."""


class Throttled(IdentityError):
    """Neon's own rate limit answered."""


class GoogleFailed(IdentityError):
    """The Google leg came back without a session: a stale or mismatched verifier."""


class Unavailable(Exception):
    """Neon answered 5xx, couldn't be reached, or answered something the API doesn't expect.
    The routes answer 503 instead of signing anyone out."""


@dataclass(frozen=True)
class NewSession:
    """A session just opened. `token` is what `parley_session` carries."""

    token: str
    expires_at: datetime


@dataclass(frozen=True)
class SessionState:
    """A live session: a JWT for `app.auth.verify_token`, and its expiry. `renewed` means the
    provider moved the expiry, so the cookie should carry the new one."""

    jwt: str
    expires_at: datetime
    renewed: bool


@dataclass(frozen=True)
class GoogleStart:
    """Where to send the browser, and the challenge to keep for the callback."""

    url: str
    challenge: str


class Identity(Protocol):
    async def sign_up(self, name: str, email: str, password: str) -> None: ...
    async def sign_in(self, email: str, password: str) -> NewSession: ...
    async def send_code(self, email: str, kind: CodeKind) -> None: ...
    async def verify_email(self, email: str, code: str) -> NewSession: ...
    async def sign_in_with_code(self, email: str, code: str) -> NewSession: ...
    async def reset_password(self, email: str, code: str, password: str) -> None: ...
    async def session(self, token: str) -> SessionState | None: ...
    async def sign_out(self, token: str) -> None: ...
    async def google_start(self, callback_url: str) -> GoogleStart: ...
    async def google_finish(self, verifier: str, challenge: str) -> NewSession: ...
    async def delete_user(self, token: str | None, auth_id: str) -> bool:
        """True when the provider deleted the account itself; False when it refused, and the
        caller falls back to deleting the row in `neon_auth."user"`."""
        ...

    async def drop_unproven_password(self, auth_id: str, keep: str, name: str) -> bool:
        """Remove the account's password, end every session but `keep` and set its name to
        `name`. True when there was a password to remove."""
        ...

    async def rename(self, token: str, name: str) -> None:
        """Set the name of the account `token`'s session belongs to."""
        ...


def normalize_email(value: str) -> str:
    return value.strip().lower()


def _now() -> datetime:
    return datetime.now(UTC)


_engines: dict[str, AsyncEngine] = {}


def neon_auth_engine() -> AsyncEngine:
    """The database holding Neon Auth's `neon_auth` schema: `NEON_AUTH_DATABASE_URL`, or the
    app's own database when that isn't set (production, where both are the `main` branch)."""
    url = get_settings().neon_auth_database_url
    if not url:
        return get_engine()
    if url not in _engines:
        _engines[url] = create_async_engine(
            **engine_options(url), pool_pre_ping=True, pool_size=2, max_overflow=2
        )
    return _engines[url]


async def dispose_neon_auth_engine() -> None:
    """Close the `neon_auth` engine's connections, when it isn't the app's own."""
    while _engines:
        await _engines.popitem()[1].dispose()


async def delete_neon_auth_user(auth_id: str) -> None:
    """Delete the account's row in `neon_auth."user"`, which takes its sessions and linked
    accounts with it. Raises `Unavailable` when the table can't be reached."""
    try:
        async with neon_auth_engine().begin() as conn:
            await conn.execute(
                text('delete from neon_auth."user" where id::text = :id'), {"id": auth_id}
            )
    except SQLAlchemyError as e:
        raise Unavailable(f"neon_auth couldn't be reached ({type(e).__name__})") from None


# What `delete_neon_auth_user` and `Neon.drop_unproven_password` do to Neon's tables, by table
# name in the `neon_auth` schema. A DELETE or UPDATE with a WHERE clause needs SELECT as well.
NEON_AUTH_GRANTS = {
    "account": ("SELECT", "DELETE"),
    "session": ("SELECT", "DELETE"),
    "user": ("SELECT", "UPDATE", "DELETE"),
}


async def neon_auth_problems(conn: AsyncConnection) -> list[str]:
    """What this connection's role can't do to the `neon_auth` tables the API edits, one line
    per table; empty when it can do all of it. Looked up in the catalog, so a missing schema or
    table, or a schema the role can't use, is reported rather than raised."""
    pairs = [(table, p) for table, privileges in NEON_AUTH_GRANTS.items() for p in privileges]
    rows = await conn.execute(
        text(
            "select t.name, t.privilege, c.oid is not null, c.oid is not null "
            "and has_schema_privilege(n.oid, 'USAGE') "
            "and has_table_privilege(c.oid, t.privilege) "
            "from unnest(cast(:names as text[]), cast(:privileges as text[])) "
            "as t(name, privilege) "
            "left join pg_namespace n on n.nspname = 'neon_auth' "
            "left join pg_class c on c.relnamespace = n.oid and c.relname = t.name"
        ),
        {"names": [t for t, _ in pairs], "privileges": [p for _, p in pairs]},
    )
    absent: set[str] = set()
    missing: set[tuple[str, str]] = set()
    for name, privilege, exists, granted in rows.all():
        if not exists:
            absent.add(name)
        elif not granted:
            missing.add((name, privilege))
    problems: list[str] = []
    for name, privileges in NEON_AUTH_GRANTS.items():
        lacking = [p for p in privileges if (name, p) in missing]
        if name in absent:
            problems.append(
                f"neon_auth.\"{name}\" doesn't exist in this database, so it isn't the one "
                "Neon Auth uses"
            )
        elif lacking:
            problems.append(f'the database role lacks {", ".join(lacking)} on neon_auth."{name}"')
    return problems


async def refuse_without_neon_auth() -> None:
    """Production startup: raise when the `neon_auth` tables are missing or the role can't
    change them, since every new account's first sign-in would then answer 503. A database
    that can't be reached at all is only logged, so a blip doesn't stop the API starting;
    /api/health reports it."""
    try:
        async with neon_auth_engine().connect() as conn:
            problems = await neon_auth_problems(conn)
    except (SQLAlchemyError, OSError) as e:
        log.error("couldn't check the neon_auth tables at startup (%s)", type(e).__name__)
        return
    if problems:
        listed = "\n  - ".join(problems)
        raise RuntimeError(
            "Parley's API can't start in production: first sign-ins would fail because of the "
            f"neon_auth tables in DATABASE_URL (or NEON_AUTH_DATABASE_URL):\n  - {listed}"
        )


@dataclass(frozen=True)
class _SetCookie:
    name: str
    value: str
    max_age: int | None

    @classmethod
    def parse(cls, header: str) -> "_SetCookie":
        first, *rest = (p.strip() for p in header.split(";"))
        name, _, value = first.partition("=")
        max_age: int | None = None
        for part in rest:
            key, _, v = part.partition("=")
            if key.lower() == "max-age":
                try:
                    max_age = int(v)
                except ValueError:
                    max_age = None
        return cls(name=name.strip(), value=value.strip(), max_age=max_age)

    @property
    def cleared(self) -> bool:
        return not self.value or (self.max_age is not None and self.max_age <= 0)


def _cookies(resp: httpx.Response) -> dict[str, _SetCookie]:
    return {c.name: c for c in map(_SetCookie.parse, resp.headers.get_list("set-cookie"))}


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class Neon:
    """Neon Auth's REST surface, as recorded in section 9 of the plan."""

    def __init__(self, base_url: str, origin: str, *, timeout: float = NEON_TIMEOUT) -> None:
        self.base_url = base_url.rstrip("/")
        self.origin = origin
        self.timeout = timeout

    async def _call(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"Origin": self.origin, "Accept": "application/json"}
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                resp = await client.request(
                    method, f"{self.base_url}/{path}", json=body, params=params, headers=headers
                )
        except httpx.HTTPError as e:
            # The exception's text can hold the URL, and the URL a verifier: name the type only.
            raise Unavailable(f"Neon Auth couldn't be reached ({type(e).__name__})") from None
        if resp.status_code >= 500:
            raise Unavailable(f"Neon Auth answered {resp.status_code} to {path}")
        return resp

    @staticmethod
    def _code(resp: httpx.Response) -> str:
        try:
            data = resp.json()
        except ValueError:
            return ""
        code = data.get("code") if isinstance(data, dict) else None
        return code if isinstance(code, str) else ""

    def _refuse(self, resp: httpx.Response, path: str) -> IdentityError | Unavailable:
        """The exception for a 4xx answer. Only the status and Neon's error code are logged."""
        code = self._code(resp)
        status = resp.status_code
        if status == 401 and code == "INVALID_EMAIL_OR_PASSWORD":
            return WrongPassword()
        if status == 403 and code == "EMAIL_NOT_VERIFIED":
            return EmailNotVerified()
        if code in ("INVALID_OTP", "OTP_NOT_FOUND", "INVALID_CODE"):
            return WrongCode()
        if code in ("OTP_EXPIRED", "CODE_EXPIRED"):
            return CodeExpired()
        if code == "TOO_MANY_ATTEMPTS":
            return TooManyAttempts()
        if code in ("PASSWORD_TOO_SHORT", "PASSWORD_TOO_LONG", "INVALID_PASSWORD"):
            return WeakPassword()
        if status == 429:
            return Throttled()
        if code == "INVALID_ORIGIN":
            log.error("Neon Auth refused APP_URL's origin: add it to the branch's trusted domains")
        else:
            log.warning("Neon Auth answered %s %s to %s", status, code or "(no code)", path)
        return Unavailable(f"Neon Auth answered {status} {code} to {path}")

    def _opened(self, resp: httpx.Response) -> NewSession:
        cookie = _cookies(resp).get(NEON_SESSION)
        if cookie is None or cookie.cleared:
            raise Unavailable("Neon Auth answered 200 without a session cookie")
        expires = None
        if cookie.max_age is not None:
            expires = _now() + timedelta(seconds=cookie.max_age)
        else:
            try:
                data = resp.json()
            except ValueError:
                data = None
            if isinstance(data, dict) and isinstance(data.get("session"), dict):
                expires = _parse_time(data["session"].get("expiresAt"))
        return NewSession(token=cookie.value, expires_at=expires or _now() + timedelta(days=7))

    async def _post(self, path: str, body: dict[str, str]) -> httpx.Response:
        resp = await self._call("POST", path, body=body)
        if resp.status_code != 200:
            raise self._refuse(resp, path)
        return resp

    async def sign_up(self, name: str, email: str, password: str) -> None:
        await self._post("sign-up/email", {"name": name, "email": email, "password": password})

    async def sign_in(self, email: str, password: str) -> NewSession:
        return self._opened(
            await self._post("sign-in/email", {"email": email, "password": password})
        )

    async def send_code(self, email: str, kind: CodeKind) -> None:
        await self._post("email-otp/send-verification-otp", {"email": email, "type": kind})

    async def verify_email(self, email: str, code: str) -> NewSession:
        body = {"email": email, "otp": code}
        return self._opened(await self._post("email-otp/verify-email", body))

    async def sign_in_with_code(self, email: str, code: str) -> NewSession:
        return self._opened(await self._post("sign-in/email-otp", {"email": email, "otp": code}))

    async def reset_password(self, email: str, code: str, password: str) -> None:
        await self._post(
            "email-otp/reset-password", {"email": email, "otp": code, "password": password}
        )

    async def session(self, token: str) -> SessionState | None:
        resp = await self._call(
            "GET",
            "get-session",
            params={"disableCookieCache": "true"},
            cookies={NEON_SESSION: token},
        )
        if resp.status_code != 200:
            raise self._refuse(resp, "get-session")
        try:
            data = resp.json()
        except ValueError:
            raise Unavailable("get-session answered something other than JSON") from None
        if not isinstance(data, dict) or not isinstance(data.get("session"), dict):
            return None
        expires = _parse_time(data["session"].get("expiresAt"))
        renewed = False
        cookie = _cookies(resp).get(NEON_SESSION)
        if cookie is not None and not cookie.cleared:
            renewed = True
            if cookie.max_age is not None:
                expires = _now() + timedelta(seconds=cookie.max_age)
        if expires is None:
            raise Unavailable("get-session answered a session with no expiry")
        token_jwt = resp.headers.get("set-auth-jwt") or await self._jwt(token)
        return SessionState(jwt=token_jwt, expires_at=expires, renewed=renewed)

    async def _jwt(self, token: str) -> str:
        resp = await self._call("GET", "token", cookies={NEON_SESSION: token})
        if resp.status_code != 200:
            raise self._refuse(resp, "token")
        try:
            value = resp.json().get("token")
        except (ValueError, AttributeError):
            value = None
        if not isinstance(value, str):
            raise Unavailable("Neon Auth's token endpoint answered no token")
        return value

    async def sign_out(self, token: str) -> None:
        resp = await self._call("POST", "sign-out", body={}, cookies={NEON_SESSION: token})
        if resp.status_code != 200:
            raise self._refuse(resp, "sign-out")

    async def google_start(self, callback_url: str) -> GoogleStart:
        body = {"provider": "google", "callbackURL": callback_url}
        resp = await self._post("sign-in/social", body)
        try:
            url = resp.json().get("url")
        except (ValueError, AttributeError):
            url = None
        cookies = _cookies(resp)
        challenge = next(
            (cookies[n].value for n in NEON_CHALLENGES if n in cookies and not cookies[n].cleared),
            None,
        )
        if not isinstance(url, str) or not url.startswith("https://") or challenge is None:
            raise Unavailable("sign-in/social answered no URL or no challenge")
        return GoogleStart(url=url, challenge=challenge)

    async def google_finish(self, verifier: str, challenge: str) -> NewSession:
        resp = await self._call(
            "GET",
            "get-session",
            params={"neon_auth_session_verifier": verifier},
            cookies=dict.fromkeys(NEON_CHALLENGES, challenge),
        )
        if resp.status_code != 200:
            # A stale or unknown verifier answers `400 VERIFICATION_NOT_FOUND` (found by
            # `make neon-check`): the person should start again, not be told Neon is down. Only
            # an untrusted origin, which no retry fixes, stays `Unavailable`.
            error = self._refuse(resp, "get-session")
            if isinstance(error, IdentityError) or self._code(resp) != "INVALID_ORIGIN":
                raise GoogleFailed()
            raise error
        cookie = _cookies(resp).get(NEON_SESSION)
        if cookie is None or cookie.cleared:
            raise GoogleFailed()
        return self._opened(resp)

    async def delete_user(self, token: str | None, auth_id: str) -> bool:
        if token is None:
            return False
        resp = await self._call("POST", "delete-user", body={}, cookies={NEON_SESSION: token})
        # Neon answers 404: the endpoint isn't enabled (`.docs/auth.md` section 9).
        return resp.status_code == 200

    async def rename(self, token: str, name: str) -> None:
        # Better Auth's `update-user` answers `{"status": true}` and sets the session cookie
        # again with the same token, which the caller already holds.
        resp = await self._call(
            "POST", "update-user", body={"name": name}, cookies={NEON_SESSION: token}
        )
        if resp.status_code != 200:
            raise self._refuse(resp, "update-user")

    async def drop_unproven_password(self, auth_id: str, keep: str, name: str) -> bool:
        # Better Auth keeps the password on the `credential` row of `neon_auth.account`, and
        # each session's bare token (the part of the cookie before the signature) in
        # `neon_auth.session`. No endpoint removes a password without knowing it.
        bare = unquote(keep).split(".", 1)[0]
        try:
            async with neon_auth_engine().begin() as conn:
                dropped = await conn.execute(
                    text(
                        'delete from neon_auth.account where "userId"::text = :id '
                        "and \"providerId\" = 'credential' returning id"
                    ),
                    {"id": auth_id},
                )
                if not dropped.all():
                    return False
                await conn.execute(
                    text(
                        'delete from neon_auth.session where "userId"::text = :id '
                        "and token <> :keep"
                    ),
                    {"id": auth_id, "keep": bare},
                )
                await conn.execute(
                    text('update neon_auth."user" set name = :name where id::text = :id'),
                    {"id": auth_id, "name": name},
                )
        except SQLAlchemyError as e:
            raise Unavailable(f"neon_auth couldn't be reached ({type(e).__name__})") from None
        return True


def stand_in_private_key() -> Ed25519PrivateKey:
    """Derived from `SECRET_KEY` under its own label, so it's never the development issuer's."""
    seed = hmac.new(get_settings().secret_key.encode(), b"parley:stand-in", hashlib.sha256)
    return Ed25519PrivateKey.from_private_bytes(seed.digest())


def stand_in_public_key() -> Ed25519PublicKey:
    return stand_in_private_key().public_key()


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def _password_matches(password: str, stored: str) -> bool:
    salt, _, _ = stored.partition("$")
    return hmac.compare_digest(_hash_password(password, base64.b64decode(salt)), stored)


@dataclass
class _Account:
    id: str
    email: str
    name: str
    password: str | None  # the scrypt hash; None for an account made by code or Google
    verified: bool


@dataclass
class _Code:
    expires: float
    wrong: int = 0


@dataclass
class _Session:
    account_id: str
    expires_at: datetime
    created_at: datetime = field(default_factory=_now)


@dataclass
class _GoogleLeg:
    callback_url: str
    challenge: str
    account_id: str | None = None


class StandIn:
    """Neon Auth's behaviour, in memory. Not safe for production (it's refused there)."""

    def __init__(self) -> None:
        self.accounts: dict[str, _Account] = {}  # by email
        self.codes: dict[tuple[CodeKind, str], _Code] = {}
        self.sessions: dict[str, _Session] = {}
        self.google: dict[str, _GoogleLeg] = {}  # by the init token
        self.verifiers: dict[str, _GoogleLeg] = {}
        self.sent: list[tuple[CodeKind, str]] = []  # every code "emailed", for tests
        self._lock = asyncio.Lock()

    # The codes.

    def _send(self, email: str, kind: CodeKind) -> None:
        self.codes[(kind, email)] = _Code(expires=time.monotonic() + CODE_TTL)
        self.sent.append((kind, email))

    def _check(self, email: str, kind: CodeKind, code: str) -> None:
        pending = self.codes.get((kind, email))
        if pending is None:
            raise WrongCode()
        if time.monotonic() > pending.expires:
            del self.codes[(kind, email)]
            raise CodeExpired()
        if not hmac.compare_digest(code, STAND_IN_CODE):
            pending.wrong += 1
            if pending.wrong > CODE_TRIES:
                del self.codes[(kind, email)]
                raise TooManyAttempts()
            raise WrongCode()
        del self.codes[(kind, email)]

    # Sessions.

    def _open(self, account: _Account) -> NewSession:
        token = secrets.token_urlsafe(32)
        expires = _now() + timedelta(days=SESSION_DAYS)
        self.sessions[token] = _Session(account_id=account.id, expires_at=expires)
        return NewSession(token=token, expires_at=expires)

    def _account_by_id(self, account_id: str) -> _Account | None:
        return next((a for a in self.accounts.values() if a.id == account_id), None)

    def mint(self, account: _Account) -> str:
        now = int(time.time())
        payload = {
            "iss": STAND_IN_ISSUER,
            "aud": STAND_IN_ISSUER,
            "sub": STAND_IN_PREFIX + account.id,
            "email": account.email,
            "name": account.name,
            "emailVerified": account.verified,
            "iat": now,
            "exp": now + JWT_TTL,
            "jti": secrets.token_urlsafe(16),
        }
        return jwt.encode(payload, stand_in_private_key(), algorithm="EdDSA")

    # The interface.

    async def sign_up(self, name: str, email: str, password: str) -> None:
        email = normalize_email(email)
        async with self._lock:
            if email in self.accounts:
                return  # as on Neon: no code, no change to the real account
            self.accounts[email] = _Account(
                id=str(uuid.uuid4()),
                email=email,
                name=name.strip(),
                password=_hash_password(password),
                verified=False,
            )
            self._send(email, "email-verification")

    async def sign_in(self, email: str, password: str) -> NewSession:
        account = self.accounts.get(normalize_email(email))
        if (
            account is None
            or account.password is None
            or not _password_matches(password, account.password)
        ):
            raise WrongPassword()
        if not account.verified:
            raise EmailNotVerified()
        return self._open(account)

    async def send_code(self, email: str, kind: CodeKind) -> None:
        self._send(normalize_email(email), kind)

    async def verify_email(self, email: str, code: str) -> NewSession:
        email = normalize_email(email)
        self._check(email, "email-verification", code)
        account = self.accounts.get(email)
        if account is None:
            raise WrongCode()
        account.verified = True
        return self._open(account)

    async def sign_in_with_code(self, email: str, code: str) -> NewSession:
        email = normalize_email(email)
        self._check(email, "sign-in", code)
        account = self.accounts.get(email)
        if account is None:  # as on Neon: a verified account with no password
            account = _Account(
                id=str(uuid.uuid4()),
                email=email,
                name=email.split("@")[0],
                password=None,
                verified=True,
            )
            self.accounts[email] = account
        account.verified = True
        return self._open(account)

    async def reset_password(self, email: str, code: str, password: str) -> None:
        email = normalize_email(email)
        self._check(email, "forget-password", code)
        account = self.accounts.get(email)
        if account is None:
            raise WrongCode()
        account.password = _hash_password(password)
        # "Revoke sessions on password reset", which the plan turns on for every branch.
        for token, s in list(self.sessions.items()):
            if s.account_id == account.id:
                del self.sessions[token]

    async def session(self, token: str) -> SessionState | None:
        found = self.sessions.get(token)
        if found is None:
            return None
        now = _now()
        if found.expires_at <= now:
            del self.sessions[token]
            return None
        account = self._account_by_id(found.account_id)
        if account is None:
            del self.sessions[token]
            return None
        renewed = False
        if found.expires_at - now < timedelta(days=SESSION_DAYS) - RENEW_AFTER:
            found.expires_at = now + timedelta(days=SESSION_DAYS)
            renewed = True
        return SessionState(jwt=self.mint(account), expires_at=found.expires_at, renewed=renewed)

    async def sign_out(self, token: str) -> None:
        self.sessions.pop(token, None)

    async def google_start(self, callback_url: str) -> GoogleStart:
        token = secrets.token_urlsafe(16)
        challenge = secrets.token_urlsafe(32)
        self.google[token] = _GoogleLeg(callback_url=callback_url, challenge=challenge)
        return GoogleStart(
            url="/api/auth/stand-in/google?" + urlencode({"token": token}), challenge=challenge
        )

    def google_leg(self, token: str) -> _GoogleLeg | None:
        return self.google.get(token)

    def google_answer(self, token: str, *, email: str | None, name: str = "") -> str | None:
        """Approve (with an address) or cancel (without) the stand-in's Google page. Returns
        where the browser goes next: the callback, with a verifier or with `error`."""
        leg = self.google.pop(token, None)
        if leg is None:
            return None
        # The page is served on whichever origin the browser reached the API through, which in
        # an e2e run isn't always APP_URL's (the production screens run on another port). Only
        # the callback's path and query go back, so the browser returns to the origin it left,
        # where its state and challenge cookies are.
        parts = urlsplit(leg.callback_url)
        callback = parts.path + (f"?{parts.query}" if parts.query else "")
        joiner = "&" if parts.query else "?"
        if email is None:
            return callback + joiner + urlencode({"error": "access_denied"})
        email = normalize_email(email)
        account = self.accounts.get(email)
        if account is None:
            account = _Account(
                id=str(uuid.uuid4()),
                email=email,
                name=name.strip() or email.split("@")[0],
                password=None,
                verified=True,
            )
            self.accounts[email] = account
        account.verified = True
        leg.account_id = account.id
        verifier = secrets.token_urlsafe(32)
        self.verifiers[verifier] = leg
        return callback + joiner + urlencode({"neon_auth_session_verifier": verifier})

    async def google_finish(self, verifier: str, challenge: str) -> NewSession:
        leg = self.verifiers.pop(verifier, None)
        if leg is None or leg.account_id is None:
            raise GoogleFailed()
        if not hmac.compare_digest(leg.challenge, challenge):
            raise GoogleFailed()
        account = self._account_by_id(leg.account_id)
        if account is None:
            raise GoogleFailed()
        return self._open(account)

    async def drop_unproven_password(self, auth_id: str, keep: str, name: str) -> bool:
        account = self._account_by_id(auth_id.removeprefix(STAND_IN_PREFIX))
        if account is None or account.password is None:
            return False
        account.password = None
        account.name = name
        for t, s in list(self.sessions.items()):
            if s.account_id == account.id and t != keep:
                del self.sessions[t]
        return True

    async def rename(self, token: str, name: str) -> None:
        found = self.sessions.get(token)
        account = self._account_by_id(found.account_id) if found else None
        if account is None:
            raise Unavailable("update-user needs a live session")
        account.name = name

    async def delete_user(self, token: str | None, auth_id: str) -> bool:
        account = self._account_by_id(auth_id.removeprefix(STAND_IN_PREFIX))
        if account is None:
            return True
        del self.accounts[account.email]
        for t, s in list(self.sessions.items()):
            if s.account_id == account.id:
                del self.sessions[t]
        return True


def app_origin() -> str:
    parts = urlsplit(get_settings().app_url)
    return f"{parts.scheme}://{parts.netloc}"


_override: Identity | None = None
_neon: Neon | None = None
_stand_in: StandIn | None = None


def get_identity() -> Identity:
    """The stand-in while `AUTH_STAND_IN=true`, otherwise Neon. The stand-in lives as long as
    the process, so its accounts survive between requests."""
    global _neon, _stand_in
    if _override is not None:
        return _override
    settings = get_settings()
    if settings.auth_stand_in:
        if _stand_in is None:
            _stand_in = StandIn()
        return _stand_in
    base, origin = settings.neon_auth_url.rstrip("/"), app_origin()
    if _neon is None or _neon.base_url != base or _neon.origin != origin:
        _neon = Neon(base, origin)
    return _neon


def stand_in() -> StandIn | None:
    """The stand-in, when it's the provider."""
    provider = get_identity()
    return provider if isinstance(provider, StandIn) else None


def use_identity(provider: Identity | None) -> None:
    """Use this provider whatever the settings say (tests); None goes back to the settings'
    choice, with a fresh stand-in."""
    global _override, _stand_in
    _override = provider
    _stand_in = None
