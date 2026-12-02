"""In-process stand-ins for Gmail, Findymail and MillionVerifier (`FAKE_PROVIDERS=true`).

Tests and `make e2e` use them in place of the real adapters; none touches the network.

**Gmail.** The consent screen is skipped: `authorize_url` points straight at Parley's own
callback with the code `fake-gmail-ok`, and the mailbox connected is the recruiter's own address.
A browser test can change the code in that URL to reach other states:

- a code containing `bad` is refused when it's exchanged (the callback answers `gmail=failed`);
- a code containing `noscope` grants only the read scope (`gmail=denied`);
- a code containing `revoked` connects, then every send is refused as a revoked grant would be,
  so the connection is marked failed and a `reconnect_gmail` notice appears (reading the
  mailbox fails the same way, unless the code also contains `on-send`: then only the send is
  refused, so a test can approve a draft before the grant goes bad);
- a code containing `unreachable` connects, then every send fails as if Gmail couldn't be
  reached (a failure that's retried, since Gmail never saw the request);
- a code containing `timeout` connects, then every send times out waiting for Gmail's answer
  (Gmail may have taken it, so the send is failed for review and never retried).

The demo seed's Gmail connections hold the token `demo-not-a-real-token`, which sends. A
recipient whose address contains `rejected` is refused outright (Gmail's 400).

Every message sent is kept in `FakeGmail.sent` (this process only), for backend tests. The end-
to-end specs read what was sent through `GET /api/dev/outbox`, which renders it from the
database the same way.

**The mailbox (M5).** Each connected address has a mailbox the mail job reads, kept as a JSON
file under the storage folder (`<STORAGE_URL>/fake-gmail/`), so the API and the worker, which
are separate processes in `make e2e`, see the same one. Every message sent goes into the
sender's mailbox with the `SENT` label, as Gmail does, and `deliver` adds an incoming one (the
end-to-end specs call it through `POST /api/dev/gmail/inbox` to have a candidate reply, or an
address bounce). Each change moves the mailbox's history id on by one. Reading with a grant
containing `revoked` fails as a revoked grant would, and with one containing `unreachable` as if
Gmail couldn't be reached.

**Findymail.** Finds `first.last@<company>.example` for anyone with a name and a company,
except at a company whose name contains `Stealth` (no domain to find). With only a LinkedIn
URL, it uses the profile's slug.

**MillionVerifier.** An address containing `invalid` is `invalid`, one containing `catchall` is
`risky`, and everything else is `verified`. An address containing `unverifiable` fails as if
MillionVerifier were down.
"""

import base64
import contextlib
import fcntl
import hashlib
import json
import re
import time
import unicodedata
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from email import message_from_bytes
from email.message import Message
from email.utils import parseaddr
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlencode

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
    redirect_uri,
)
from app.providers.millionverifier import Verification
from app.providers.people import ProviderError

FAKE_CODE = "fake-gmail-ok"
# Where a new mailbox's history starts. A `since` below `FIRST_HISTORY` reads as history Gmail
# no longer keeps (`HistoryGone`), which a test can use to reach the catch-up path.
FIRST_HISTORY = 1000


# --- the mailbox ---------------------------------------------------------------------------


def _mailbox_path(mailbox: str) -> Path:
    digest = hashlib.sha256(mailbox.strip().lower().encode()).hexdigest()[:24]
    return storage.local_root() / "fake-gmail" / f"{digest}.json"


@contextlib.contextmanager
def _open_mailbox(mailbox: str) -> Iterator[dict[str, Any]]:
    """The mailbox's contents, locked against the other process for as long as it's open, and
    written back when the block ends."""
    path = _mailbox_path(mailbox)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                data: dict[str, Any] = json.loads(path.read_text())
            except (FileNotFoundError, ValueError):
                data = {"history_id": FIRST_HISTORY, "messages": []}
            yield data
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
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
) -> Fetched:
    """Put a message in `mailbox`, as Gmail would on receiving (or sending) it."""
    with _open_mailbox(mailbox) as data:
        data["history_id"] = int(data["history_id"]) + 1
        item = {
            "id": message_id or f"fake-{uuid.uuid4().hex[:16]}",
            "thread_id": thread_id or f"fake-thread-{uuid.uuid4().hex[:12]}",
            "labels": list(labels),
            "history_id": data["history_id"],
            "internal_date": int(time.time() * 1000),
            "raw": base64.b64encode(raw).decode(),
        }
        data["messages"].append(item)
    return _fetched(item)


def _listed(item: dict[str, Any]) -> Listed:
    return Listed(str(item["id"]), str(item["thread_id"]), tuple(item.get("labels") or ()))


def _fetched(item: dict[str, Any]) -> Fetched:
    return Fetched(
        id=str(item["id"]),
        thread_id=str(item["thread_id"]),
        labels=tuple(item.get("labels") or ()),
        raw=base64.b64decode(item["raw"]),
        internal_date=item.get("internal_date"),
    )


def mailbox_messages(mailbox: str) -> list[Fetched]:
    """Everything in the mailbox, oldest first (for tests)."""
    with _open_mailbox(mailbox) as data:
        return [_fetched(m) for m in data["messages"]]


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


class FakeGmail:
    sent: ClassVar[list[FakeSent]] = []

    def authorize_url(self, state: str, login_hint: str) -> str:
        return f"{redirect_uri()}?{urlencode({'code': FAKE_CODE, 'state': state})}"

    async def exchange(self, code: str, *, hint: str) -> Grant:
        if "bad" in code:
            raise GmailError("Google refused the code", status=400)
        scopes = (READ_SCOPE,) if "noscope" in code else SCOPES
        return Grant(refresh_token=f"fake-refresh-{code}", scopes=scopes, email=hint.lower())

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent:
        if "revoked" in refresh_token:
            raise GmailError("Google no longer accepts Parley's access", status=401, auth=True)
        if "unreachable" in refresh_token:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)
        if "dailylimit" in refresh_token:
            raise GmailError(
                "Gmail's daily sending limit for this account is reached", status=403, limit="daily"
            )
        if "ratelimit" in refresh_token:
            raise GmailError("Gmail asked Parley to slow down", status=403, limit="rate")
        if "timeout" in refresh_token:
            raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)
        message = message_from_bytes(raw)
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
        return Sent(id=sent.id, thread_id=sent.thread_id)

    async def revoke(self, refresh_token: str) -> None:
        return None

    @staticmethod
    def _check_read(refresh_token: str) -> None:
        if "revoked" in refresh_token and "on-send" not in refresh_token:
            raise GmailError("Google no longer accepts Parley's access", status=401, auth=True)
        if "unreachable" in refresh_token:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)

    async def history_id(self, refresh_token: str, *, mailbox: str) -> str:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            return str(data["history_id"])

    async def changes(self, refresh_token: str, *, mailbox: str, since: str) -> Changes:
        self._check_read(refresh_token)
        start = int(since)
        if start < FIRST_HISTORY:
            raise HistoryGone(f"Gmail no longer has {mailbox}'s history from {since}", status=404)
        with _open_mailbox(mailbox) as data:
            found = tuple(_listed(m) for m in data["messages"] if int(m["history_id"]) > start)
            return Changes(messages=found, history_id=str(data["history_id"]))

    async def recent(self, refresh_token: str, *, mailbox: str, days: int) -> list[Listed]:
        self._check_read(refresh_token)
        cutoff = (time.time() - days * 86400) * 1000
        with _open_mailbox(mailbox) as data:
            return [
                Listed(str(m["id"]), str(m["thread_id"]))
                for m in data["messages"]
                if int(m.get("internal_date") or 0) >= cutoff
            ]

    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            for m in data["messages"]:
                if "SENT" not in (m.get("labels") or []):
                    continue
                parsed = message_from_bytes(base64.b64decode(m["raw"]))
                if str(parsed.get("Message-ID", "")).strip() == rfc_id.strip():
                    return Sent(id=str(m["id"]), thread_id=str(m["thread_id"]))
        return None

    async def fetch(self, refresh_token: str, *, mailbox: str, message_id: str) -> Fetched | None:
        self._check_read(refresh_token)
        with _open_mailbox(mailbox) as data:
            for m in data["messages"]:
                if m["id"] == message_id:
                    return _fetched(m)
        return None


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


class FakeFindymail:
    name = "Findymail"

    async def find(self, *, name: str, company: str, linkedin: str | None) -> FoundEmail | None:
        if "stealth" in company.lower():
            return None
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
