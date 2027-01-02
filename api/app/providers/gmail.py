"""Gmail: the recruiter's own mailbox, for sending approved email (`.docs/integrations.md` section
4).

Connecting is Google's OAuth consent screen, a grant of its own, separate from signing in. The
scopes are `gmail.send` and `gmail.readonly` (the mailbox workflow reads replies and bounces
with it); the read scope is restricted, so until Google verifies the app it works for up to 100
named test users.

- `authorize_url(state, login_hint, redirect)`: the consent screen, asking for offline access so
  Google returns a refresh token. `prompt=consent` makes it return one on every connect, not
  only the first.
- `exchange(code, hint=, redirect=)`: the code from the callback for a refresh token, the scopes
  granted and the mailbox's address (`users/me/profile`). `redirect` is the one the consent
  screen was sent with; both default to APP_URL's (`redirect_uri`).
- `send(refresh_token, raw, thread_id=)`: an RFC 2822 message through `users/me/messages/send`,
  in the given Gmail thread for a follow-up. Access tokens are fetched from the refresh token
  and kept in memory until shortly before they expire.
- `revoke(refresh_token)`: best effort, when the recruiter disconnects.

Reading, for the mailbox sync (`app.mail`). Each takes the mailbox's address as well, which the
Google adapter only uses in error messages and the fake uses to find its mailbox:

- `history_id(refresh_token, mailbox=)`: where the mailbox's history stands now
  (`users/me/profile`), the starting point of the first sync.
- `changes(refresh_token, mailbox=, since=)`: the messages added since that history id (id,
  thread id and labels; `users/me/history`, `historyTypes=messageAdded`), and the history id to
  start from next time. Gmail keeps about a week of history; an older start raises
  `HistoryGone`.
- `thread(refresh_token, mailbox=, thread_id=)`: the messages on one Gmail thread (id, thread
  id and labels; `users/me/threads/{id}?format=minimal`), oldest first, or none when the
  mailbox has no such thread. A thread id is stable within its mailbox and means nothing in
  another. The first sync and a catch-up after `HistoryGone` read the threads Parley wrote on.
- `recent(refresh_token, mailbox=, days=)`, on the Google adapter only: the messages from the
  last few days (`users/me/messages?q=newer_than:Nd`), oldest first, for the live suite's
  Gmail step (`app.live_gmail`).
- `fetch(refresh_token, mailbox=, message_id=)`: one message as raw RFC 2822 bytes with its thread
  id and labels (`format=raw`), or None when it has been deleted since.

Errors raise `GmailError`. `auth` marks a grant Google no longer honours (revoked, expired,
missing a scope): the connection is marked failed and the recruiter is asked to reconnect.
`transient` marks a failure worth retrying: the request provably never reached Gmail's send
endpoint (the connection couldn't be opened, the token endpoint failed) or Gmail said to slow
down. `limit` says which kind of slow down: "mailbox" (the 429 "User-rate limit exceeded (Mail
sending)" Gmail gives once a mailbox reaches its sending limit, with the time to retry after in
`retry_at`), "rate" (any other 429, or a 403 whose reason is `userRateLimitExceeded` and the
like) or "daily" (`dailyLimitExceeded`, Parley's project quota). Gmail sends some of these as
403 `PERMISSION_DENIED`, so `classify` reads `error.errors[].reason` before the status; only a
403 with a permission reason (or none) is an `auth` failure. `operator` marks Google refusing
Parley's own OAuth client (`invalid_client`): it's logged as an error and retried, and no
recruiter is asked to reconnect.

`unconfirmed` marks a send whose request may have reached Gmail with no answer
Parley can trust (a read or write timeout, a connection dropped mid-answer, a 5xx, an answer it
can't read): Gmail may have taken it, so it's never sent again. The retry looks for it with
`find_sent`, twice a few minutes apart since Gmail's search can lag, and when both miss the
message fails for the recruiter to check their Sent folder (`app.sending`), the same as a send
that stopped mid-way.

The grant is stored sealed (`app.crypto.seal(..., purpose="oauth")`) as JSON
`{"refresh_token", "scopes"}`, plus `refresh_expires_at` when Google said the refresh token is
time-limited; `secret_for` and `refresh_token_of` write and read it.

`gmail_client()` returns the Google adapter, the in-process fake when `FAKE_PROVIDERS=true`
(`app.providers.fake_outreach.FakeGmail`), or None when `GOOGLE_CLIENT_ID` and
`GOOGLE_CLIENT_SECRET` aren't set.
"""

import base64
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import ClassVar, Literal, Protocol
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, Field, ValidationError

from app import crypto
from app.settings import get_settings

log = logging.getLogger("parley.gmail")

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
# The most pages one read of the history or the message list follows.
MAX_PAGES = 10
# Failures that mean the send request never got a connection, so Gmail can't have seen it.
# Anything else once the request was on its way may have reached Gmail.
NEVER_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
)


# Gmail refused because the mailbox reached its sending limit ("mailbox": a 429 "User-rate
# limit exceeded (Mail sending)", which can hold for hours), Parley's project used its daily API
# quota ("daily": a 403 `dailyLimitExceeded`), or a short rate limit ("rate").
Limit = Literal["mailbox", "daily", "rate"]


@dataclass(frozen=True)
class Grant:
    refresh_token: str
    scopes: tuple[str, ...]
    email: str
    # When Google stops honouring the refresh token, for a time-limited grant: Google sends
    # `refresh_token_expires_in` for those (an app in Testing gets 7 days). None when it didn't.
    refresh_expires_at: datetime | None = None

    @property
    def complete(self) -> bool:
        """Both scopes were granted (Google's screen lets the recruiter untick one)."""
        return all(s in self.scopes for s in SCOPES)


@dataclass(frozen=True)
class Sent:
    id: str
    thread_id: str


@dataclass(frozen=True)
class Listed:
    """A message as a listing names it, before it's fetched."""

    id: str
    thread_id: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class Changes:
    """Messages added to the mailbox since a history id, and the history id to read from next."""

    messages: tuple[Listed, ...]
    history_id: str


@dataclass(frozen=True)
class Fetched:
    id: str
    thread_id: str
    labels: tuple[str, ...]
    raw: bytes
    # When Gmail received it, in milliseconds since the epoch (`internalDate`), if it said.
    internal_date: int | None = None


class GmailError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        auth: bool = False,
        transient: bool = False,
        unconfirmed: bool = False,
        limit: Limit | None = None,
        retry_at: datetime | None = None,
        operator: bool = False,
        code: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.auth = auth
        self.transient = transient or limit is not None or operator
        self.unconfirmed = unconfirmed
        self.limit = limit
        # When Gmail says to try again, if it did (a sending limit's "Retry after <time>").
        self.retry_at = retry_at
        # Google refused Parley's own OAuth client (its id or secret), not the recruiter's
        # grant: reconnecting can't fix it, so it's retried and logged for the operator.
        self.operator = operator
        # The OAuth error code, when the token endpoint gave one (`invalid_grant`).
        self.code = code


class HistoryGone(GmailError):
    """The history id is older than the history Gmail keeps, so the changes since it are lost."""


class Gmail(Protocol):
    def authorize_url(self, state: str, login_hint: str, redirect: str | None = None) -> str: ...

    async def exchange(self, code: str, *, hint: str, redirect: str | None = None) -> Grant: ...

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent: ...

    async def revoke(self, refresh_token: str) -> None: ...

    async def history_id(self, refresh_token: str, *, mailbox: str) -> str: ...

    async def changes(self, refresh_token: str, *, mailbox: str, since: str) -> Changes: ...

    async def thread(self, refresh_token: str, *, mailbox: str, thread_id: str) -> list[Listed]: ...

    async def fetch(
        self, refresh_token: str, *, mailbox: str, message_id: str
    ) -> Fetched | None: ...

    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None:
        """The sent message carrying this Message-ID header, if Gmail has one: how a send that
        stopped half way finds out whether it went. Gmail's search can lag behind a send, so
        None isn't proof it didn't."""
        ...


def redirect_uri(origin: str | None = None) -> str:
    """Where Google sends the browser back to: the web app on `origin` (the one the recruiter
    started on, from the allowed origins) or APP_URL, which posts the code and state to the API
    with the recruiter's bearer token (`app.routes.connections`). Each has to be registered,
    exactly, as an authorised redirect URI on the OAuth client."""
    return f"{(origin or get_settings().app_url).rstrip('/')}/connect/gmail"


def secret_for(grant: Grant) -> bytes:
    payload: dict[str, object] = {
        "refresh_token": grant.refresh_token,
        "scopes": list(grant.scopes),
    }
    if grant.refresh_expires_at is not None:
        payload["refresh_expires_at"] = grant.refresh_expires_at.isoformat()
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


class _Reason(BaseModel):
    reason: str | None = None


class _Error(BaseModel):
    status: str | None = None
    message: str | None = None
    # `errors` is Gmail's v1 shape, `details` the newer google.rpc one.
    errors: list[_Reason] = Field(default_factory=list)
    details: list[_Reason] = Field(default_factory=list)

    @property
    def reasons(self) -> set[str]:
        return {r.reason for r in [*self.errors, *self.details] if r.reason}


class _ErrorBody(BaseModel):
    error: _Error | str | None = None
    # The OAuth token endpoint's shape: `{"error": "invalid_grant", "error_description": ...}`.
    error_description: str | None = None


# OAuth errors that are about Parley's client (its id or secret), not the recruiter's grant.
CLIENT_ERRORS = frozenset({"invalid_client", "unauthorized_client"})
# Gmail's words for a mailbox's sending limit: "User-rate limit exceeded.  Retry after
# 2027-01-02T18:00:00.000Z (Mail sending)"
# (https://developers.google.com/workspace/gmail/api/guides/handle-errors).
_RETRY_AT = re.compile(r"retry after (\S+)", re.IGNORECASE)


def _limit(reasons: set[str], message: str) -> Limit | None:
    lowered = message.lower()
    # Checked first: Gmail gives this one the reason `rateLimitExceeded`.
    if "mail sending" in lowered:
        return "mailbox"
    if reasons & DAILY_REASONS:
        return "daily"
    if reasons & RATE_REASONS:
        return "rate"
    if "daily limit" in lowered or "quota" in lowered:
        return "daily"
    if "rate limit" in lowered or "ratelimit" in lowered:
        return "rate"
    return None


def _retry_at(resp: httpx.Response, message: str) -> datetime | None:
    """When Gmail says to try again: the time in the message, else a `Retry-After` header."""
    found = _RETRY_AT.search(message)
    if found:
        try:
            at = datetime.fromisoformat(found.group(1).rstrip(".").replace("Z", "+00:00"))
            return at if at.tzinfo else at.replace(tzinfo=UTC)
        except ValueError:
            pass
    header = resp.headers.get("retry-after", "").strip()
    if header.isdigit():
        return datetime.now(UTC) + timedelta(seconds=int(header))
    if header:
        try:
            return parsedate_to_datetime(header)
        except (TypeError, ValueError):
            return None
    return None


def classify(resp: httpx.Response) -> GmailError:
    """The error a Google answer at 400 or above raises. The fake Gmail builds its refusals
    from Google's documented bodies with it, so both read them the same way."""
    try:
        error = _ErrorBody.model_validate_json(resp.content).error
    except ValidationError:
        error = None
    status = resp.status_code
    code = error if isinstance(error, str) else ""
    reasons: set[str] = set()
    message = ""
    if isinstance(error, _Error):
        code = error.status or error.message or ""
        reasons = error.reasons
        message = error.message or ""
    if code in CLIENT_ERRORS:
        # Parley's OAuth client id or secret is wrong (a secret rotated in one place and not
        # the other): the operator's to fix, and every recruiter's grant is still good.
        log.error(
            "Google refused Parley's OAuth client (%s): check GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET",
            code,
            extra={"status": status},
        )
        return GmailError(
            f"Google refused Parley's OAuth client ({code})",
            status=status,
            operator=True,
            code=code,
        )
    if code == "invalid_grant" or status == 401:
        return GmailError(
            "Google no longer accepts Parley's access to this Gmail",
            status=status,
            auth=True,
            code=code if code == "invalid_grant" else "",
        )
    limit = _limit(reasons, message)
    if limit == "mailbox":
        return GmailError(
            "Gmail's sending limit for this mailbox is reached",
            status=status,
            limit=limit,
            retry_at=_retry_at(resp, message),
        )
    if limit == "daily":
        return GmailError("Parley's daily Gmail API quota is used up", status=status, limit=limit)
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
    detail = f"{status} {code}".strip()
    return GmailError(f"Gmail refused the message ({detail})", status=status)


class _Token(BaseModel):
    access_token: str
    refresh_token: str | None = None
    scope: str = ""
    expires_in: float = 3600.0
    # Sent for a time-limited refresh token (an app in Testing gets 7 days).
    refresh_token_expires_in: float | None = None


class _Profile(BaseModel):
    email: str | None = Field(default=None, alias="emailAddress")
    history_id: str | int | None = Field(default=None, alias="historyId")


class _Message(BaseModel):
    id: str | None = None
    thread_id: str | None = Field(default=None, alias="threadId")
    labels: tuple[str, ...] = Field(default=(), alias="labelIds")

    @property
    def listed(self) -> Listed | None:
        """`None` for an entry without both ids, which is skipped rather than failing the page."""
        if self.id is None or self.thread_id is None:
            return None
        return Listed(self.id, self.thread_id, self.labels)


class _Added(BaseModel):
    message: _Message


class _HistoryEntry(BaseModel):
    id: str | None = None
    added: list[_Added] = Field(default_factory=list, alias="messagesAdded")


class _History(BaseModel):
    history: list[_HistoryEntry] = Field(default_factory=list)
    history_id: str | int | None = Field(default=None, alias="historyId")
    next_page: str | None = Field(default=None, alias="nextPageToken")


class _Messages(BaseModel):
    messages: list[_Message] = Field(default_factory=list)
    next_page: str | None = Field(default=None, alias="nextPageToken")


class _Thread(BaseModel):
    messages: list[_Message] = Field(default_factory=list)


class _Raw(BaseModel):
    id: str | None = None
    thread_id: str = Field(alias="threadId")
    raw: str
    labels: tuple[str, ...] = Field(default=(), alias="labelIds")
    internal_date: str | int | None = Field(default=None, alias="internalDate")


class _SentAnswer(BaseModel):
    id: str
    thread_id: str = Field(alias="threadId")


def _parsed[M: BaseModel](shape: type[M], resp: httpx.Response, error: GmailError) -> M:
    """The answer read as `shape`, or `error` when it isn't one."""
    try:
        return shape.model_validate_json(resp.content)
    except ValidationError as e:
        raise error from e


def _unreadable() -> GmailError:
    return GmailError("Gmail sent an answer Parley can't read", transient=True)


class GoogleGmail:
    # Access tokens by a hash of the refresh token, shared across instances in one process.
    _access: ClassVar[dict[str, tuple[str, float]]] = {}

    @classmethod
    def forget_tokens(cls) -> None:
        cls._access.clear()

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._id = client_id
        self._secret = client_secret

    def authorize_url(self, state: str, login_hint: str, redirect: str | None = None) -> str:
        params = {
            "client_id": self._id,
            "redirect_uri": redirect or redirect_uri(),
            "response_type": "code",
            "scope": " ".join(REQUESTED),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "login_hint": login_hint,
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    async def _token(self, data: dict[str, str]) -> _Token:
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
            raise classify(resp)
        return _parsed(_Token, resp, GmailError("Google sent a token answer Parley can't read"))

    async def exchange(self, code: str, *, hint: str, redirect: str | None = None) -> Grant:
        body = await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect or redirect_uri(),
            }
        )
        refresh = body.refresh_token
        if not refresh:
            raise GmailError("Google didn't return a refresh token")
        access = body.access_token
        self._remember(refresh, access, body.expires_in)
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
            raise classify(resp)
        email = _parsed(_Profile, resp, GmailError("Gmail didn't say which address this is")).email
        if not email or "@" not in email:
            raise GmailError("Gmail didn't say which address this is")
        lasts = body.refresh_token_expires_in
        return Grant(
            refresh_token=refresh,
            scopes=tuple(body.scope.split()),
            email=email.lower(),
            refresh_expires_at=datetime.now(UTC) + timedelta(seconds=lasts) if lasts else None,
        )

    @staticmethod
    def _key(refresh_token: str) -> str:
        return hashlib.sha256(refresh_token.encode()).hexdigest()

    def _remember(self, refresh_token: str, access: str, expires_in: float) -> None:
        self._access[self._key(refresh_token)] = (access, time.monotonic() + expires_in)

    async def _access_token(self, refresh_token: str) -> str:
        cached = self._access.get(self._key(refresh_token))
        if cached and cached[1] - EXPIRY_MARGIN > time.monotonic():
            return cached[0]
        body = await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})
        self._remember(refresh_token, body.access_token, body.expires_in)
        return body.access_token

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
            raise classify(resp)
        answer = _parsed(
            _SentAnswer,
            resp,
            GmailError("Gmail sent an answer Parley can't read", unconfirmed=True),
        )
        return Sent(id=answer.id, thread_id=answer.thread_id)

    async def revoke(self, refresh_token: str) -> None:
        self._access.pop(self._key(refresh_token), None)
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(REVOKE_URL, data={"token": refresh_token})
        except httpx.HTTPError:
            return

    async def _read(
        self, refresh_token: str, path: str, params: dict[str, str] | None = None
    ) -> httpx.Response:
        """A GET on the mailbox. Reading changes nothing, so every failure to get an answer is
        worth trying again on the next poll (`transient`)."""
        access = await self._access_token(refresh_token)
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.get(
                    f"{API}{path}", params=params, headers={"Authorization": f"Bearer {access}"}
                )
        except httpx.HTTPError as e:
            raise GmailError(
                f"Gmail couldn't be reached ({type(e).__name__})", transient=True
            ) from e
        if resp.status_code == 401:
            self._access.pop(self._key(refresh_token), None)
        return resp

    async def address(self, refresh_token: str) -> str:
        """The mailbox's own address (`users/me/profile`), for a grant held outside a
        connection row (the live suite's Gmail step, `app.live_gmail`)."""
        resp = await self._read(refresh_token, "/profile")
        if resp.status_code >= 400:
            raise classify(resp)
        email = _parsed(_Profile, resp, _unreadable()).email
        if not email or "@" not in email:
            raise GmailError("Gmail didn't say which address this is")
        return email.lower()

    async def history_id(self, refresh_token: str, *, mailbox: str) -> str:
        resp = await self._read(refresh_token, "/profile")
        if resp.status_code >= 400:
            raise classify(resp)
        found = _parsed(_Profile, resp, _unreadable()).history_id
        if found is None or not str(found):
            raise GmailError(f"Gmail didn't say where {mailbox}'s history stands", transient=True)
        return str(found)

    async def changes(self, refresh_token: str, *, mailbox: str, since: str) -> Changes:
        """Each page's `historyId` is where the whole mailbox stands now, so when the pages run
        out before the history does, the next read starts after the last entry read instead."""
        found: dict[str, Listed] = {}
        latest = since
        token: str | None = None
        for _ in range(MAX_PAGES):
            params = {
                "startHistoryId": since,
                "historyTypes": "messageAdded",
                "maxResults": "500",
            }
            if token:
                params["pageToken"] = token
            resp = await self._read(refresh_token, "/history", params)
            if resp.status_code == 404:
                raise HistoryGone(
                    f"Gmail no longer has {mailbox}'s history from {since}", status=404
                )
            if resp.status_code >= 400:
                raise classify(resp)
            page = _parsed(_History, resp, _unreadable())
            for entry in page.history:
                for added in entry.added:
                    listed = added.message.listed
                    if listed is not None:
                        found.setdefault(listed.id, listed)
                if entry.id is not None:
                    latest = entry.id
            token = page.next_page
            if not token:
                if page.history_id is not None:
                    latest = str(page.history_id)
                break
        return Changes(messages=tuple(found.values()), history_id=latest)

    async def recent(self, refresh_token: str, *, mailbox: str, days: int) -> list[Listed]:
        ids: list[Listed] = []
        token: str | None = None
        for _ in range(MAX_PAGES):
            params = {"q": f"newer_than:{days}d", "maxResults": "100"}
            if token:
                params["pageToken"] = token
            resp = await self._read(refresh_token, "/messages", params)
            if resp.status_code >= 400:
                raise classify(resp)
            page = _parsed(_Messages, resp, _unreadable())
            for message in page.messages:
                listed = message.listed
                if listed is not None and all(x.id != listed.id for x in ids):
                    ids.append(listed)
            token = page.next_page
            if not token:
                break
        # Oldest first, so replies are recorded in the order they arrived.
        ids.reverse()
        return ids

    async def thread(self, refresh_token: str, *, mailbox: str, thread_id: str) -> list[Listed]:
        resp = await self._read(refresh_token, f"/threads/{thread_id}", {"format": "minimal"})
        if resp.status_code == 404:
            return []
        if resp.status_code >= 400:
            raise classify(resp)
        page = _parsed(_Thread, resp, _unreadable())
        return [m.listed for m in page.messages if m.listed is not None]

    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None:
        query = f"in:sent rfc822msgid:{rfc_id.strip('<>')}"
        resp = await self._read(refresh_token, "/messages", {"q": query, "maxResults": "1"})
        if resp.status_code >= 400:
            raise classify(resp)
        page = _parsed(_Messages, resp, _unreadable())
        for message in page.messages:
            listed = message.listed
            if listed is not None:
                return Sent(id=listed.id, thread_id=listed.thread_id)
        return None

    async def fetch(self, refresh_token: str, *, mailbox: str, message_id: str) -> Fetched | None:
        resp = await self._read(refresh_token, f"/messages/{message_id}", {"format": "raw"})
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise classify(resp)
        unreadable = GmailError("Gmail sent a message Parley can't read", transient=True)
        body = _parsed(_Raw, resp, unreadable)
        try:
            data = base64.urlsafe_b64decode(body.raw + "=" * (-len(body.raw) % 4))
        except ValueError as e:
            raise unreadable from e
        internal = str(body.internal_date) if body.internal_date is not None else ""
        return Fetched(
            id=body.id or message_id,
            thread_id=body.thread_id,
            labels=body.labels,
            raw=data,
            internal_date=int(internal) if internal.isdigit() else None,
        )


def gmail_client() -> Gmail | None:
    settings = get_settings()
    if settings.fakes("gmail"):
        from app.providers.fake_outreach import FakeGmail

        return FakeGmail()
    if settings.google_client_id and settings.google_client_secret:
        return GoogleGmail(settings.google_client_id, settings.google_client_secret)
    return None
