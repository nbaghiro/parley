"""Gmail: the recruiter's own mailbox, for sending approved email (plan sections 8 and 9).

Connecting is Google's OAuth consent screen, a grant of its own, separate from signing in. The
scopes are `gmail.send` and `gmail.readonly` (reading replies arrives in M5); the read scope is
restricted, so until Google verifies the app it works for up to 100 named test users.

- `authorize_url(state, login_hint)`: the consent screen, asking for offline access so Google
  returns a refresh token. `prompt=consent` makes it return one on every connect, not only the
  first.
- `exchange(code, hint=)`: the code from the callback for a refresh token, the scopes granted
  and the mailbox's address (`users/me/profile`).
- `send(refresh_token, raw, thread_id=)`: an RFC 2822 message through `users/me/messages/send`,
  in the given Gmail thread for a follow-up. Access tokens are fetched from the refresh token
  and kept in memory until shortly before they expire.
- `revoke(refresh_token)`: best effort, when the recruiter disconnects.

Errors raise `GmailError`. `auth` marks a grant Google no longer honours (revoked, expired,
missing a scope): the connection is marked failed and the recruiter is asked to reconnect.
`transient` marks a failure worth retrying: the request provably never reached Gmail's send
endpoint (the connection couldn't be opened, the token endpoint failed) or Gmail said to slow
down. `limit` says which kind of slow down: "rate" (a 429, or a 403 whose reason is
`userRateLimitExceeded` and the like) or "daily" (`dailyLimitExceeded`, a quota). Gmail sends
some of these as 403 `PERMISSION_DENIED`, so `_classify` reads `error.errors[].reason` before the
status; only a 403 with a permission reason (or none) is an `auth` failure.

`unconfirmed` marks a send whose request may have reached Gmail with no answer
Parley can trust (a read or write timeout, a connection dropped mid-answer, a 5xx, an answer it
can't read): Gmail may have taken it, so it's never retried. The send job fails it for the
recruiter to check their Sent folder, the same as a send that stopped mid-way.

The grant is stored sealed (`app.crypto.seal(..., purpose="oauth")`) as JSON
`{"refresh_token", "scopes"}`; `secret_for` and `refresh_token_of` write and read it.

`gmail_client()` returns the Google adapter, the in-process fake when `FAKE_PROVIDERS=true`
(`app.providers.fake_outreach.FakeGmail`), or None when `GOOGLE_CLIENT_ID` and
`GOOGLE_CLIENT_SECRET` aren't set.
"""

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from app import crypto
from app.settings import get_settings

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES: tuple[str, ...] = (SEND_SCOPE, READ_SCOPE)
REQUESTED = ("openid", "email", *SCOPES)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT = 30.0
# Refetch an access token this long before Google says it expires.
EXPIRY_MARGIN = 120.0
# Failures that mean the send request never got a connection, so Gmail can't have seen it.
# Anything else once the request was on its way may have reached Gmail.
NEVER_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
)


@dataclass(frozen=True)
class Grant:
    refresh_token: str
    scopes: tuple[str, ...]
    email: str

    @property
    def complete(self) -> bool:
        """Both scopes were granted (Google's screen lets the recruiter untick one)."""
        return all(s in self.scopes for s in SCOPES)


@dataclass(frozen=True)
class Sent:
    id: str
    thread_id: str


class GmailError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        auth: bool = False,
        transient: bool = False,
        unconfirmed: bool = False,
        limit: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.auth = auth
        self.transient = transient or limit is not None
        self.unconfirmed = unconfirmed
        # "daily" or "rate" when Gmail refused because of a sending quota or rate limit.
        self.limit = limit


class Gmail(Protocol):
    def authorize_url(self, state: str, login_hint: str) -> str: ...

    async def exchange(self, code: str, *, hint: str) -> Grant: ...

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent: ...

    async def revoke(self, refresh_token: str) -> None: ...


def redirect_uri() -> str:
    """Where Google sends the browser back to: the web app, which posts the code and state to
    the API with the recruiter's bearer token (`app.routes.connections`). It has to be
    registered, exactly, as an authorised redirect URI on the OAuth client."""
    return f"{get_settings().app_url.rstrip('/')}/connect/gmail"


def secret_for(grant: Grant) -> bytes:
    payload = {"refresh_token": grant.refresh_token, "scopes": list(grant.scopes)}
    return crypto.seal(json.dumps(payload), purpose="oauth")


def refresh_token_of(secret: bytes) -> str:
    """The refresh token from a stored grant. Raises `crypto.Unsealable`."""
    raw = crypto.unseal(secret, purpose="oauth")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    token = data.get("refresh_token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise crypto.Unsealable
    return token


# Google's `error.errors[].reason` values that mean "too much, wait", not "not allowed". Gmail
# answers some of them with a 403 and `status: PERMISSION_DENIED`, so the status alone can't
# tell a quota from a lost permission.
DAILY_REASONS = frozenset({"dailyLimitExceeded", "quotaExceeded", "limitExceeded"})
RATE_REASONS = frozenset(
    {"rateLimitExceeded", "userRateLimitExceeded", "concurrentLimitExceeded", "RATE_LIMIT_EXCEEDED"}
)
# Reasons that really are a missing or withdrawn permission. A 403 with no reason at all is
# read the same way.
AUTH_REASONS = frozenset(
    {
        "insufficientPermissions",
        "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
        "authError",
        "forbidden",
        "accessNotConfigured",
    }
)


def _reasons(error: dict[str, Any]) -> set[str]:
    """The `reason` of each entry in `errors` (Gmail's v1 shape) and `details` (the newer
    google.rpc shape)."""
    found: set[str] = set()
    for key in ("errors", "details"):
        items = error.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("reason"), str):
                found.add(item["reason"])
    return found


def _limit(reasons: set[str], message: str) -> str | None:
    """ "daily", "rate" or None: whether this refusal is a sending quota or rate limit."""
    if reasons & DAILY_REASONS:
        return "daily"
    if reasons & RATE_REASONS:
        return "rate"
    lowered = message.lower()
    if "daily limit" in lowered or "quota" in lowered:
        return "daily"
    if "rate limit" in lowered or "ratelimit" in lowered:
        return "rate"
    return None


def _classify(resp: httpx.Response) -> GmailError:
    try:
        body: Any = resp.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    status = resp.status_code
    code = error if isinstance(error, str) else ""
    reasons: set[str] = set()
    message = ""
    if isinstance(error, dict):
        code = str(error.get("status") or error.get("message") or "")
        reasons = _reasons(error)
        message = str(error.get("message") or "")
    if code == "invalid_grant" or status == 401:
        return GmailError(
            "Google no longer accepts Parley's access to this Gmail", status=status, auth=True
        )
    limit = _limit(reasons, message)
    if limit == "daily":
        return GmailError(
            "Gmail's daily sending limit for this account is reached", status=status, limit=limit
        )
    if limit == "rate" or status == 429:
        return GmailError("Gmail asked Parley to slow down", status=status, limit="rate")
    if status >= 500:
        return GmailError(f"Gmail answered {status}", status=status, transient=True)
    if status == 403 and (not reasons or reasons & AUTH_REASONS):
        return GmailError(
            "Google refused the request: Parley is missing a Gmail permission",
            status=status,
            auth=True,
        )
    return GmailError(f"Gmail refused the message ({status} {code})".strip(), status=status)


class GoogleGmail:
    # Access tokens by a hash of the refresh token, shared across instances in one process.
    _access: dict[str, tuple[str, float]] = {}  # noqa: RUF012

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._id = client_id
        self._secret = client_secret

    def authorize_url(self, state: str, login_hint: str) -> str:
        params = {
            "client_id": self._id,
            "redirect_uri": redirect_uri(),
            "response_type": "code",
            "scope": " ".join(REQUESTED),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "login_hint": login_hint,
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    async def _token(self, data: dict[str, str]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.post(
                    TOKEN_URL,
                    data={**data, "client_id": self._id, "client_secret": self._secret},
                )
        except httpx.HTTPError as e:
            raise GmailError(
                f"Google couldn't be reached ({type(e).__name__})", transient=True
            ) from e
        if resp.status_code >= 400:
            raise _classify(resp)
        body = resp.json()
        if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
            raise GmailError("Google sent a token answer Parley can't read")
        return body

    async def exchange(self, code: str, *, hint: str) -> Grant:
        body = await self._token(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()}
        )
        refresh = body.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise GmailError("Google didn't return a refresh token")
        scopes = tuple(str(body.get("scope", "")).split())
        access = str(body["access_token"])
        self._remember(refresh, access, body.get("expires_in"))
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.get(
                    f"{API}/profile", headers={"Authorization": f"Bearer {access}"}
                )
        except httpx.HTTPError as e:
            raise GmailError(
                f"Gmail couldn't be reached ({type(e).__name__})", transient=True
            ) from e
        if resp.status_code >= 400:
            raise _classify(resp)
        email = resp.json().get("emailAddress")
        if not isinstance(email, str) or "@" not in email:
            raise GmailError("Gmail didn't say which address this is")
        return Grant(refresh_token=refresh, scopes=scopes, email=email.lower())

    @staticmethod
    def _key(refresh_token: str) -> str:
        return hashlib.sha256(refresh_token.encode()).hexdigest()

    def _remember(self, refresh_token: str, access: str, expires_in: Any) -> None:
        seconds = float(expires_in) if isinstance(expires_in, int | float) else 3600.0
        self._access[self._key(refresh_token)] = (access, time.monotonic() + seconds)

    async def _access_token(self, refresh_token: str) -> str:
        cached = self._access.get(self._key(refresh_token))
        if cached and cached[1] - EXPIRY_MARGIN > time.monotonic():
            return cached[0]
        body = await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})
        access = str(body["access_token"])
        self._remember(refresh_token, access, body.get("expires_in"))
        return access

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent:
        # A failure fetching the access token happens before the send request, so it's safe to
        # retry (`_token` marks it transient).
        access = await self._access_token(refresh_token)
        payload: dict[str, str] = {"raw": base64.urlsafe_b64encode(raw).decode()}
        if thread_id:
            payload["threadId"] = thread_id
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.post(
                    f"{API}/messages/send",
                    json=payload,
                    headers={"Authorization": f"Bearer {access}"},
                )
        except NEVER_SENT as e:
            raise GmailError(
                f"Gmail couldn't be reached ({type(e).__name__})", transient=True
            ) from e
        except httpx.HTTPError as e:
            # A timeout or a dropped connection says nothing about whether Gmail took it.
            raise GmailError(f"Gmail didn't answer ({type(e).__name__})", unconfirmed=True) from e
        status = resp.status_code
        if status >= 500:
            raise GmailError(f"Gmail answered {status}", status=status, unconfirmed=True)
        if status >= 400:
            if status == 401:
                self._access.pop(self._key(refresh_token), None)
            raise _classify(resp)
        try:
            body: Any = resp.json()
        except ValueError:
            body = None
        message_id = body.get("id") if isinstance(body, dict) else None
        thread = body.get("threadId") if isinstance(body, dict) else None
        if not isinstance(message_id, str) or not isinstance(thread, str):
            raise GmailError("Gmail sent an answer Parley can't read", unconfirmed=True)
        return Sent(id=message_id, thread_id=thread)

    async def revoke(self, refresh_token: str) -> None:
        self._access.pop(self._key(refresh_token), None)
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(REVOKE_URL, data={"token": refresh_token})
        except httpx.HTTPError:
            return


def gmail_client() -> Gmail | None:
    settings = get_settings()
    if settings.fake_providers:
        from app.providers.fake_outreach import FakeGmail

        return FakeGmail()
    if settings.google_client_id and settings.google_client_secret:
        return GoogleGmail(settings.google_client_id, settings.google_client_secret)
    return None
