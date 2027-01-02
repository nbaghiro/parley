"""In-process stand-ins for Gmail, Findymail and MillionVerifier (`FAKE_PROVIDERS=true`).

Tests and `make e2e` use them in place of the real adapters; none touches the network.

**Gmail.** The consent screen is skipped: `authorize_url` points straight at Parley's own
callback with the code `fake-gmail-ok`, and the mailbox connected is the recruiter's own address.
A browser test can change the code in that URL to reach other states:

- a code containing `bad` is refused when it's exchanged (the callback answers `gmail=failed`);
- a code containing `noscope` grants only the read scope (`gmail=denied`);
- a code containing `revoked` connects, then every send is refused as a revoked grant would be,
  so the connection is marked failed and shows in Needs you (reading the
  mailbox fails the same way, unless the code also contains `on-send`: then only the send is
  refused, so a test can approve a draft before the grant goes bad);
- a code containing `unreachable` connects, then every send fails as if Gmail couldn't be
  reached (a failure that's retried, since Gmail never saw the request);
- a code containing `dailylimit` connects, then every send is refused as Gmail refuses a mailbox
  over its sending limit: 429 "User-rate limit exceeded.  Retry after <time> (Mail sending)",
  with the time `MAIL_LIMIT_FOR` ahead (`limit="mailbox"`). One containing `projectquota` is
  refused as when Parley's project used its daily API quota (403 `dailyLimitExceeded`,
  `limit="daily"`), one containing `ratelimit` as sending too fast (403, `limit="rate"`), and one
  containing `badclient` as when Google refuses Parley's own OAuth client (401
  `invalid_client`); the API tests use them to check how a send waits;
- a code containing `timeout` connects, then every send times out waiting for Gmail's answer
  and nothing lands in Sent (Gmail may have taken it, so it's never sent again: the retries
  look in Sent twice, miss, and fail it for the recruiter to check);
- a code containing `lost-answer` connects, then every send reaches Gmail but its answer is
  lost: the message lands in Sent and the send fails as unconfirmed, as when the connection
  drops after Gmail took it, and the retry finds it in Sent and records it;
- a code containing `sent-lags` makes the look in Sent miss each message the first time, as
  when Gmail's search hasn't caught up yet; `lookup-fails` makes every look in Sent fail as if
  Gmail couldn't be reached, and `lookup-fails-once` only the first look for each message.
  Combined with `lost-answer` or `timeout` they reach the retry's harder cases.

The demo seed's Gmail connections hold the token `demo-not-a-real-token`, which sends. A
recipient whose address contains `rejected` is refused outright (Gmail's 400).

Every message sent is kept in `FakeGmail.sent`, every send tried (whether or not Gmail took
it) in `FakeGmail.attempts` by recipient, and every grant revoked in `FakeGmail.revoked` (this
process only), for backend tests. The end-to-end specs read what was sent from the
sender's mailbox (below) through `GET /api/dev/gmail/sent`, since the worker sends and the API
answers.

**The mailbox.** Each connected address has a mailbox the mailbox sync reads, kept as a JSON
file under the storage folder (`<STORAGE_URL>/fake-gmail/`), so the API and the worker, which
are separate processes in `make e2e`, see the same one. Every message sent goes into the
sender's mailbox with the `SENT` label, as Gmail does, and `deliver` adds an incoming one (the
end-to-end specs call it through `POST /api/dev/gmail/inbox` to have a candidate reply, or an
address bounce). Each change moves the mailbox's history id on by one. Reading with a grant
containing `revoked` fails as a revoked grant would, and with one containing `unreachable` as if
Gmail couldn't be reached.

**Findymail.** Finds `first.last@<company>.example` for anyone with a name and a company,
except at a company whose name contains `Stealth` (no domain to find), and fails as if Findymail
were down at one whose name contains `Unreachable`. With only a LinkedIn URL, it uses the
profile's slug.

**MillionVerifier.** An address containing `invalid` is `invalid`, one containing `catchall` is
`risky`, and everything else is `verified`. An address containing `unverifiable` fails as if
MillionVerifier were down.
"""

import base64
import contextlib
import fcntl
import hashlib
import re
import time
import unicodedata
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.message import Message
from email.utils import parseaddr
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.providers import storage
from app.providers.findymail import FoundEmail
from app.providers.gmail import (
    READ_SCOPE,
    SCOPES,
    Changes,
    Fetched,
    GmailError,
    Grant,
    HistoryGone,
    Listed,
    Sent,
    classify,
    redirect_uri,
)
from app.providers.millionverifier import Verification
from app.providers.people import ProviderError

FAKE_CODE = "fake-gmail-ok"
# How far ahead a `dailylimit` mailbox's refusal says to retry after.
MAIL_LIMIT_FOR = timedelta(hours=3)
# Where a new mailbox's history starts. A `since` below `FIRST_HISTORY` reads as history Gmail
# no longer keeps (`HistoryGone`), which a test can use to reach the catch-up path.
FIRST_HISTORY = 1000


class _Stored(BaseModel):
    id: str
    thread_id: str
    labels: tuple[str, ...] = ()
    history_id: int
    internal_date: int | None = None
    # base64 of the raw RFC 2822 bytes.
    raw: str

    @property
    def listed(self) -> Listed:
        return Listed(self.id, self.thread_id, self.labels)

    @property
    def fetched(self) -> Fetched:
        return Fetched(
            id=self.id,
            thread_id=self.thread_id,
            labels=self.labels,
            raw=base64.b64decode(self.raw),
            internal_date=self.internal_date,
        )


class _Mailbox(BaseModel):
    history_id: int = FIRST_HISTORY
    messages: list[_Stored] = Field(default_factory=list)


def _mailbox_path(mailbox: str) -> Path:
    digest = hashlib.sha256(mailbox.strip().lower().encode()).hexdigest()[:24]
    return storage.local_root() / "fake-gmail" / f"{digest}.json"


@contextlib.contextmanager
def _open_mailbox(mailbox: str) -> Iterator[_Mailbox]:
    """The mailbox's contents, locked against the other process for as long as it's open, and
    written back when the block ends."""
    path = _mailbox_path(mailbox)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                data = _Mailbox.model_validate_json(path.read_bytes())
            except (FileNotFoundError, ValidationError):
                data = _Mailbox()
            yield data
            tmp = path.with_suffix(".tmp")
            tmp.write_text(data.model_dump_json())
            tmp.replace(path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def deliver(
    mailbox: str,
    raw: bytes,
    *,
    thread_id: str | None = None,
    labels: tuple[str, ...] = ("INBOX", "UNREAD"),
    message_id: str | None = None,
    at: datetime | None = None,
) -> Fetched:
    """Put a message in `mailbox`, as Gmail would on receiving (or sending) it, at `at` (now,
    unless a test says it came earlier)."""
    with _open_mailbox(mailbox) as data:
        data.history_id += 1
        item = _Stored(
            id=message_id or f"fake-{uuid.uuid4().hex[:16]}",
            thread_id=thread_id or f"fake-thread-{uuid.uuid4().hex[:12]}",
            labels=labels,
            history_id=data.history_id,
            internal_date=int((at.timestamp() if at else time.time()) * 1000),
            raw=base64.b64encode(raw).decode(),
        )
        data.messages.append(item)
    return item.fetched


def mailbox_messages(mailbox: str) -> list[Fetched]:
    """Everything in the mailbox, oldest first."""
    with _open_mailbox(mailbox) as data:
        return [m.fetched for m in data.messages]


@dataclass(frozen=True)
class FakeSent:
    refresh_token: str
    thread_id: str
    id: str
    message: Message

    @property
    def to(self) -> str:
        return str(self.message["To"])

    @property
    def text(self) -> str:
        payload = self.message.get_payload(decode=True)
        return payload.decode() if isinstance(payload, bytes) else str(payload)


def google_error(status: int, reason: str, message: str) -> httpx.Response:
    """A Google API error in Gmail's v1 shape."""
    body = {"code": status, "message": message, "errors": [{"reason": reason, "message": message}]}
    return httpx.Response(status, json={"error": body})


def mail_sending_limit(retry_at: datetime) -> httpx.Response:
    """Gmail's answer once a mailbox reaches its sending limit
    (https://developers.google.com/workspace/gmail/api/guides/handle-errors)."""
    at = (
        retry_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.")
        + f"{retry_at.microsecond // 1000:03d}Z"
    )
    message = f"User-rate limit exceeded.  Retry after {at} (Mail sending)"
    body = {
        "code": 429,
        "message": message,
        "errors": [{"message": message, "domain": "usageLimits", "reason": "rateLimitExceeded"}],
        "status": "RESOURCE_EXHAUSTED",
    }
    return httpx.Response(429, json={"error": body})


class FakeGmail:
    sent: ClassVar[list[FakeSent]] = []
    attempts: ClassVar[list[str]] = []
    revoked: ClassVar[list[str]] = []
    # Messages already looked for in Sent, for the modes that differ on the first look.
    looked: ClassVar[set[str]] = set()

    @classmethod
    def forget(cls) -> None:
        cls.sent.clear()
        cls.attempts.clear()
        cls.revoked.clear()
        cls.looked.clear()

    def authorize_url(self, state: str, login_hint: str, redirect: str | None = None) -> str:
        return f"{redirect or redirect_uri()}?{urlencode({'code': FAKE_CODE, 'state': state})}"

    async def exchange(self, code: str, *, hint: str, redirect: str | None = None) -> Grant:
        if "bad" in code:
            raise GmailError("Google refused the code", status=400)
        scopes = (READ_SCOPE,) if "noscope" in code else SCOPES
        return Grant(refresh_token=f"fake-refresh-{code}", scopes=scopes, email=hint.lower())

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent:
        message = message_from_bytes(raw)
        self.attempts.append(parseaddr(str(message["To"] or ""))[1])
        if "revoked" in refresh_token:
            raise GmailError("Google no longer accepts Parley's access", status=401, auth=True)
        if "unreachable" in refresh_token:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)
        if "dailylimit" in refresh_token:
            raise classify(mail_sending_limit(datetime.now(UTC) + MAIL_LIMIT_FOR))
        if "projectquota" in refresh_token:
            raise classify(google_error(403, "dailyLimitExceeded", "Daily Limit Exceeded"))
        if "badclient" in refresh_token:
            raise classify(httpx.Response(401, json={"error": "invalid_client"}))
        if "ratelimit" in refresh_token:
            raise GmailError("Gmail asked Parley to slow down", status=403, limit="rate")
        if "timeout" in refresh_token:
            raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)
        if "rejected" in str(message["To"]).lower():
            raise GmailError("Gmail refused the message (400 invalidArgument)", status=400)
        sent = FakeSent(
            refresh_token=refresh_token,
            thread_id=thread_id or f"fake-thread-{uuid.uuid4().hex[:12]}",
            id=f"fake-{uuid.uuid4().hex[:16]}",
            message=message,
        )
        self.sent.append(sent)
        sender = parseaddr(str(message["From"] or ""))[1]
        if sender:
            deliver(sender, raw, thread_id=sent.thread_id, labels=("SENT",), message_id=sent.id)
        if "lost-answer" in refresh_token:
            raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)
        return Sent(id=sent.id, thread_id=sent.thread_id)

    async def revoke(self, refresh_token: str) -> None:
        self.revoked.append(refresh_token)

    @staticmethod
    def _check_read(refresh_token: str) -> None:
        if "revoked" in refresh_token and "on-send" not in refresh_token:
            raise GmailError("Google no longer accepts Parley's access", status=401, auth=True)
        if "unreachable" in refresh_token:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)

    async def history_id(self, refresh_token: str, *, mailbox: str) -> str:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            return str(data.history_id)

    async def changes(self, refresh_token: str, *, mailbox: str, since: str) -> Changes:
        self._check_read(refresh_token)
        start = int(since)
        if start < FIRST_HISTORY:
            raise HistoryGone(f"Gmail no longer has {mailbox}'s history from {since}", status=404)
        with _open_mailbox(mailbox) as data:
            found = tuple(m.listed for m in data.messages if m.history_id > start)
            return Changes(messages=found, history_id=str(data.history_id))

    async def thread(self, refresh_token: str, *, mailbox: str, thread_id: str) -> list[Listed]:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            return [m.listed for m in data.messages if m.thread_id == thread_id]

    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None:
        self._check_read(refresh_token)
        first = rfc_id not in self.looked
        self.looked.add(rfc_id)
        unreachable = GmailError("Gmail couldn't be reached (ConnectError)", transient=True)
        if "lookup-fails-once" in refresh_token:
            if first:
                raise unreachable
        elif "lookup-fails" in refresh_token:
            raise unreachable
        if "sent-lags" in refresh_token and first:
            return None
        with _open_mailbox(mailbox) as data:
            for m in data.messages:
                if "SENT" not in m.labels:
                    continue
                parsed = message_from_bytes(base64.b64decode(m.raw))
                if str(parsed.get("Message-ID", "")).strip() == rfc_id.strip():
                    return Sent(id=m.id, thread_id=m.thread_id)
        return None

    async def fetch(self, refresh_token: str, *, mailbox: str, message_id: str) -> Fetched | None:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            for m in data.messages:
                if m.id == message_id:
                    return m.fetched
        return None


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


class FakeFindymail:
    name = "Findymail"

    async def find(self, *, name: str, company: str, linkedin: str | None) -> FoundEmail | None:
        if "stealth" in company.lower():
            return None
        if "unreachable" in company.lower():
            raise ProviderError("findymail", "answered 503", status=503)
        parts = [_slug(p) for p in name.split() if _slug(p)]
        if parts and company.strip():
            local = ".".join([parts[0], parts[-1]] if len(parts) > 1 else parts)
            return FoundEmail(f"{local}@{_slug(company)}.example", "findymail")
        if linkedin:
            handle = re.sub(r"[^a-z.]", "", linkedin.rstrip("/").rsplit("/", 1)[-1].lower())
            if handle:
                return FoundEmail(f"{handle}@work.example", "findymail")
        return None


class FakeMillionVerifier:
    name = "MillionVerifier"

    async def verify(self, email: str) -> Verification:
        lowered = email.lower()
        if "unverifiable" in lowered:
            raise ProviderError("millionverifier", "answered 503", status=503)
        if "invalid" in lowered:
            return Verification(email, "invalid", "invalid", "millionverifier")
        if "catchall" in lowered:
            return Verification(email, "risky", "catch_all", "millionverifier")
        return Verification(email, "verified", "ok", "millionverifier")
