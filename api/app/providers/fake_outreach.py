"""In-process stand-ins for Gmail, Findymail and MillionVerifier (`FAKE_PROVIDERS=true`).

Tests and `make e2e` use them in place of the real adapters; none touches the network.

**Gmail.** The consent screen is skipped: `authorize_url` points straight at Parley's own
callback with the code `fake-gmail-ok`, and the mailbox connected is the recruiter's own address.
A browser test can change the code in that URL to reach other states:

- a code containing `bad` is refused when it's exchanged (the callback answers `gmail=failed`);
- a code containing `noscope` grants only the read scope (`gmail=denied`);
- a code containing `revoked` connects, then every send is refused as a revoked grant would be,
  so the connection is marked failed and a `reconnect_gmail` notice appears;
- a code containing `unreachable` connects, then every send fails as if Gmail couldn't be
  reached (a failure that's retried, since Gmail never saw the request);
- a code containing `timeout` connects, then every send times out waiting for Gmail's answer
  (Gmail may have taken it, so the send is failed for review and never retried).

The demo seed's Gmail connections hold the token `demo-not-a-real-token`, which sends. A
recipient whose address contains `rejected` is refused outright (Gmail's 400).

Every message sent is kept in `FakeGmail.sent` (this process only), for backend tests. The end-
to-end specs read what was sent through `GET /api/dev/outbox`, which renders it from the
database the same way.

**Findymail.** Finds `first.last@<company>.example` for anyone with a name and a company,
except at a company whose name contains `Stealth` (no domain to find). With only a LinkedIn
URL, it uses the profile's slug.

**MillionVerifier.** An address containing `invalid` is `invalid`, one containing `catchall` is
`risky`, and everything else is `verified`. An address containing `unverifiable` fails as if
MillionVerifier were down.
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from email import message_from_bytes
from email.message import Message
from typing import ClassVar
from urllib.parse import urlencode

from app.providers.findymail import FoundEmail
from app.providers.gmail import READ_SCOPE, SCOPES, GmailError, Grant, Sent, redirect_uri
from app.providers.millionverifier import Verification
from app.providers.people import ProviderError

FAKE_CODE = "fake-gmail-ok"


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
        return Sent(id=sent.id, thread_id=sent.thread_id)

    async def revoke(self, refresh_token: str) -> None:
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
