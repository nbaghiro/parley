"""The live suite's opt-in Gmail step: one approved email through real Gmail, to Naib's own inbox.

`make e2e-live` runs the journey on fake Gmail, so nothing it drafts can reach the people People
Data Labs found. When the journey passes and the step is set up, `scripts/e2e.sh --live` runs
this module: it takes the intro the journey approved and sent (the newest sent email in the e2e
database), renders it with the code a real send uses (`outreach.render`), addresses it to
`LIVE_TEST_INBOX` instead of the person, and sends it from the mailbox a stored Google grant
belongs to. It checks that the Sent-folder lookup a lost send relies on (`find_sent`, by
Parley's Message-ID) finds the intro Gmail just took, which fails if Gmail rewrote the ID. Then
it reads that mailbox until the reply arrives on the same thread, and checks that Parley's mail
reader (`app.mail.read`) takes it for a reply from the inbox whose headers name the intro.

It refuses any other recipient in code, not only in config: every send goes through
`InboxOnly`, which parses the finished message's To, Cc and Bcc headers (and their Resent-
forms) and raises `Refused` unless the one address in them is `LIVE_TEST_INBOX`. The stack's own
Gmail stays the fake; this module never calls `gmail_client()`.

Set up, all in the environment or the repository's `.env`, never printed:

- `LIVE_TEST_INBOX`: an address Naib owns, and not the sending mailbox (Parley reads mail from
  its own address as its own, never as a reply).
- `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`: the Google OAuth client.
- `LIVE_GMAIL_REFRESH_TOKEN`: a refresh token for the sending mailbox from that client, with the
  `gmail.send` and `gmail.readonly` scopes. While the OAuth app is in Testing, Google expires
  it 7 days after it's minted (`invalid_grant`), so mint it on the day of the run.
- `LIVE_GMAIL_REPLY_SECONDS` (optional, default 600): how long to wait for the reply. Someone
  answers the email by hand, or the inbox has a vacation responder on (an automatic reply
  counts, and the result says it was one).

When any of the first four is missing, the step is skipped and says which; it exits 0.

Usage (from `api/`, with `DATABASE_URL` pointing at the live run's database):

    uv run python -m app.live_gmail
"""

import asyncio
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses
from typing import Literal, Protocol

from sqlalchemy import select

from app import checks, mail, outreach
from app.checks import Context
from app.db import get_sessionmaker
from app.providers.gmail import Fetched, GmailError, GoogleGmail, Listed, Sent
from app.tables import Candidate, Message, Person, Search, User

REQUIRED = (
    "LIVE_TEST_INBOX",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "LIVE_GMAIL_REFRESH_TOKEN",
)
RECIPIENT_HEADERS = ("To", "Cc", "Bcc", "Resent-To", "Resent-Cc", "Resent-Bcc")
ADDRESS = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+")
SUBJECT_PREFIX = "[Parley live test] "
REPLY_SECONDS = 600
POLL_SECONDS = 15.0
# How long the Sent-folder lookup gets to find the intro; Gmail's search can lag behind a send.
SENT_SECONDS = 90.0
SENT_POLL_SECONDS = 10.0


class Refused(Exception):
    """A send the step won't make: a recipient other than LIVE_TEST_INBOX."""


class Sender(Protocol):
    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent: ...


def recipients(raw: bytes) -> set[str]:
    """Every address a message is addressed to, lower-cased, from all its recipient headers."""
    msg = BytesParser(policy=policy.compat32).parsebytes(raw, headersonly=True)
    values = [str(v) for h in RECIPIENT_HEADERS for v in (msg.get_all(h) or [])]
    return {addr.strip().lower() for _, addr in getaddresses(values) if addr.strip()}


class InboxOnly:
    """A Gmail sender that only ever sends to one address. Anything else raises `Refused`
    before Gmail is called."""

    def __init__(self, gmail: Sender, inbox: str) -> None:
        inbox = inbox.strip().lower()
        if not ADDRESS.fullmatch(inbox):
            raise Refused("LIVE_TEST_INBOX isn't one email address")
        self._gmail = gmail
        self.inbox = inbox

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent:
        found = recipients(raw)
        if found != {self.inbox}:
            others = sorted(found - {self.inbox})
            raise Refused(
                "the message is addressed to "
                + (", ".join(others) if others else "no one")
                + ", and this step only sends to LIVE_TEST_INBOX"
            )
        return await self._gmail.send(refresh_token, raw, thread_id=thread_id)


def missing(env: dict[str, str]) -> list[str]:
    return [name for name in REQUIRED if not env.get(name, "").strip()]


def addressed_to_inbox(rendered: EmailMessage, inbox: str) -> bytes:
    """The rendered email readdressed to the inbox alone, marked as a test in its subject."""
    for header in RECIPIENT_HEADERS:
        del rendered[header]
    rendered["To"] = inbox
    subject = str(rendered.get("Subject", ""))
    rendered.replace_header("Subject", SUBJECT_PREFIX + subject)
    return rendered.as_bytes()


async def journey_intro() -> Context | None:
    """The newest email the live journey sent (on the fake Gmail), with what renders it."""
    async with get_sessionmaker()() as session:
        message = await session.scalar(
            select(Message)
            .where(
                Message.direction == "out",
                Message.channel == "email",
                Message.status == "sent",
            )
            .order_by(Message.sent_at.desc())
            .limit(1)
        )
        if message is None:
            return None
        found = (
            await session.execute(
                select(Candidate, Person, Search, User)
                .join(Person, Person.id == Candidate.person_id)
                .join(Search, Search.id == Candidate.search_id)
                .join(User, User.id == Candidate.user_id)
                .where(Candidate.id == message.candidate_id)
            )
        ).first()
        return None if found is None else await checks.context(session, message, *found)


def grant_failed(e: GmailError) -> str:
    """Why the stored grant didn't work, saying what to do about it."""
    if e.code == "invalid_grant":
        return (
            "Live Gmail step: Google refused LIVE_GMAIL_REFRESH_TOKEN (invalid_grant). A token "
            "minted while the OAuth app is in Testing lasts 7 days, so mint a new one."
        )
    if e.operator:
        return (
            f"Live Gmail step: {e.message}. Check GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET "
            "against the OAuth client the refresh token came from."
        )
    return f"Live Gmail step: the grant didn't work ({e.message})."


class Finder(Protocol):
    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None: ...


async def find_in_sent(
    gmail: Finder,
    token: str,
    *,
    mailbox: str,
    raw: bytes,
    sent: Sent,
    seconds: float = SENT_SECONDS,
    poll: float = SENT_POLL_SECONDS,
) -> str | None:
    """None when the Sent-folder lookup by Parley's Message-ID finds the message Gmail took;
    otherwise what went wrong. It's how a send whose answer was lost is recovered
    (`app.sending`), so a miss here means that recovery can't work on this mailbox."""
    rfc_id = str(
        BytesParser(policy=policy.compat32).parsebytes(raw, headersonly=True)["Message-ID"] or ""
    )
    if not rfc_id.strip():
        return "the intro has no Message-ID header"
    deadline = time.monotonic() + seconds
    while True:
        found = await gmail.find_sent(token, mailbox=mailbox, rfc_id=rfc_id)
        if found is not None:
            if found.id != sent.id:
                return "the Sent-folder lookup by Message-ID found a different message"
            return None
        if time.monotonic() >= deadline:
            return (
                f"the Sent-folder lookup by Message-ID didn't find the intro in {seconds:.0f}s "
                "(Gmail may have rewritten the Message-ID)"
            )
        await asyncio.sleep(poll)


def judge_reply(reply: mail.Reply, intro: uuid.UUID) -> tuple[bool, str]:
    """Whether the reply counts, and the line saying what was read. Its headers have to name
    the intro (`In-Reply-To` or `References` carrying Parley's Message-ID), which is how a
    reply is matched when Gmail's thread alone can't say."""
    kind = "an automatic reply" if reply.automatic else "a reply"
    if intro in reply.refs:
        return True, f"Read {kind} from LIVE_TEST_INBOX; its headers name the intro."
    return False, (
        f"Read {kind} from LIVE_TEST_INBOX, but its headers don't name the intro, so Parley's "
        "Message-ID didn't survive the round trip."
    )


class Reader(Protocol):
    async def recent(self, refresh_token: str, *, mailbox: str, days: int) -> list[Listed]: ...

    async def fetch(
        self, refresh_token: str, *, mailbox: str, message_id: str
    ) -> Fetched | None: ...


async def wait_for_reply(
    gmail: Reader,
    token: str,
    *,
    mailbox: str,
    inbox: str,
    sent: Sent,
    seconds: float,
    poll: float = POLL_SECONDS,
) -> mail.Reply | None:
    """The first message on the sent thread that Parley reads as a reply from the inbox."""
    seen: set[str] = {sent.id}
    deadline = time.monotonic() + seconds
    while True:
        for listed in await gmail.recent(token, mailbox=mailbox, days=1):
            if listed.thread_id != sent.thread_id or listed.id in seen:
                continue
            seen.add(listed.id)
            fetched = await gmail.fetch(token, mailbox=mailbox, message_id=listed.id)
            if fetched is None:
                continue
            read = mail.read(fetched, mailbox)
            if isinstance(read, mail.Reply) and read.sender == inbox:
                return read
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(poll)


@dataclass(frozen=True)
class Outcome:
    status: Literal["skipped", "passed", "failed"]
    lines: tuple[str, ...]


async def run(env: dict[str, str]) -> Outcome:
    absent = missing(env)
    if absent:
        return Outcome(
            "skipped",
            (
                "Live Gmail step skipped: set "
                + ", ".join(absent)
                + " to send one approved email to your own inbox (app/live_gmail.py says how).",
            ),
        )
    google = GoogleGmail(env["GOOGLE_CLIENT_ID"], env["GOOGLE_CLIENT_SECRET"])
    token = env["LIVE_GMAIL_REFRESH_TOKEN"]
    try:
        guard = InboxOnly(google, env["LIVE_TEST_INBOX"])
    except Refused as e:
        return Outcome("failed", (f"Live Gmail step refused: {e}.",))
    try:
        sender = await google.address(token)
    except GmailError as e:
        return Outcome("failed", (grant_failed(e),))
    if sender == guard.inbox:
        return Outcome(
            "failed",
            (
                (
                    "Live Gmail step: LIVE_TEST_INBOX is the sending mailbox itself, and Parley "
                    "reads its own mail as its own, never as a reply. Use another address you own."
                ),
            ),
        )

    ctx = await journey_intro()
    if ctx is None or ctx.address is None:
        return Outcome("failed", ("Live Gmail step: the journey sent no email to copy.",))
    rendered = outreach.render(
        user=ctx.user,
        rules=ctx.rules,
        sender=sender,
        candidate=ctx.candidate,
        person=ctx.person,
        address=ctx.address.email,
        message=ctx.message,
    )
    raw = addressed_to_inbox(rendered.email, guard.inbox)
    try:
        sent = await guard.send(token, raw, thread_id=None)
    except Refused as e:
        return Outcome("failed", (f"Live Gmail step refused: {e}.",))
    except GmailError as e:
        return Outcome("failed", (f"Live Gmail step: Gmail didn't send it ({e.message}).",))
    # Addresses stay out of the output: it ends up in CI logs.
    lines = ["Live Gmail step: sent the journey's intro to LIVE_TEST_INBOX."]
    try:
        missed = await find_in_sent(google, token, mailbox=sender, raw=raw, sent=sent)
    except GmailError as e:
        return Outcome("failed", (*lines, f"Looking in Sent failed ({e.message})."))
    if missed is not None:
        return Outcome("failed", (*lines, f"Live Gmail step: {missed}."))
    lines.append("Found it in Sent by Parley's Message-ID.")

    seconds = float(env.get("LIVE_GMAIL_REPLY_SECONDS") or REPLY_SECONDS)
    lines.append(f"Waiting up to {seconds:.0f}s for a reply on that thread.")
    try:
        reply = await wait_for_reply(
            google, token, mailbox=sender, inbox=guard.inbox, sent=sent, seconds=seconds
        )
    except GmailError as e:
        return Outcome("failed", (*lines, f"Reading the mailbox failed ({e.message})."))
    if reply is None:
        return Outcome("failed", (*lines, "No reply came back in time."))
    named, line = judge_reply(reply, ctx.message.id)
    lines.append(line)
    return Outcome("passed" if named else "failed", tuple(lines))


def main() -> None:
    outcome = asyncio.run(run(dict(os.environ)))
    for line in outcome.lines:
        print(line, file=sys.stderr if outcome.status == "failed" else sys.stdout)
    sys.exit(1 if outcome.status == "failed" else 0)


if __name__ == "__main__":
    main()
