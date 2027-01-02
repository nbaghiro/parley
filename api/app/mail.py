"""The mailbox (`.docs/agent-runtime.md` section 2.3): read a connected Gmail for replies and
bounces.

`sync(connection_id, since=history_id)` is one look at the mailbox, run by the mailbox workflow
every `mail_poll_seconds`:

1. Asks Gmail for the messages added since `since`. With no history id, or when Gmail no
   longer keeps history that old, it catches up instead: it reads each Gmail thread Parley wrote
   on from this mailbox in the last `CATCH_UP_DAYS` days, so a reply that came while Gmail was
   disconnected is read however long ago it came.
2. Fetches each one it hasn't recorded and reads it (`read`):
   - its own sent mail (the `SENT` label, or from the connected address) is skipped;
   - a delivery-status report (a bounce) or an abuse report (a complaint) sets
     `person.do_not_contact`, but only when the report names an email Parley sent or arrived on
     its Gmail thread, and only for addresses Parley has written to;
   - anything else is a reply when it's on the Gmail thread of an email Parley sent, or names
     one of Parley's Message-IDs in `In-Reply-To` or `References`, and it came from one of the
     person's addresses. From anyone else (a colleague answering, the person forwarding the
     thread on) it isn't read as theirs: the follow-ups stop and a hand-off tells the recruiter
     who wrote and what. Other mail is left alone.
3. Returns the history id to read from next, which the workflow keeps.

Each message is recorded in its own transaction. A reply is an inbound `message` with Gmail's
id as `external_id`; the unique index on `(user_id, external_id)` makes recording idempotent.
Recording signals the candidate's workflow (`reply_received`), which reads the reply.

When fetching fails part way, or Postgres can't be reached while recording, the history id
isn't moved on, so the next sync reads the same changes again and the dedupe skips what was
recorded. A message Gmail returns that Parley can't parse, or that Postgres refuses to store, is
set aside (`SyncResult.set_aside`), so one bad email can't stall the mailbox. A grant Google no
longer honours marks the connection `failed`, which shows in Needs you.

The history id belongs to one mailbox, and so does a Gmail thread id. `sync` is told which
mailbox the history id is from (`mailbox`), and when the connection now holds another address
(the recruiter reconnected Gmail as someone else), it catches up on the new mailbox instead of
reading its history from the old one's id. Each email keeps the mailbox it was sent from or
arrived in (`message.mailbox`), so a thread is only matched in its own mailbox. Replies to
emails sent from the old mailbox arrive there, where Parley can't read them;
`other_mailboxes` names it, and Settings says so.
"""

import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.message import Message as MailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html import unescape
from typing import Literal

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import crypto, decisions, replies, sending, signals
from app.activity import record
from app.db import get_sessionmaker
from app.people import stop_contact
from app.providers.gmail import (
    Fetched,
    GmailError,
    HistoryGone,
    Listed,
    gmail_client,
    refresh_token_of,
)
from app.stage import IN_CONVERSATION
from app.tables import Candidate, Connection, Decision, Message, Person, PersonEmail, Search

log = logging.getLogger("parley.mail")

# A catch-up reads each Gmail thread Parley wrote on from the mailbox in the last
# `CATCH_UP_DAYS`, the most recent `CATCH_UP_THREADS` of them.
CATCH_UP_DAYS = 90
CATCH_UP_THREADS = 500
BODY_MAX = 20_000
PARLEY_ID = re.compile(
    r"<parley-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@", re.I
)
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
DAEMONS = ("mailer-daemon", "postmaster", "mail-daemon")


def transient(error: Exception) -> bool:
    """A database failure that says nothing about the message, so it's read again next time.
    A connection Postgres cut mid-query (a restart, a failover) comes as a plain DBAPIError
    that marks the connection invalidated."""
    if isinstance(error, DBAPIError) and error.connection_invalidated:
        return True
    return isinstance(error, OperationalError | InterfaceError | PoolTimeout | OSError)


@dataclass(frozen=True)
class Reply:
    gmail_id: str
    thread_id: str
    sender: str
    subject: str
    text: str
    # The email's own Message-ID, so an answer can say it replies to it.
    rfc_id: str | None
    # Parley message ids named in In-Reply-To and References.
    refs: tuple[uuid.UUID, ...]
    received_at: datetime | None
    # An automatic answer (out of office, vacation): it doesn't count as a reply.
    automatic: bool = False


@dataclass(frozen=True)
class Bounce:
    gmail_id: str
    kind: Literal["bounce", "complaint"]
    recipients: tuple[str, ...]
    # A permanent failure (5.x.x, or a report that says so). A delay is only logged.
    permanent: bool
    status: str
    # Parley message ids the report names (in the returned headers, In-Reply-To or References).
    refs: tuple[uuid.UUID, ...]
    # The Gmail thread it arrived on. A bounce Gmail generates sits on the thread of the email
    # that bounced.
    thread_id: str = ""


@dataclass(frozen=True)
class Own:
    gmail_id: str


Read = Reply | Bounce | Own


def _refs(*texts: str) -> tuple[uuid.UUID, ...]:
    found: list[uuid.UUID] = []
    for t in texts:
        for match in PARLEY_ID.findall(t or ""):
            value = uuid.UUID(match)
            if value not in found:
                found.append(value)
    return tuple(found)


def _addr(value: str) -> str:
    return parseaddr(value or "")[1].strip().lower()


def _strip_html(value: str) -> str:
    value = re.sub(r"(?is)<(script|style).*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", value)
    return unescape(re.sub(r"<[^>]+>", "", value))


def _body_text(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError):
        payload = part.get_payload(decode=True)
        content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""
    if not isinstance(content, str):
        return ""
    return _strip_html(content) if part.get_content_type() == "text/html" else content


QUOTE_HEADER = re.compile(
    r"^(on .{3,200}wrote:|le .{3,200}a écrit\s?:|-{2,}\s*original message\s*-{2,}|"
    r"from:\s.+|sent from my \w+)\s*$",
    re.I,
)


def clean_reply(content: str) -> str:
    """The new text of a reply: the quoted message under it and a phone signature line are
    cut, and line endings are made plain."""
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kept: list[str] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        # Gmail wraps a long "On ... wrote:" line, so its end can be on the next line.
        wrapped = f"{stripped} {lines[i + 1].strip()}" if i + 1 < len(lines) else stripped
        if (
            stripped.startswith(">")
            or QUOTE_HEADER.match(stripped)
            or (stripped.lower().startswith("on ") and QUOTE_HEADER.match(wrapped))
        ):
            break
        kept.append(line.rstrip())
    out = "\n".join(kept).strip()
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out[:BODY_MAX]


def _automatic(msg: EmailMessage) -> bool:
    auto = str(msg.get("Auto-Submitted", "")).strip().lower()
    if auto and auto != "no":
        return True
    if msg.get("X-Autoreply") or msg.get("X-Autorespond"):
        return True
    if str(msg.get("Precedence", "")).strip().lower() in ("auto_reply", "bulk", "junk"):
        return True
    title = str(msg.get("Subject", "")).lower()
    return title.startswith(("automatic reply", "out of office", "auto:", "autoreply"))


def _report_fields(msg: EmailMessage, wanted: str) -> list[MailMessage]:
    """The header blocks of the report part (`message/delivery-status` or
    `message/feedback-report`) of a `multipart/report`."""
    blocks: list[MailMessage] = []
    for part in msg.walk():
        if part.get_content_type() != wanted:
            continue
        payload = part.get_payload()
        if isinstance(payload, list):
            blocks += [p for p in payload if isinstance(p, MailMessage)]
        elif isinstance(payload, str):
            parsed = BytesParser(policy=policy.default).parsebytes(payload.encode())
            blocks.append(parsed)
    return blocks


def _recipient(value: str) -> str | None:
    # "rfc822; person@example.com"
    _, _, addr = (value or "").partition(";")
    found = EMAIL.search(addr or value or "")
    return found.group(0).lower() if found else None


def read(fetched: Fetched, mailbox: str) -> Read:
    """What one fetched message is, for the mailbox sync."""
    msg = BytesParser(policy=policy.default).parsebytes(fetched.raw)
    assert isinstance(msg, EmailMessage)
    sender = _addr(str(msg.get("From", "")))
    labels = set(fetched.labels)
    if "SENT" in labels or "DRAFT" in labels or (sender and sender == mailbox.strip().lower()):
        return Own(fetched.id)
    raw_text = fetched.raw.decode("utf-8", "replace")
    header_refs = _refs(str(msg.get("In-Reply-To", "")), str(msg.get("References", "")))
    content_type = msg.get_content_type()
    report = str(msg.get_param("report-type", "") or "").lower()

    if content_type == "multipart/report" and report == "feedback-report":
        recipients: list[str] = []
        for block in _report_fields(msg, "message/feedback-report"):
            for key in ("Original-Rcpt-To", "Removal-Recipient"):
                found = _recipient(str(block.get(key, "")))
                if found:
                    recipients.append(found)
        return Bounce(
            fetched.id,
            "complaint",
            tuple(dict.fromkeys(recipients)),
            True,
            "abuse",
            _refs(raw_text) or header_refs,
            fetched.thread_id,
        )

    title = str(msg.get("Subject", ""))
    local = sender.split("@", 1)[0]
    if content_type == "multipart/report" and report == "delivery-status":
        recipients = []
        permanent = False
        status = ""
        for block in _report_fields(msg, "message/delivery-status"):
            found = _recipient(
                str(block.get("Final-Recipient", "") or block.get("Original-Recipient", ""))
            )
            action = str(block.get("Action", "")).strip().lower()
            code = str(block.get("Status", "")).strip()
            if found:
                recipients.append(found)
            if action == "failed" or code.startswith("5"):
                permanent = True
                status = code or status or "5.0.0"
            elif code and not status:
                status = code
        return Bounce(
            fetched.id,
            "bounce",
            tuple(dict.fromkeys(recipients)),
            permanent,
            status,
            _refs(raw_text) or header_refs,
            fetched.thread_id,
        )
    failed_header = str(msg.get("X-Failed-Recipients", ""))
    if failed_header or local in DAEMONS:
        refs = _refs(raw_text) or header_refs
        recipients = [a.lower() for _, a in getaddresses([failed_header]) if a]
        if not recipients and refs:
            # A bounce in no standard shape: the addresses in its text, but only when it names
            # one of Parley's emails. Any other note from a postmaster is just mail.
            recipients = [
                a.lower()
                for a in EMAIL.findall(_body_text(msg))
                if a.lower() not in (sender, mailbox.lower())
            ]
        delayed = "delay" in title.lower() or "will retry" in raw_text.lower()
        return Bounce(
            fetched.id,
            "bounce",
            tuple(dict.fromkeys(recipients)),
            not delayed,
            "" if delayed else "5.0.0",
            refs,
            fetched.thread_id,
        )

    received: datetime | None = None
    if fetched.internal_date:
        received = datetime.fromtimestamp(fetched.internal_date / 1000, UTC)
    else:
        try:
            received = parsedate_to_datetime(str(msg.get("Date", "")))
        except (TypeError, ValueError):
            received = None
    rfc_id = str(msg.get("Message-ID", "")).strip() or None
    return Reply(
        gmail_id=fetched.id,
        thread_id=fetched.thread_id,
        sender=sender,
        subject=" ".join(title.split())[:300],
        text=clean_reply(_body_text(msg)),
        rfc_id=rfc_id,
        refs=header_refs,
        received_at=received,
        automatic=_automatic(msg),
    )


async def _match(
    session: AsyncSession, user_id: uuid.UUID, item: Reply, mailbox: str
) -> tuple[Candidate, Person] | None:
    """The candidate a reply answers: by the Gmail thread of an email Parley sent them from this
    mailbox, then by the Message-IDs it names. An email still `sending` counts for the second:
    Gmail took it but its answer was lost, so Parley doesn't know its thread yet, and the reply
    proves it went."""
    base = (
        select(Candidate, Person)
        .join(Person, Person.id == Candidate.person_id)
        .join(Message, Message.candidate_id == Candidate.id)
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
    found = (
        await session.execute(
            base.where(*_sent_from(user_id, mailbox), Message.thread_id == item.thread_id)
        )
    ).first()
    if found is None and item.refs:
        found = (
            await session.execute(
                base.where(
                    Message.user_id == user_id,
                    Message.channel == "email",
                    Message.direction == "out",
                    Message.status.in_(("sent", "sending")),
                    Message.id.in_(item.refs),
                )
            )
        ).first()
    return (found[0], found[1]) if found else None


async def recorded(session: AsyncSession, user_id: uuid.UUID, gmail_id: str) -> bool:
    found = await session.scalar(
        select(Message.id).where(Message.user_id == user_id, Message.external_id == gmail_id)
    )
    return found is not None


async def record_reply(
    session: AsyncSession, user_id: uuid.UUID, item: Reply, mailbox: str
) -> Message | None:
    """Record a person's reply and stop their follow-ups. Returns the new row, or None when it
    isn't a reply to anyone, is automatic, was recorded before, or came from someone else (then
    it's handed to the recruiter, `_someone_else`)."""
    matched = await _match(session, user_id, item, mailbox)
    if matched is None or item.automatic:
        return None
    if await recorded(session, user_id, item.gmail_id):
        return None
    c, p = matched
    if not await _theirs(session, c, item.sender):
        await _someone_else(session, c, item)
        return None
    try:
        # A savepoint, so a duplicate that raced past the check above unwinds alone. The unique
        # index, not the check, is what makes recording safe under concurrency.
        async with session.begin_nested():
            await _proven(session, user_id, item.refs, thread_id=item.thread_id)
            return await replies.record_reply(
                session,
                candidate=c,
                person=p,
                channel="email",
                body=item.text,
                subject=item.subject or None,
                external_id=item.gmail_id,
                thread_id=item.thread_id,
                rfc_id=item.rfc_id,
                mailbox=mailbox,
                at=item.received_at,
            )
    except IntegrityError:
        return None


async def _theirs(session: AsyncSession, c: Candidate, sender: str) -> bool:
    """The reply came from one of the person's addresses, any of them, or one Parley wrote to
    them at."""
    if not sender:
        return False
    known = await session.scalar(
        select(PersonEmail.id)
        .where(
            PersonEmail.user_id == c.user_id,
            PersonEmail.person_id == c.person_id,
            PersonEmail.email == sender,
        )
        .limit(1)
    )
    if known is not None:
        return True
    written = await session.scalar(
        select(Message.id)
        .where(Message.candidate_id == c.id, Message.direction == "out", Message.address == sender)
        .limit(1)
    )
    return written is not None


# How much of what someone else wrote the hand-off quotes.
QUOTE_MAX = 300


async def _someone_else(session: AsyncSession, c: Candidate, item: Reply) -> None:
    """Someone other than the person wrote on their thread (a colleague answering, the person
    forwarding it on): it isn't read as their reply. The follow-ups stop and the conversation is
    handed to the recruiter with who wrote and what, once per message. Once the conversation is
    over or already the recruiter's, it's left to them in Gmail."""
    if c.stage not in IN_CONVERSATION:
        # Handed off, declined, or never contacted: the recruiter has the thread, or it's over.
        return
    search = await session.get(Search, c.search_id)
    if search is None or search.status == "closed":
        return
    workflow_id = signals.candidate_workflow(c.id)
    key = f"handoff:other:{item.gmail_id}"
    asked = await session.scalar(
        select(Decision.id).where(Decision.workflow_id == workflow_id, Decision.key == key)
    )
    if asked is not None:
        return
    await _proven(session, c.user_id, item.refs, thread_id=item.thread_id)
    await replies.stop_follow_ups(session, c)
    who = item.sender or "an address Parley couldn't read"
    text = " ".join(item.text.split())
    if len(text) > QUOTE_MAX:
        text = text[: QUOTE_MAX - 1].rstrip() + "…"
    why = f"Someone else replied in the thread, from {who}" + (f": {text}" if text else ".")
    await decisions.ask(
        session,
        user_id=c.user_id,
        kind="handoff",
        workflow_id=workflow_id,
        key=key,
        search_id=c.search_id,
        candidate_id=c.id,
        payload={"why": why, "rule": ""},
        label="Handed to you",
    )
    signals.queue(session, workflow_id, "decided")


def _sent_email(user_id: uuid.UUID) -> list[ColumnElement[bool]]:
    """Conditions for an email Parley sent for the recruiter (joined on `Message`)."""
    return [
        Message.user_id == user_id,
        Message.channel == "email",
        Message.direction == "out",
        Message.status == "sent",
    ]


def _sent_from(user_id: uuid.UUID, mailbox: str) -> list[ColumnElement[bool]]:
    """An email Parley sent from `mailbox`, the only one its Gmail thread id means anything in.
    One sent before Parley kept the mailbox counts for any."""
    return [
        *_sent_email(user_id),
        or_(Message.mailbox.is_(None), Message.mailbox == mailbox),
    ]


async def _proven(
    session: AsyncSession, user_id: uuid.UUID, refs: Sequence[uuid.UUID], *, thread_id: str | None
) -> None:
    """A reply or a bounce naming an email still `sending` proves Gmail took it: record it as
    sent (`sending.proven_sent`) before acting on what came back."""
    if not refs:
        return
    waiting = await session.scalars(
        select(Message.id).where(
            Message.user_id == user_id,
            Message.direction == "out",
            Message.status == "sending",
            Message.id.in_(refs),
        )
    )
    for message_id in waiting.all():
        await sending.proven_sent(session, message_id, thread_id=thread_id)


async def record_bounce(
    session: AsyncSession, user_id: uuid.UUID, item: Bounce, mailbox: str
) -> list[Person]:
    """A bounce or a complaint. A bounced address is marked `invalid`, and Parley carries on at
    the person's next usable address; only once every address they have is invalid do they go
    on the never-contact list (`bounced`). A complaint puts them on it at once. Going on the
    list stops what's waiting and ends them in every search: `bounced` for a bounce,
    `declined` for a complaint. Returns the people the report reached.

    Only a report tied to Parley's own mail counts: it names one of the emails Parley sent
    (`refs`) or arrived on the Gmail thread of one, and only addresses Parley has sent email to
    are reached. A delay changes nothing."""
    owned = (
        select(Person)
        .join(Candidate, Candidate.person_id == Person.id)
        .join(Message, Message.candidate_id == Candidate.id)
        .where(*_sent_email(user_id))
    )
    named: list[Person] = []
    if item.refs:
        await _proven(session, user_id, item.refs, thread_id=None)
        named = list((await session.scalars(owned.where(Message.id.in_(item.refs)))).unique())
    on_thread = bool(item.thread_id) and item.thread_id in await sent_threads(
        session, user_id, mailbox
    )
    if not named and not on_thread:
        return []
    recipients = [r.lower() for r in item.recipients]
    held = (
        select(PersonEmail.person_id)
        .where(PersonEmail.user_id == user_id, PersonEmail.email.in_(recipients))
        .scalar_subquery()
    )
    people = (
        list((await session.scalars(owned.where(Person.id.in_(held)))).unique())
        if recipients
        else named
    )
    people = list({p.id: p for p in people}.values())
    if not people or not item.permanent:
        return []
    reason: Literal["bounced", "complained"] = "bounced" if item.kind == "bounce" else "complained"
    why = "Email bounced" if item.kind == "bounce" else "Marked the email as spam"
    bounced = set(recipients)
    if not bounced and item.refs:
        sent_to = select(Message.address).where(
            Message.user_id == user_id, Message.id.in_(item.refs), Message.address.is_not(None)
        )
        bounced = {a.lower() for a in (await session.scalars(sent_to)).all() if a}
    for person in people:
        if item.kind == "bounce":
            hit = [r for r in person.emails if r.email.lower() in bounced]
            for row in hit:
                row.status = "invalid"
            if hit and any(r.status != "invalid" for r in person.emails):
                await record(
                    session,
                    user_id=user_id,
                    actor="system",
                    verb="person.address_bounced",
                    data={"name": person.name, "person_id": str(person.id)},
                )
                continue
        if person.do_not_contact in ("bounced", "complained", "opted_out"):
            continue
        await stop_contact(session, person, reason, actor="system", why=why)
    return people


@dataclass
class SyncResult:
    skipped: bool = False
    first: bool = False
    # Read by catching up rather than from the history since the last sync.
    caught_up: bool = False
    seen: int = 0
    replies: list[uuid.UUID] = field(default_factory=list)
    bounces: int = 0
    # Messages that couldn't be read or recorded; pass them back as `skip` next time.
    set_aside: list[str] = field(default_factory=list)
    # Where to read from next, and the mailbox it belongs to; None when this sync didn't get
    # that far.
    history_id: str | None = None
    mailbox: str | None = None
    error: str | None = None


async def sent_threads(
    session: AsyncSession, user_id: uuid.UUID, mailbox: str, *, days: int | None = None
) -> list[str]:
    """The Gmail threads of the emails Parley sent from `mailbox`, the most recently written to
    first, and only those written to in the last `days` when it's given."""
    last = func.max(Message.sent_at)
    query = (
        select(Message.thread_id)
        .where(*_sent_from(user_id, mailbox), Message.thread_id.is_not(None))
        .group_by(Message.thread_id)
        .order_by(last.desc())
    )
    if days is not None:
        query = query.having(last > func.now() - timedelta(days=days))
    rows = await session.scalars(query)
    return [t for t in rows.all() if t]


async def other_mailboxes(session: AsyncSession, user_id: uuid.UUID, mailbox: str) -> list[str]:
    """The mailboxes other than `mailbox` that Parley sent email from in the last
    `CATCH_UP_DAYS`: replies on those threads arrive there, so they aren't read while `mailbox`
    is the one connected."""
    rows = await session.scalars(
        select(Message.mailbox)
        .where(
            *_sent_email(user_id),
            Message.mailbox.is_not(None),
            Message.mailbox != mailbox,
            Message.sent_at > func.now() - timedelta(days=CATCH_UP_DAYS),
        )
        .distinct()
        .order_by(Message.mailbox)
    )
    return [m for m in rows.all() if m]


async def _failed(session: AsyncSession, connection: Connection, error: str, *, auth: bool) -> None:
    if auth:
        await sending.mark_connection_failed(session, connection, error)
        await session.commit()


async def sync(
    connection_id: uuid.UUID,
    *,
    since: str | None = None,
    mailbox: str | None = None,
    skip: frozenset[str] = frozenset(),
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> SyncResult:
    """Read one Gmail connection's new mail since `since`, a history id of `mailbox` (see the
    module docstring)."""
    maker = sessionmaker or get_sessionmaker()
    try:
        return await _sync(maker, connection_id, since, mailbox, skip)
    except Exception as e:
        log.exception("syncing Gmail connection %s failed", connection_id)
        return SyncResult(error=f"{type(e).__name__}: {e}")


async def _sync(
    maker: async_sessionmaker[AsyncSession],
    connection_id: uuid.UUID,
    since: str | None,
    since_mailbox: str | None,
    skip: frozenset[str],
) -> SyncResult:
    out = SyncResult()
    async with maker() as session:
        connection = await session.get(Connection, connection_id)
        if connection is None or connection.provider != "gmail" or connection.status != "ok":
            return SyncResult(skipped=True)
        user_id = connection.user_id
        gmail = gmail_client()
        if gmail is None:
            return SyncResult(error="Gmail isn't set up on this server")
        try:
            token = refresh_token_of(connection.secret)
        except crypto.Unsealable:
            await _failed(session, connection, "The stored grant can't be read.", auth=True)
            return SyncResult(error="unreadable")
        mailbox = connection.handle
        if since_mailbox is not None and since_mailbox.lower() != mailbox.lower():
            # Reconnected as another address: the history id is the old mailbox's.
            since = None
        listed: Sequence[Listed] = ()
        catch_up = since is None
        latest = since
        try:
            if since is not None:
                try:
                    changes = await gmail.changes(token, mailbox=mailbox, since=since)
                    listed, latest = changes.messages, changes.history_id
                except HistoryGone:
                    catch_up = True
            if catch_up:
                # Where history stands before listing, so nothing that arrives in between is
                # missed by the next sync.
                latest = await gmail.history_id(token, mailbox=mailbox)
                threads = await sent_threads(session, user_id, mailbox, days=CATCH_UP_DAYS)
                caught: list[Listed] = []
                # Oldest first, so replies are recorded in the order they arrived.
                for thread_id in reversed(threads[:CATCH_UP_THREADS]):
                    caught += await gmail.thread(token, mailbox=mailbox, thread_id=thread_id)
                listed = caught
                out.first = since is None
                out.caught_up = True
        except GmailError as e:
            await _failed(session, connection, e.message, auth=e.auth)
            return SyncResult(error=e.message)
        ids = [m.id for m in listed if not {"SENT", "DRAFT"} & set(m.labels)]
        out.seen = len(ids)
        for gmail_id in ids:
            if gmail_id in skip or await recorded(session, user_id, gmail_id):
                continue
            try:
                fetched = await gmail.fetch(token, mailbox=mailbox, message_id=gmail_id)
            except GmailError as e:
                # Stop here and leave the history id where it was: the next sync reads these
                # changes again, and what's already recorded is skipped.
                await _failed(session, connection, e.message, auth=e.auth)
                out.error = e.message
                return out
            if fetched is None:
                continue
            try:
                item = read(fetched, mailbox)
            except Exception:
                log.exception("reading Gmail message %s failed; set aside", gmail_id)
                out.set_aside.append(gmail_id)
                continue
            try:
                if isinstance(item, Reply):
                    row = await record_reply(session, user_id, item, mailbox)
                    if row is not None:
                        out.replies.append(row.id)
                elif isinstance(item, Bounce) and await record_bounce(
                    session, user_id, item, mailbox
                ):
                    out.bounces += 1
                await session.commit()
            except Exception as e:
                await session.rollback()
                signals.discard(session)
                if transient(e):
                    # Postgres was briefly unreachable: stop with the history id where it was,
                    # so the next sync reads this message again.
                    log.error("recording Gmail message %s failed; read again next sync", gmail_id)
                    out.error = f"{type(e).__name__}: {e}"
                    return out
                log.exception("recording Gmail message %s failed; set aside", gmail_id)
                out.set_aside.append(gmail_id)
                continue
            await signals.deliver(session)
        connection = await session.get(Connection, connection_id)
        if connection is not None:
            connection.checked_at = datetime.now(UTC)
            await session.commit()
    out.history_id = latest
    out.mailbox = mailbox
    return out
