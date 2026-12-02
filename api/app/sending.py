"""Sending one approved message (`.docs/data-model.md` sections 2.6 and 4.3).

Sending is two-phase, so an email Gmail has taken is never sent twice:

1. `prepare(session, message_id)` locks the recruiter's `user` row, runs the send checks
   (`app.checks`), verifies the address again when its last check is older than 30 days, and
   moves the message to `sending` with our own Message-ID in `external_id`. Taking the lock
   means two sends can't both pass the daily limit on the same count. Commit after it.
2. `deliver(session, message_id)` calls Gmail and marks the row `sent` with Gmail's id in
   `external_id`. When it finds the message already `sending` from an earlier attempt that died
   before recording the answer, it first searches the Sent folder for our Message-ID, and
   records that send instead of sending again. When that search fails, nothing is sent: the
   message stays `sending` and the caller tries again later.

A message left `sending` is checked again before it's retried: if the person opted out, the
search closed or someone paused, the retry only looks in Sent. Found, it's recorded as sent;
not found, it's cancelled or held like any other message that fails its checks.

A check that fails because of the person cancels the message (`cancelled`), one that fails
because of time leaves it `approved` with `due_at` moved to the next allowed moment, and a
failure the recruiter can fix (the footer, Gmail refusing the message) marks it `failed`. The
reason is in the `message.failed` activity row.

When Google no longer honours the grant, the connection is marked `failed` (it shows in Needs
you with its fix) and the message waits. A LinkedIn message is never sent by Parley: the
recruiter sends it and marks it sent (`mark_sent`).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, crypto, outreach, signals
from app.activity import Actor, record
from app.checks import Check, Context
from app.providers.gmail import GmailError, Sent, gmail_client, refresh_token_of
from app.providers.millionverifier import email_verifier
from app.providers.people import ProviderError
from app.settings import get_settings
from app.stage import set_stage
from app.tables import Candidate, Connection, Message, Person, Search, User

log = logging.getLogger("parley.send")

VERIFY_RETRY = timedelta(minutes=15)
# How long a send waits after Gmail says the account's daily sending limit is reached.
LIMIT_WAIT = timedelta(hours=1)
CANCELS: frozenset[str] = frozenset({"stage", "do_not_contact", "excluded", "address"})
UNRENDERABLE = (
    "Parley couldn't turn it into an email, so nothing went to Gmail. Edit the subject and "
    "message, then approve it again."
)


def retry_after() -> timedelta:
    return timedelta(seconds=get_settings().send_retry_seconds)


Outcome = Literal["ready", "held", "cancelled", "failed", "gone"]


@dataclass(frozen=True)
class Prepared:
    outcome: Outcome
    check: Check | None = None
    # Moved to `sending` by this call: Gmail can't have it yet, so there's nothing to look for.
    fresh: bool = False
    # For a message an earlier attempt left `sending`: the check it now fails, so the retry only
    # looks in Sent and never sends.
    stop: Check | None = None


async def context(session: AsyncSession, message: Message) -> Context | None:
    found = (
        await session.execute(
            select(Candidate, Person, Search, User)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .join(User, User.id == Candidate.user_id)
            .where(Candidate.id == message.candidate_id)
        )
    ).first()
    if found is None:
        return None
    return Context(message, found[0], found[1], found[2], found[3])


async def fail(
    session: AsyncSession, ctx: Context, check: Check, *, actor: Actor = "parley"
) -> None:
    """Stop the message, cancelled or failed depending on the check, and say why."""
    m = ctx.message
    m.status = "cancelled" if check.name in CANCELS else "failed"
    await record(
        session,
        user_id=ctx.user.id,
        actor=actor,
        verb="message.failed",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={
            "message_id": str(m.id),
            "check": check.name,
            "reason": check.reason,
            "status": m.status,
            "label": outreach.label_of(m, ctx.rules.sequence),
        },
    )


async def _lock_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def mark_connection_failed(
    session: AsyncSession, connection: Connection, why: str, *, now: datetime | None = None
) -> None:
    connection.checked_at = now or datetime.now(UTC)
    if connection.status == "failed":
        return
    connection.status = "failed"
    connection.failure = why
    await record(
        session,
        user_id=connection.user_id,
        actor="system",
        verb="connection.failed",
        data={"provider": connection.provider, "why": why},
    )


async def prepare(
    session: AsyncSession,
    message_id: uuid.UUID,
    *,
    now: datetime | None = None,
    early: bool = False,
) -> Prepared:
    """Phase one: check the message and move it to `sending`. Never raises for a send that
    can't go; the outcome says what happened. `early` is Send now (see `checks.send_checks`)."""
    at = now or datetime.now(UTC)
    message = await session.get(Message, message_id)
    if message is None or message.direction != "out":
        return Prepared("gone")
    ctx = await context(session, message)
    if ctx is None:
        return Prepared("gone")
    await _lock_user(session, ctx.user.id)
    await session.refresh(message, with_for_update=True)
    if message.status == "sending":
        return Prepared("ready", stop=checks.standing(ctx) or checks.paused(ctx, at))
    if message.status != "approved":
        return Prepared("gone")

    check, connection = await checks.send_checks(session, ctx, at, early=early)
    if check is not None:
        if check.defers:
            message.due_at = check.retry_at
            return Prepared("held", check)
        await fail(session, ctx, check)
        return Prepared("cancelled" if message.status == "cancelled" else "failed", check)
    if message.channel != "email":
        return Prepared("held", Check("stage", "LinkedIn messages are sent by you."))
    assert connection is not None and ctx.person.email

    verifier = email_verifier()
    if verifier is None and get_settings().environment == "production":
        retry = Check(
            "address",
            "Email verification isn't set up on this server, so Parley won't send yet.",
            at + VERIFY_RETRY,
        )
        message.due_at = retry.retry_at
        return Prepared("held", retry)
    if verifier is not None and outreach.needs_verifying(ctx.person, at):
        try:
            result = await outreach.verify_email(ctx.person, verifier, at)
        except ProviderError as e:
            retry = Check("address", f"Parley couldn't check the address ({e}).", at + VERIFY_RETRY)
            message.due_at = retry.retry_at
            return Prepared("held", retry)
        if result.result == "invalid":
            invalid = Check(
                "address", f"{ctx.person.email} didn't pass verification, so Parley won't use it."
            )
            await fail(session, ctx, invalid)
            return Prepared("cancelled", invalid)

    message.status = "sending"
    message.external_id = outreach.header_id(message.id, connection.handle)
    # The attempt's time, so an attempt Gmail never confirmed counts against this day's limit
    # only (`checks.sends_today`).
    message.due_at = at
    return Prepared("ready", fresh=True)


async def _recorded(
    session: AsyncSession, ctx: Context, connection: Connection, sent: Sent, at: datetime
) -> None:
    m = ctx.message
    m.status = "sent"
    m.sent_at = at
    m.external_id = sent.id
    m.thread_id = sent.thread_id
    ctx.person.last_contacted_at = at
    ctx.person.delete_after = None
    await record(
        session,
        user_id=ctx.user.id,
        actor="parley",
        verb="message.sent",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={
            "message_id": str(m.id),
            "channel": "email",
            "label": outreach.label_of(m, ctx.rules.sequence),
            "to": ctx.person.email,
            "from": connection.handle,
        },
    )
    if ctx.candidate.stage == "approved":
        await set_stage(
            session,
            ctx.candidate,
            "contacted",
            actor="parley",
            why="Sent the intro",
            name=ctx.person.name,
        )


UNCONFIRMABLE = (
    "Parley couldn't check whether Gmail sent this, because Gmail isn't connected any more. "
    "Look in your Sent folder before you approve it again."
)


async def deliver(
    session: AsyncSession,
    message_id: uuid.UUID,
    *,
    now: datetime | None = None,
    fresh: bool = False,
    stop: Check | None = None,
) -> bool:
    """Phase two: hand a `sending` message to Gmail and record the answer. Returns True when
    the message is sent (now, or by an earlier attempt Gmail had already taken).

    Pass what `prepare` returned: `fresh` skips the Sent lookup for a message Gmail can't have
    yet, and `stop` means the message may no longer go, so it's only looked for. A message left
    `sending` means the caller should try again later (Gmail's answer is still unknown)."""
    at = now or datetime.now(UTC)
    message = await session.get(Message, message_id, with_for_update=True)
    if message is None:
        return False
    if message.status == "sent":
        return True
    if message.status != "sending":
        return False
    ctx = await context(session, message)
    gmail = gmail_client()
    connection = await checks.gmail_connection(session, message.user_id)
    if ctx is None or gmail is None or connection is None or not ctx.person.email:
        if fresh:
            message.status = "approved"
            message.due_at = at + checks.GMAIL_RETRY
        elif ctx is not None and connection is None:
            await fail(session, ctx, Check("unconfirmed", UNCONFIRMABLE))
        return False
    try:
        token = refresh_token_of(connection.secret)
    except crypto.Unsealable:
        await mark_connection_failed(session, connection, "The stored grant can't be read.")
        if fresh:
            message.status = "approved"
            message.due_at = at + checks.GMAIL_RETRY
        return False

    if not fresh:
        rfc_id = message.external_id or outreach.header_id(message.id, connection.handle)
        try:
            earlier = await gmail.find_sent(token, mailbox=connection.handle, rfc_id=rfc_id)
        except GmailError as e:
            # Not knowing isn't "not sent": stay `sending` and look again on the retry.
            log.warning("looking for message %s in Sent failed: %s", message.id, e.message)
            return False
        if earlier is not None:
            await _recorded(session, ctx, connection, earlier, at)
            return True
        if stop is not None:
            await _stopped(session, ctx, stop)
            return False

    parent = await outreach.thread_parent(session, message)
    thread_id = parent.thread_id if parent else None
    reply_id = outreach.answer_reply_id(message.key)
    if reply_id is not None:
        reply = await session.get(Message, reply_id)
        if reply is not None and reply.user_id == message.user_id:
            thread_id = reply.thread_id or thread_id
    try:
        raw = outreach.render(
            user=ctx.user,
            rules=ctx.rules,
            sender=connection.handle,
            candidate=ctx.candidate,
            person=ctx.person,
            message=message,
            replying_to=parent,
            at=at,
        ).raw()
    except (ValueError, TypeError, UnicodeError) as e:
        log.warning("rendering message %s failed: %s", message.id, e)
        await fail(session, ctx, Check("content", UNRENDERABLE))
        return False
    try:
        sent = await gmail.send(token, raw, thread_id=thread_id)
    except GmailError as e:
        await _refused(session, ctx, connection, e, at)
        return False
    await _recorded(session, ctx, connection, sent, at)
    return True


async def _stopped(session: AsyncSession, ctx: Context, check: Check) -> None:
    """A message an earlier attempt left `sending`, which Gmail turned out not to have, and
    which may no longer go: cancelled or held like any message failing that check."""
    if check.defers:
        ctx.message.status = "approved"
        ctx.message.due_at = check.retry_at
        return
    await fail(session, ctx, check)


async def _refused(
    session: AsyncSession, ctx: Context, connection: Connection, error: GmailError, at: datetime
) -> None:
    m = ctx.message
    if error.unconfirmed:
        # Gmail may have it: stay `sending`, so the retry searches Sent before sending again.
        return
    m.status = "approved"
    if error.auth:
        await mark_connection_failed(
            session, connection, "Google no longer accepts Parley's access. Reconnect Gmail."
        )
        m.due_at = at + checks.GMAIL_RETRY
    elif error.limit is not None:
        m.due_at = at + (LIMIT_WAIT if error.limit == "daily" else retry_after())
    elif error.transient:
        m.due_at = at + retry_after()
    else:
        await fail(session, ctx, Check("gmail", f"Gmail didn't take it: {error.message}."))


async def send_now(
    session: AsyncSession, message_id: uuid.UUID, *, now: datetime | None = None
) -> Prepared:
    """Both phases, committing between them. For the candidate workflow's send and tests."""
    prepared = await prepare(session, message_id, now=now)
    await session.commit()
    if prepared.outcome != "ready":
        return prepared
    sent = await deliver(session, message_id, now=now, fresh=prepared.fresh, stop=prepared.stop)
    await session.commit()
    await signals.deliver(session)
    if sent:
        return Prepared("ready")
    message = await session.get(Message, message_id)
    status = message.status if message else "gone"
    outcome: Outcome = "failed" if status in ("failed", "cancelled") else "held"
    return Prepared(outcome)


async def mark_sent(
    session: AsyncSession, ctx: Context, *, actor: Actor = "you", now: datetime | None = None
) -> None:
    """The recruiter sent a LinkedIn message themselves."""
    at = now or datetime.now(UTC)
    m = ctx.message
    m.status = "sent"
    m.sent_at = at
    ctx.person.last_contacted_at = at
    ctx.person.delete_after = None
    await record(
        session,
        user_id=ctx.user.id,
        actor=actor,
        verb="message.sent",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={
            "message_id": str(m.id),
            "channel": m.channel,
            "label": outreach.label_of(m, ctx.rules.sequence),
        },
    )
    if ctx.candidate.stage == "approved":
        await set_stage(
            session,
            ctx.candidate,
            "contacted",
            actor=actor,
            why="Sent a LinkedIn note",
            name=ctx.person.name,
        )
