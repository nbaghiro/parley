"""The send job's work on one approved email (plan section 8).

A send is two steps, so an email Gmail has taken is never sent twice:

1. `prepare(session, message)` runs inside the worker's claim, with the message's row locked:
   - The send checks (`app.checks.send_checks`). A check that fails marks the message `failed`
     with the reason (`send.failed`) and posts a notice in the search's conversation; one that
     defers moves `due_at` to when it can go (`send.deferred`).
   - The address is verified again with MillionVerifier when it hasn't been, or when the last
     check is older than 30 days. An invalid result fails the message.
   - When everything passes it writes a `send.started` row (an attempt id) and moves `due_at`
     out by `SEND_LEASE`, then the claim commits. That row is the marker that a send is under
     way.
2. `deliver(message_id, attempt)` runs after the claim has committed, in its own session. It
   locks the message again, checks the marker is still the latest word on it, and asks Gmail to
   send it, in the thread of the last email to the same person for a follow-up. The body gets
   the recruiter's footer and an unsubscribe link (`app.outreach.render`). The moment Gmail
   answers, the message is `sent` with Gmail's ids (`external_id`, `thread_id`) and that is
   committed on its own. The rest (the `message.sent` row, an `approved` candidate moving to
   `contacted`) runs in a second transaction, so if it fails the email still reads as sent.
   The write job then drafts the next step of the sequence.

If the process stops between the marker and Gmail's answer (or the commit after it), the next
look finds `send.started` with no outcome after it. Parley can't know whether Gmail took the
email, so the message is failed for the recruiter to check (`unconfirmed`) rather than sent
again.

When Google no longer honours the grant, the connection is marked `failed`, the message waits,
and a `reconnect_gmail` notice is posted (once, until it's resolved). Connecting Gmail again
resolves the notice and makes the emails that were waiting on Gmail due at once
(`release_held`); changing quiet hours or the daily limit does the same for emails held by
them. A failure worth retrying (a rate limit, or a request that never reached Gmail) waits
`send_retry_seconds`, up to `MAX_ATTEMPTS` tries. A failure that leaves it unclear whether Gmail
took the email (a timeout, a 5xx) is never retried: it's failed as `unconfirmed`, like a send
that stopped mid-way. A quota or rate limit from Gmail (`GmailError.limit`) defers the email
(`gmail_limit`): an hour for the daily limit, `send_retry_seconds` for a rate limit. It doesn't
count as a try and doesn't touch the connection.

An answer to a candidate's reply (M5) is sent the same way, on the reply's Gmail thread and
with `In-Reply-To` naming the candidate's email, so it reads as a reply in their inbox.

Bounces can't be seen here: Gmail accepts the message first and the bounce arrives later as a
delivery-status message in the recruiter's inbox. The mail job (`app.mail`) reads it, adds a
`bounce` block row, moves the candidate to `declined` and fails what's still waiting to them.
"""

import logging
import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import checks, crypto, outreach
from app.agents.write import post_notice
from app.cards import notice
from app.checks import Check
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.providers.gmail import GmailError, Sent, gmail_client, refresh_token_of
from app.providers.millionverifier import email_verifier
from app.providers.people import ProviderError
from app.settings import get_settings
from app.shapes import Brief, Rules
from app.stage import set_stage
from app.tables import Candidate, Connection, Log, Message, Search, User

log = logging.getLogger("parley.send")

VERIFY_RETRY = timedelta(minutes=15)
MAX_ATTEMPTS = 3
# How long a send waits after Gmail says the account's daily sending limit is reached. Google's
# quota is a rolling 24 hours, so it looks again each hour rather than at a fixed time.
LIMIT_WAIT = timedelta(hours=1)
# How long a message that's being sent stays out of the due set. Gmail answers in seconds; this
# only matters when the process stops mid-send, and then the next look fails it for review.
SEND_LEASE = timedelta(minutes=15)
# The first key of the recruiter's send lock (a Postgres advisory lock), so it can't collide
# with another use of advisory locks.
SEND_LOCK_SPACE = 0x5E4D
STARTED = checks.STARTED
ATTEMPT_VERBS = checks.ATTEMPT_VERBS
UNCONFIRMED = (
    "Parley started sending this but didn't hear back from Gmail, so it may have gone. Check "
    "your Gmail Sent folder before you approve it again."
)

UNRENDERABLE = (
    "Parley couldn't turn it into an email, so nothing went to Gmail. Edit the subject and "
    "message, then approve it again."
)


def retry_after() -> timedelta:
    return timedelta(seconds=get_settings().send_retry_seconds)


RECONNECT = (
    "Gmail stopped accepting Parley's access, so approved emails are waiting. Reconnect Gmail "
    "to send them."
)
NOT_CONNECTED = "Gmail isn't connected, so approved emails are waiting. Connect it to send them."


async def _defer(session: AsyncSession, message: Message, check: Check) -> None:
    assert check.retry_at is not None
    message.due_at = check.retry_at
    last = await _latest_word(session, message)
    # A wait that's still for the same reason isn't logged again on every look. It's compared
    # with the latest word on the send, so a deferral after a `send.started` marker is always
    # logged and the marker never stays the latest word (which would read as "may have gone").
    if last is not None and last.verb == "send.deferred" and last.data.get("check") == check.name:
        return
    await write_log(
        session,
        user_id=message.user_id,
        actor="worker",
        verb="send.deferred",
        subject=subject("message", message.id),
        data={
            "check": check.name,
            "reason": check.reason,
            "until": check.retry_at.isoformat(),
            "candidate_id": str(message.candidate_id),
        },
    )


async def _label(session: AsyncSession, message: Message, search: Search) -> str:
    if await outreach.is_answer(session, message.id):
        return "answer"
    info = outreach.step_info(
        Brief.model_validate(search.brief), await outreach.step_of(session, message)
    )
    return (info.label if info else "message").lower()


async def _fail(
    session: AsyncSession,
    message: Message,
    check: Check,
    *,
    user: User,
    candidate: Candidate,
    search: Search,
) -> None:
    message.status = "failed"
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb="send.failed",
        subject=subject("message", message.id),
        data={
            "check": check.name,
            "reason": check.reason,
            "candidate_id": str(candidate.id),
            "search_id": str(search.id),
        },
    )
    label = await _label(session, message, search)
    await post_notice(
        session,
        user,
        search,
        level="warning",
        text=f"Parley didn't send the {label} to {candidate.name}. {check.reason}",
        kind="send_failed",
        actor="worker",
        data={"outbound_id": str(message.id), "candidate_id": str(candidate.id)},
    )


async def _ask_to_reconnect(
    session: AsyncSession, user: User, search: Search, *, connected: bool
) -> None:
    if await notice.open_with_fix(session, user, "reconnect_gmail"):
        return
    await post_notice(
        session,
        user,
        search,
        level="error",
        text=RECONNECT if connected else NOT_CONNECTED,
        kind="gmail_failed" if connected else "gmail_missing",
        fix="reconnect_gmail",
        actor="worker",
    )


async def mark_failed(session: AsyncSession, user: User, connection: Connection, why: str) -> None:
    if connection.status == "failed":
        return
    connection.status = "failed"
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb="connection.failed",
        subject=subject("connection", connection.id),
        data={"provider": connection.provider, "why": why},
    )


async def _attempts(session: AsyncSession, message: Message) -> int:
    found = await session.scalar(
        select(func.count())
        .select_from(Log)
        .where(
            Log.user_id == message.user_id,
            Log.subject == subject("message", message.id),
            Log.verb == "send.retried",
        )
    )
    return int(found or 0)


async def _latest_word(session: AsyncSession, message: Message) -> Log | None:
    """The newest row saying where the message's send stands."""
    return await session.scalar(
        select(Log)
        .where(
            Log.user_id == message.user_id,
            Log.subject == subject("message", message.id),
            Log.verb.in_(ATTEMPT_VERBS),
        )
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )


async def held_by(session: AsyncSession, message: Message) -> str | None:
    """What an approved email is waiting on: the check that deferred it (`quiet_hours`,
    `daily_limit`, `gmail`, `gmail_limit`, `address`, `schedule`), `retry` while Gmail is
    retried, or None."""
    if message.status != "approved":
        return None
    last = await _latest_word(session, message)
    if last is None:
        return None
    if last.verb == "send.deferred":
        return str(last.data.get("check") or "") or None
    if last.verb == "send.retried":
        return "retry"
    return None


async def release_held(
    session: AsyncSession, user_id: uuid.UUID, held: Collection[str], *, now: datetime | None = None
) -> int:
    """Make the recruiter's approved emails that are waiting on one of `held` due now, so the
    worker looks at them again on its next tick (and defers them again if the reason still
    holds). Emails waiting for anything else, such as a follow-up's day, keep their `due_at`.
    Returns how many were brought forward."""
    at = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(Message).where(
                Message.user_id == user_id,
                Message.status == "approved",
                Message.channel == "email",
                Message.due_at > at,
            )
        )
    ).all()
    moved = 0
    for m in rows:
        if await held_by(session, m) in held:
            m.due_at = at
            moved += 1
    return moved


async def _context(
    session: AsyncSession, message: Message
) -> tuple[Candidate, Search, User] | None:
    candidate = await session.get(Candidate, message.candidate_id) if message.candidate_id else None
    search = await session.get(Search, candidate.search_id) if candidate else None
    user = await session.get(User, message.user_id)
    if candidate is None or search is None or user is None:
        return None
    return candidate, search, user


async def _lock_user(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Take the recruiter's send lock for the rest of this transaction; False when another
    transaction holds it. Taking it again in the same transaction succeeds."""
    got = await session.scalar(
        text("select pg_try_advisory_xact_lock(:space, hashtext(:user))"),
        {"space": SEND_LOCK_SPACE, "user": str(user_id)},
    )
    return bool(got)


async def prepare(
    session: AsyncSession, message: Message, *, now: datetime | None = None
) -> uuid.UUID | None:
    """The claim's half of a send: check the message, verify the address if it's due, and mark
    the send as started. Returns the attempt id for `deliver`, or None when the message was
    deferred or failed instead (the reason logged). Never raises for a send that can't go."""
    at = now or datetime.now(UTC)
    found = await _context(session, message)
    if found is None:
        message.status = "failed"
        return None
    candidate, search, user = found

    # One send decision per recruiter at a time, so two workers can't both pass the daily limit
    # or the 90-day check on the same count. The lock lasts until the claim commits, and by then
    # this claim's `send.started` rows are there for the next one to count. When another
    # worker holds it, the message is left as it is (still due) for the next tick; waiting
    # instead could deadlock two workers that claimed two recruiters in opposite orders.
    if not await _lock_user(session, user.id):
        return None

    last = await _latest_word(session, message)
    if last is not None and last.verb == STARTED:
        await _fail(
            session,
            message,
            Check("unconfirmed", UNCONFIRMED),
            user=user,
            candidate=candidate,
            search=search,
        )
        return None

    check, connection = await checks.send_checks(
        session, message=message, candidate=candidate, search=search, user=user, now=at
    )
    if check is not None:
        if check.name == "gmail":
            existing = await checks.gmail_connection(session, user)
            await _ask_to_reconnect(session, user, search, connected=existing is not None)
        if check.defers:
            await _defer(session, message, check)
        else:
            await _fail(session, message, check, user=user, candidate=candidate, search=search)
        return None
    assert connection is not None and candidate.email

    # Verify again before sending when the address hasn't been checked lately.
    checked = await outreach.last_verified_at(session, user.id, candidate)
    verifier = email_verifier()
    if verifier is None and get_settings().environment == "production":
        # Production refuses to start without MillionVerifier (`Settings.production_errors`);
        # this keeps an unverified email from going out if it somehow runs without it anyway.
        await _defer(
            session,
            message,
            Check(
                "address",
                "Email verification isn't set up on this server, so Parley won't send yet.",
                at + VERIFY_RETRY,
            ),
        )
        return None
    if verifier is not None and (checked is None or at - checked > outreach.VERIFY_MAX_AGE):
        try:
            result = await outreach.verify_email(session, user, candidate, verifier, actor="worker")
        except ProviderError as e:
            await _defer(
                session,
                message,
                Check("address", f"Parley couldn't check the address ({e}).", at + VERIFY_RETRY),
            )
            return None
        if result.result == "invalid":
            reason = f"{candidate.email} didn't pass verification, so Parley won't use it."
            await _fail(
                session,
                message,
                Check("address", reason),
                user=user,
                candidate=candidate,
                search=search,
            )
            return None

    if gmail_client() is None:
        await _defer(
            session,
            message,
            Check("gmail", "Gmail sending isn't set up on this server.", at + checks.GMAIL_RETRY),
        )
        return None
    try:
        refresh_token_of(connection.secret)
    except crypto.Unsealable:
        await mark_failed(session, user, connection, "unreadable")
        await _ask_to_reconnect(session, user, search, connected=True)
        await _defer(
            session,
            message,
            Check("gmail", "Gmail needs reconnecting in Settings.", at + checks.GMAIL_RETRY),
        )
        return None

    attempt = uuid.uuid4()
    message.due_at = at + SEND_LEASE
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb=STARTED,
        subject=subject("message", message.id),
        data={"attempt": str(attempt), "candidate_id": str(candidate.id)},
    )
    return attempt


async def _gmail_refused(
    session: AsyncSession,
    message: Message,
    error: GmailError,
    *,
    user: User,
    candidate: Candidate,
    search: Search,
    connection: Connection,
    at: datetime,
) -> None:
    if error.auth:
        await mark_failed(session, user, connection, error.message)
        await _ask_to_reconnect(session, user, search, connected=True)
        await _defer(
            session,
            message,
            Check(
                "gmail",
                "Gmail needs reconnecting in Settings before this can send.",
                at + checks.GMAIL_RETRY,
            ),
        )
    elif error.unconfirmed:
        # Gmail may have taken it, so it's never tried again: the recruiter checks Sent.
        await _fail(
            session,
            message,
            Check("unconfirmed", UNCONFIRMED),
            user=user,
            candidate=candidate,
            search=search,
        )
    elif error.limit is not None:
        # A quota or rate limit on the recruiter's Gmail. Reconnecting can't help and the email
        # did nothing wrong, so it waits (without using up its tries) rather than failing.
        wait = LIMIT_WAIT if error.limit == "daily" else retry_after()
        await _defer(
            session,
            message,
            Check("gmail_limit", f"{error.message}, so Parley will try again later.", at + wait),
        )
    elif error.transient and await _attempts(session, message) + 1 < MAX_ATTEMPTS:
        message.due_at = at + retry_after()
        await write_log(
            session,
            user_id=user.id,
            actor="worker",
            verb="send.retried",
            subject=subject("message", message.id),
            data={"error": error.message, "candidate_id": str(candidate.id)},
        )
    else:
        await _fail(
            session,
            message,
            Check("gmail", f"Gmail didn't take it: {error.message}."),
            user=user,
            candidate=candidate,
            search=search,
        )


async def _record_sent(session: AsyncSession, message_id: uuid.UUID) -> None:
    """The bookkeeping after a send: the `message.sent` row and the candidate's stage."""
    message = await session.get(Message, message_id)
    if message is None or message.status != "sent":
        return
    found = await _context(session, message)
    if found is None:
        return
    candidate, search, user = found
    connection = await checks.gmail_connection(session, user)
    marker = await outreach.answer_marker(session, message.id)
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb="message.sent",
        subject=subject("message", message.id),
        data={
            "candidate_id": str(candidate.id),
            "search_id": str(search.id),
            "channel": "email",
            "to": candidate.email,
            "from": connection.handle if connection else None,
            "step": None if marker else await outreach.step_of(session, message),
            **({"reply_id": marker.data.get("reply_id")} if marker else {}),
        },
    )
    if candidate.stage == "approved":
        await set_stage(session, candidate, "contacted", actor="worker", why="Sent the intro")


async def _answering(session: AsyncSession, message: Message) -> tuple[Message, str | None] | None:
    """For an answer: the candidate's reply it answers, and that email's Message-ID (from the
    `reply.received` row the mail job wrote), so the answer threads under it."""
    marker = await outreach.answer_marker(session, message.id)
    raw = marker.data.get("reply_id") if marker else None
    if not raw:
        return None
    try:
        reply_id = uuid.UUID(str(raw))
    except ValueError:
        return None
    reply = await session.get(Message, reply_id)
    if reply is None or reply.user_id != message.user_id:
        return None
    received = await session.scalar(
        select(Log)
        .where(
            Log.user_id == message.user_id,
            Log.verb == "reply.received",
            Log.subject == subject("message", reply.id),
        )
        .limit(1)
    )
    rfc_id = received.data.get("rfc_id") if received else None
    return reply, str(rfc_id) if rfc_id else None


async def deliver(
    message_id: uuid.UUID,
    attempt: uuid.UUID,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    now: datetime | None = None,
) -> bool:
    """The second half of a send, after the claim committed: hand the email to Gmail and record
    the answer straight away. Returns True when Gmail took it."""
    maker = sessionmaker or get_sessionmaker()
    async with maker() as session:
        sent: Sent | None = None
        async with session.begin():
            message = await session.get(Message, message_id, with_for_update=True)
            if message is None or message.status != "approved":
                return False
            last = await _latest_word(session, message)
            if last is None or last.verb != STARTED or last.data.get("attempt") != str(attempt):
                return False
            found = await _context(session, message)
            if found is None:
                message.status = "failed"
                return False
            candidate, search, user = found
            gmail = gmail_client()
            connection = await checks.gmail_connection(session, user)
            if (
                gmail is None
                or connection is None
                or connection.status != "ok"
                or not candidate.email
            ):
                # Changed since the claim: hand it back to the next tick, where the send checks
                # say what's wrong. Nothing went to Gmail.
                message.due_at = datetime.now(UTC)
                await write_log(
                    session,
                    user_id=user.id,
                    actor="worker",
                    verb="send.released",
                    subject=subject("message", message.id),
                    data={"attempt": str(attempt), "candidate_id": str(candidate.id)},
                )
                return False
            at = now or datetime.now(UTC)
            parent = await outreach.thread_parent(session, message)
            thread_id = parent.thread_id if parent else None
            in_reply_to = None
            answering = await _answering(session, message)
            if answering is not None:
                reply, in_reply_to = answering
                thread_id = reply.thread_id or thread_id
            try:
                raw = outreach.render(
                    user=user,
                    rules=Rules.model_validate(user.rules),
                    sender=connection.handle,
                    candidate=candidate,
                    message=message,
                    replying_to=parent,
                    at=at,
                    in_reply_to=in_reply_to,
                ).raw()
            except (ValueError, TypeError, UnicodeError) as e:
                # Nothing reached Gmail. Failing it here, in this transaction, means the
                # `send.started` marker isn't left as the latest word (which would read as a
                # send that may have gone).
                log.warning("rendering message %s failed: %s", message.id, e)
                await _fail(
                    session,
                    message,
                    Check("content", UNRENDERABLE),
                    user=user,
                    candidate=candidate,
                    search=search,
                )
                return False
            try:
                sent = await gmail.send(
                    refresh_token_of(connection.secret), raw, thread_id=thread_id
                )
            except (GmailError, crypto.Unsealable) as e:
                error = (
                    e
                    if isinstance(e, GmailError)
                    else GmailError("the stored grant can't be read", status=401, auth=True)
                )
                await _gmail_refused(
                    session,
                    message,
                    error,
                    user=user,
                    candidate=candidate,
                    search=search,
                    connection=connection,
                    at=at,
                )
                return False
            # Gmail has it: record that before anything else can go wrong.
            message.status = "sent"
            message.sent_at = at
            message.external_id = sent.id
            message.thread_id = sent.thread_id
        try:
            async with session.begin():
                await _record_sent(session, message_id)
        except Exception:
            log.exception("recording a sent email failed; it stays sent")
        return True
