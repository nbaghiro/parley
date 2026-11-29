"""The mail job (plan section 8, M5): read each connected Gmail for replies and bounces.

Every `MAIL_POLL_SECONDS` (two minutes) per Gmail connection, `sync(connection_id)`:

1. Reads where the last sync stopped from the latest `mail.synced` log row on the connection
   (`history_id`).
2. Asks Gmail for the messages added since (`changes`). On the first sync, and when Gmail no
   longer keeps history that old, it catches up instead: it lists the last `CATCH_UP_DAYS` days
   of messages and keeps only those on the Gmail thread of an email Parley sent, so a busy
   mailbox isn't read end to end.
3. Fetches each one it hasn't recorded (skipping its own sent mail by label) and reads it
   (`read`):
   - its own sent mail (the `SENT` label, or from the connected address) is skipped;
   - a delivery-status report (a bounce) or an abuse report (a complaint) goes to
     `record_bounce`, which blocks the address and declines the person, but only when the
     report names an email Parley sent or arrived on its Gmail thread, and only for addresses
     Parley has written to;
   - anything else is a reply when it's on the Gmail thread of an email Parley sent to a
     candidate, or names one of Parley's Message-IDs in `In-Reply-To` or `References`. Other
     mail is none of Parley's business and is left alone, unrecorded.
4. Writes a `mail.synced` row with the new history id.

Each message is recorded in its own transaction. A reply is a `message` row with Gmail's id as
`external_id`; the unique index on `(user_id, external_id)` makes recording idempotent, so a
message seen twice (two syncs, a catch-up, a retry) is recorded once. Recording is cheap and
durable; reading the reply (classify and draft an answer, an LLM run) is the reply job's, which
picks up every recorded reply nobody has asked about yet (`app.agents.answer`). This is the
split Sourcewell's inbound path settled on: record, then route.

When fetching fails part way, the history id isn't moved on, so the next sync reads the same
changes again and the dedupe skips what was already recorded. A message that Gmail returns but
Parley can't read or record (a malformed email, a bug) is set aside instead: a `mail.skipped`
row on the connection names it and the error, later syncs pass over it, and the messages after
it are still read, so one bad email can't stall the mailbox.

A reply is matched to a candidate by thread or Message-ID, whoever sent it. When the sender
isn't the address Parley wrote to (a colleague the email was forwarded to, someone copied in,
a ticketing system), the `reply.received` row says so (`from_candidate: false`) and the reply
job leaves the decision to the recruiter rather than acting on what it says.

A grant Google no longer honours marks the connection failed and posts the `reconnect_gmail`
notice, as a send would.

Two workers never sync the same mailbox at once: `sync` holds an advisory lock on the
connection for as long as it runs and returns at once when another holds it.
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
from typing import Any, Literal

from sqlalchemy import Select, exists, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import crypto, replies
from app.blocking import stop_contact
from app.cards import notice
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.providers.gmail import (
    Fetched,
    GmailError,
    HistoryGone,
    Listed,
    gmail_client,
    refresh_token_of,
)
from app.settings import get_settings
from app.tables import Candidate, Connection, Log, Message, Search, User

log = logging.getLogger("parley.mail")

SYNCED = "mail.synced"
SYNC_FAILED = "mail.failed"
# A message that couldn't be read or recorded, kept so it isn't retried on every sync and
# isn't lost without a trace.
SKIPPED = "mail.skipped"
POLL_VERBS = (SYNCED, SYNC_FAILED)
CATCH_UP_DAYS = 7
MAIL_LOCK_SPACE = 0x6D41
BODY_MAX = 20_000
PARLEY_ID = re.compile(
    r"<parley-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@", re.I
)
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
DAEMONS = ("mailer-daemon", "postmaster", "mail-daemon")
RECONNECT = (
    "Gmail stopped accepting Parley's access, so Parley can't read replies. Reconnect Gmail to "
    "pick them up."
)


# --- reading one message ---------------------------------------------------------------------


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
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(">") or QUOTE_HEADER.match(stripped):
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
    """What one fetched message is, for the mail job."""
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


# --- recording -------------------------------------------------------------------------------


async def _match(session: AsyncSession, user: User, item: Reply) -> tuple[Candidate, Search] | None:
    """The candidate a reply answers: by the Gmail thread of an email Parley sent them, then by
    the Message-IDs it names."""
    base = (
        select(Candidate, Search)
        .join(Search, Search.id == Candidate.search_id)
        .join(Message, Message.candidate_id == Candidate.id)
        .where(
            Search.user_id == user.id,
            Message.user_id == user.id,
            Message.channel == "email",
            Message.speaker != "candidate",
            Message.status == "sent",
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
    found = (await session.execute(base.where(Message.thread_id == item.thread_id))).first()
    if found is None and item.refs:
        found = (await session.execute(base.where(Message.id.in_(item.refs)))).first()
    return (found[0], found[1]) if found else None


async def recorded(session: AsyncSession, user_id: uuid.UUID, gmail_id: str) -> bool:
    found = await session.scalar(
        select(Message.id).where(Message.user_id == user_id, Message.external_id == gmail_id)
    )
    return found is not None


async def skipped(session: AsyncSession, user_id: uuid.UUID, gmail_id: str) -> bool:
    """The message failed to be read or recorded once and was set aside (`SKIPPED`)."""
    found = await session.scalar(
        select(Log.id)
        .where(Log.user_id == user_id, Log.verb == SKIPPED, Log.data["gmail_id"].astext == gmail_id)
        .limit(1)
    )
    return found is not None


def from_candidate(sender: str, c: Candidate) -> bool:
    """Whether a reply came from the address Parley wrote to. A colleague the email was
    forwarded to, someone copied in, or a ticketing system answering on the thread didn't."""
    return not c.email or not sender or sender.strip().lower() == c.email.strip().lower()


async def record_reply(
    session: AsyncSession, user: User, connection: Connection, item: Reply
) -> Message | None:
    """Record a candidate's reply and stop their follow-ups. Returns the new row, or None when
    it isn't a reply to anyone, or was recorded before."""
    matched = await _match(session, user, item)
    if matched is None:
        return None
    c, s = matched
    if item.automatic:
        if not await _logged(session, user, "mail.auto_reply", item.gmail_id):
            await write_log(
                session,
                user_id=user.id,
                actor="worker",
                verb="mail.auto_reply",
                subject=subject("candidate", c.id),
                data={"gmail_id": item.gmail_id, "subject": item.subject, "search_id": str(s.id)},
            )
        return None
    if await recorded(session, user.id, item.gmail_id):
        return None
    row = Message(
        user_id=user.id,
        search_id=s.id,
        candidate_id=c.id,
        channel="email",
        speaker="candidate",
        subject=item.subject or None,
        body=item.text,
        external_id=item.gmail_id,
        thread_id=item.thread_id,
        sent_at=item.received_at,
    )
    try:
        # A savepoint, so a duplicate that raced past the check above unwinds alone. The unique
        # index, not the check, is what makes recording safe under concurrency.
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        session.expunge(row)
        return None
    row.cards = [{"type": "reply", "ref": f"message:{row.id}"}]
    own = from_candidate(item.sender, c)
    await write_log(
        session,
        user_id=user.id,
        actor="candidate",
        verb=replies.RECEIVED,
        subject=subject("message", row.id),
        data={
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            "from": item.sender,
            # False when someone other than the candidate wrote on the thread: the reply job
            # then leaves the decision to the recruiter (`app.replies.other_sender`).
            "from_candidate": own,
            "gmail_id": item.gmail_id,
            "rfc_id": item.rfc_id,
            "mailbox": connection.handle,
        },
    )
    await replies.took_reply(
        session, user, c, s, row, actor="candidate", why="Replied by email", from_candidate=own
    )
    return row


async def _logged(session: AsyncSession, user: User, verb: str, gmail_id: str) -> bool:
    found = await session.scalar(
        select(Log.id)
        .where(Log.user_id == user.id, Log.verb == verb, Log.data["gmail_id"].astext == gmail_id)
        .limit(1)
    )
    return found is not None


def _distinct(rows: Sequence[Candidate]) -> list[Candidate]:
    return list({c.id: c for c in rows}.values())


def _sent_email(user: User) -> list[Any]:
    """Conditions for an email Parley sent for the recruiter (joined on `Message`)."""
    return [
        Message.user_id == user.id,
        Message.channel == "email",
        Message.speaker != "candidate",
        Message.status == "sent",
    ]


async def record_bounce(session: AsyncSession, user: User, item: Bounce) -> list[Candidate]:
    """A bounce or a complaint: block the address, decline the people it belongs to and fail
    what's still waiting to them, with a notice in each search's conversation. Returns the
    people declined now.

    Only a report tied to Parley's own mail counts: it names one of the emails Parley sent
    (`refs`) or arrived on the Gmail thread of one. Even then it only reaches addresses Parley
    has sent email to. Anyone can write to the recruiter from an address called postmaster, so
    a report that's tied to nothing, a delay, or one Parley can't match to a candidate changes
    nothing."""
    from app.agents.write import post_notice

    if await _logged(session, user, "email.bounced", item.gmail_id):
        return []
    owned = (
        select(Candidate)
        .join(Search, Search.id == Candidate.search_id)
        .join(Message, Message.candidate_id == Candidate.id)
        .where(Search.user_id == user.id, *_sent_email(user))
    )
    named: list[Candidate] = []
    if item.refs:
        named = _distinct((await session.scalars(owned.where(Message.id.in_(item.refs)))).all())
    on_thread = bool(item.thread_id) and item.thread_id in await sent_threads(session, user)
    if not named and not on_thread:
        return []
    people: list[Candidate] = []
    if item.recipients:
        people = _distinct(
            (await session.scalars(owned.where(Candidate.email.in_(item.recipients)))).all()
        )
    else:
        people = named
    addresses = list(dict.fromkeys(p.email.lower() for p in people if p.email))
    if not people or not addresses:
        return []
    if not item.permanent:
        await write_log(
            session,
            user_id=user.id,
            actor="worker",
            verb="email.delayed",
            subject=subject("candidate", people[0].id),
            data={"gmail_id": item.gmail_id, "emails": addresses, "status": item.status},
        )
        return []
    what = "bounced" if item.kind == "bounce" else "was reported as spam"
    stopped = await stop_contact(
        session,
        user,
        values=addresses,
        reason=item.kind,
        actor="worker",
        stage_why="Email bounced" if item.kind == "bounce" else "Marked the email as spam",
        failed_why=lambda p: f"Email to {p.email} {what}, so nothing more goes to them.",
    )
    for person in stopped.people:
        await write_log(
            session,
            user_id=user.id,
            actor="worker",
            verb="email.bounced",
            subject=subject("candidate", person.id),
            data={
                "gmail_id": item.gmail_id,
                "kind": item.kind,
                "email": person.email,
                "status": item.status,
                "search_id": str(person.search_id),
            },
        )
    for person in stopped.declined:
        search = await session.get(Search, person.search_id)
        if search is None:
            continue
        first = replies.first_name(person.name)
        if item.kind == "bounce":
            line = (
                f"The email to {first} at {person.email} bounced, so Parley stopped writing to "
                "them and added the address to your never-contact list."
            )
        else:
            line = (
                f"{first} marked your email as spam, so Parley stopped writing to them and added "
                "the address to your never-contact list."
            )
        await post_notice(
            session,
            user,
            search,
            level="warning",
            text=line,
            kind=item.kind,
            actor="worker",
            data={"candidate_id": str(person.id)},
        )
    return stopped.declined


# --- syncing a mailbox -----------------------------------------------------------------------


@dataclass
class SyncResult:
    skipped: bool = False
    first: bool = False
    # Read by catching up (the first sync, or history Gmail no longer keeps) rather than from
    # the history since the last sync.
    caught_up: bool = False
    seen: int = 0
    replies: list[uuid.UUID] = field(default_factory=list)
    bounces: int = 0
    # Messages that couldn't be read or recorded, set aside with a `SKIPPED` log row.
    set_aside: list[str] = field(default_factory=list)
    error: str | None = None


async def sent_threads(session: AsyncSession, user: User) -> set[str]:
    """The Gmail threads of emails Parley sent for the recruiter."""
    rows = await session.scalars(
        select(Message.thread_id)
        .where(
            Message.user_id == user.id,
            Message.channel == "email",
            Message.speaker != "candidate",
            Message.status == "sent",
            Message.thread_id.is_not(None),
        )
        .distinct()
    )
    return {t for t in rows.all() if t}


async def last_history_id(session: AsyncSession, connection: Connection) -> str | None:
    row = await session.scalar(
        select(Log)
        .where(
            Log.user_id == connection.user_id,
            Log.verb == SYNCED,
            Log.subject == subject("connection", connection.id),
        )
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )
    value = row.data.get("history_id") if row else None
    return str(value) if value else None


async def _failed(
    session: AsyncSession, user: User, connection: Connection, error: str, *, auth: bool
) -> None:
    if auth:
        from app.sending import mark_failed

        await mark_failed(session, user, connection, error)
        if not await notice.open_with_fix(session, user, "reconnect_gmail"):
            await notice.raise_notice(
                session,
                user,
                level="error",
                text=RECONNECT,
                fix="reconnect_gmail",
                actor="worker",
                data={"kind": "gmail_failed"},
            )
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb=SYNC_FAILED,
        subject=subject("connection", connection.id),
        data={"error": error, "auth": auth},
    )
    await session.commit()


async def _sync(maker: async_sessionmaker[AsyncSession], connection_id: uuid.UUID) -> SyncResult:
    out = SyncResult()
    async with maker() as session:
        connection = await session.get(Connection, connection_id)
        user = await session.get(User, connection.user_id) if connection else None
        if connection is None or user is None or connection.provider != "gmail":
            return SyncResult(skipped=True)
        if connection.status != "ok":
            return SyncResult(skipped=True)
        gmail = gmail_client()
        if gmail is None:
            await _failed(
                session, user, connection, "Gmail isn't set up on this server", auth=False
            )
            return SyncResult(error="not configured")
        try:
            token = refresh_token_of(connection.secret)
        except crypto.Unsealable:
            await _failed(session, user, connection, "the stored grant can't be read", auth=True)
            return SyncResult(error="unreadable")
        mailbox = connection.handle
        since = await last_history_id(session, connection)
        listed: Sequence[Listed] = ()
        catch_up = since is None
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
                threads = await sent_threads(session, user)
                listed = [
                    m
                    for m in await gmail.recent(token, mailbox=mailbox, days=CATCH_UP_DAYS)
                    if m.thread_id in threads
                ]
                out.first = since is None
                out.caught_up = True
        except GmailError as e:
            await _failed(session, user, connection, e.message, auth=e.auth)
            return SyncResult(error=e.message)
        ids = [m.id for m in listed if not {"SENT", "DRAFT"} & set(m.labels)]

        out.seen = len(ids)
        # Plain values for after a rollback, which expires every loaded row.
        user_id = user.id
        complete = True
        for gmail_id in ids:
            if await recorded(session, user_id, gmail_id) or await skipped(
                session, user_id, gmail_id
            ):
                continue
            try:
                fetched = await gmail.fetch(token, mailbox=mailbox, message_id=gmail_id)
            except GmailError as e:
                # Stop here and leave the history id where it was: the next sync reads these
                # changes again, and what's already recorded is skipped.
                await _failed(session, user, connection, e.message, auth=e.auth)
                out.error = e.message
                complete = False
                break
            if fetched is None:
                continue
            try:
                item = read(fetched, mailbox)
                if isinstance(item, Reply):
                    row = await record_reply(session, user, connection, item)
                    if row is not None:
                        out.replies.append(row.id)
                elif isinstance(item, Bounce) and await record_bounce(session, user, item):
                    out.bounces += 1
                await session.commit()
            except Exception as e:
                # One message Parley can't read or record mustn't stop the mailbox: it's set
                # aside with a log row naming it, so it isn't retried on every sync, and the
                # messages after it are still read.
                await session.rollback()
                log.exception("reading Gmail message %s failed; set aside", gmail_id)
                await session.refresh(user)
                await session.refresh(connection)
                await write_log(
                    session,
                    user_id=user_id,
                    actor="worker",
                    verb=SKIPPED,
                    subject=subject("connection", connection_id),
                    data={"gmail_id": gmail_id, "error": f"{type(e).__name__}: {e}"[:500]},
                )
                await session.commit()
                out.set_aside.append(gmail_id)
        if not complete:
            return out
        await write_log(
            session,
            user_id=user_id,
            actor="worker",
            verb=SYNCED,
            subject=subject("connection", connection_id),
            data={
                "history_id": latest,
                "seen": out.seen,
                "replies": len(out.replies),
                "bounces": out.bounces,
                **({"set_aside": out.set_aside} if out.set_aside else {}),
                **({"first": True} if out.first else {}),
                **({"caught_up": True} if out.caught_up else {}),
            },
        )
        await session.commit()
    return out


async def sync(
    connection_id: uuid.UUID, *, sessionmaker: async_sessionmaker[AsyncSession] | None = None
) -> SyncResult:
    """Read one Gmail connection's new mail (see the module docstring)."""
    maker = sessionmaker or get_sessionmaker()
    async with maker() as lock, lock.begin():
        got = await lock.scalar(
            text("select pg_try_advisory_xact_lock(:space, hashtext(:connection))"),
            {"space": MAIL_LOCK_SPACE, "connection": str(connection_id)},
        )
        if not got:
            return SyncResult(skipped=True)
        try:
            return await _sync(maker, connection_id)
        except Exception as e:
            log.exception("syncing Gmail connection %s failed", connection_id)
            return SyncResult(error=f"{type(e).__name__}: {e}")


# --- the worker's view -----------------------------------------------------------------------


def due_query(now: datetime) -> Select[Any]:
    """Gmail connections that are working and haven't been read for `mail_poll_seconds`, the
    longest unread first (a new connection before any), so when more are due than a tick takes,
    each still gets its turn rather than the oldest connections taking every tick."""
    since = now - timedelta(seconds=get_settings().mail_poll_seconds)
    mine = (
        Log.user_id == Connection.user_id,
        Log.verb.in_(POLL_VERBS),
        Log.subject == func.concat("connection:", Connection.id),
    )
    polled = exists().where(*mine, Log.created_at > since)
    last = select(func.max(Log.created_at)).where(*mine).correlate(Connection).scalar_subquery()
    return (
        select(Connection)
        .where(Connection.provider == "gmail", Connection.status == "ok", ~polled)
        .order_by(last.asc().nulls_first(), Connection.created_at)
    )
