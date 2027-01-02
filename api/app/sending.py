"""Sending one approved message (`.docs/data-model.md` sections 2.6 and 4.3).

Sending is two-phase, so an email Gmail has taken is never sent twice:

1. `prepare(session, message_id)` locks the recruiter's `user` row, runs the send checks
   (`app.checks`), chooses the address, and moves the message to `sending`. The address is the
   first verified one of the person's, personal before work (`app.addresses`); each that
   hasn't been checked, or was checked more than 30 days ago, is verified on the way, and a
   risky one is used only when none is verified. Once the conversation has an address, only
   that one is used. The chosen address is kept on the message (`address`), and `external_id`
   then holds our own Message-ID and the address of the mailbox sending it (`attempt_id`).
   Taking the lock means two sends can't both pass the daily limit on the same count. Commit
   after it. Each check spends one of the search's provider credits; when they're spent the
   message waits and the recruiter is asked to raise them, so nothing goes unchecked. An
   opt-out confirmation and a closing note go to someone Parley has already written to, so
   they skip that check and never wait on credits.
2. `deliver(session, message_id)` calls Gmail and marks the row `sent` with Gmail's id in
   `external_id`.

An attempt whose answer was lost (it died before recording the answer, or Gmail didn't answer)
leaves the message `sending`. The retry never sends it again: it searches the Sent folder of the
mailbox that made the attempt for our Message-ID, and records the send it finds. Gmail's search
can lag behind a send, so one miss isn't trusted: Parley looks again at least `LOOK_AGAIN` later,
and only when that misses too is the message failed (`unconfirmed`) for the recruiter to check
their Sent folder. When the search itself fails, the message stays `sending` and the caller
tries again later, and once the looks have failed for `STOP_LOOKING` the message is failed
(`unconfirmed`) the same way. When the mailbox that made the attempt isn't connected any more
(Gmail was removed, or reconnected to another address), Parley can't look, and the message fails
the same way.

A message left `sending` is checked again before it's retried: if the person opted out or the
search closed, a miss cancels it (or fails it) at once, since it may no longer go anyway.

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

from app import addresses, candidates, checks, crypto, outreach, signals
from app.activity import record
from app.agents import credits
from app.checks import Check, Context
from app.people import engaged
from app.providers.gmail import Gmail, GmailError, Sent, gmail_client, refresh_token_of
from app.providers.millionverifier import EmailVerifier, email_verifier
from app.providers.people import ProviderError
from app.settings import get_settings
from app.shapes import NextStep
from app.stage import set_stage
from app.tables import (
    Activity,
    Actor,
    Candidate,
    Connection,
    Message,
    Person,
    PersonEmail,
    Search,
    User,
)

log = logging.getLogger("parley.send")

VERIFY_RETRY = timedelta(minutes=15)
# After a lost answer, how long Parley waits between two looks in Sent before it gives up.
LOOK_AGAIN = timedelta(minutes=3)
# A look in Sent that found nothing. It has no wording, so the Activity screen doesn't show it.
NOT_IN_SENT = "message.not_in_sent"
# How long a send waits, at least, after Gmail says the mailbox's sending limit is reached, and
# after Parley's project runs out of its daily Gmail API quota.
LIMIT_WAIT = timedelta(hours=1)
# The longest a mailbox's sending limit holds its email before Gmail is asked again: inside
# the window `checks.gmail_limited_until` reads, so the card still explains the hold.
LONGEST_LIMIT_HOLD = checks.GMAIL_LIMIT_WINDOW - timedelta(hours=1)
CANCELS: frozenset[str] = frozenset({"stage", "do_not_contact", "excluded", "elsewhere", "address"})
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
    return await checks.context(session, message, found[0], found[1], found[2], found[3])


async def due(session: AsyncSession, ctx: Context, now: datetime) -> datetime:
    """When an approved email goes: its step's time, or later when quiet hours or the day's
    limit already hold it, so the card, the person's next step and the workflow's wait agree.
    A pause isn't a time: resuming sends at once."""
    number = outreach.step_number(ctx.message.key)
    info = outreach.step_info(ctx.rules.sequence, number) if number is not None else None
    at = await outreach.due_for(session, ctx.candidate.id, info, now) if info else now
    check, _ = await checks.send_checks(session, ctx, now)
    if check is not None and check.name in TIMED and check.retry_at is not None:
        return max(at, check.retry_at)
    return at


# The send checks that hold an email until a time that's known now.
TIMED = ("quiet_hours", "daily_limit")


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
    # FOR NO KEY UPDATE, so rows that only point at the user can still be written meanwhile.
    await session.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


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
        if check.name == "elsewhere":
            await candidates.set_aside(session, ctx.candidate, ctx.person, why=check.reason)
        return Prepared("cancelled" if check.name in CANCELS else "failed", check)
    if message.channel != "email":
        return Prepared("held", Check("stage", "LinkedIn messages are sent by you."))
    assert connection is not None
    assert ctx.address is not None

    verifier = email_verifier()
    if verifier is None and get_settings().environment == "production":
        retry = Check(
            "address",
            "Email verification isn't set up on this server, so Parley won't send yet.",
            at + VERIFY_RETRY,
        )
        message.due_at = retry.retry_at
        return Prepared("held", retry)
    address: PersonEmail | None = ctx.address
    if verifier is not None and not outreach.is_final_note(message):
        address, wait = await _verified(session, ctx, verifier, at)
        if wait is not None:
            message.due_at = wait.retry_at
            return Prepared("held", wait)
    if address is None:
        invalid = checks.no_address(ctx.person)
        await fail(session, ctx, invalid)
        return Prepared("cancelled", invalid)

    message.status = "sending"
    message.address = address.email
    message.external_id = attempt_id(message.id, connection.handle)
    # The attempt's time, so an attempt Gmail never confirmed counts against this day's limit
    # only (`checks.sends_today`).
    message.due_at = at
    return Prepared("ready", fresh=True)


async def _verified(
    session: AsyncSession, ctx: Context, verifier: EmailVerifier, at: datetime
) -> tuple[PersonEmail | None, Check | None]:
    """The address to send to, verifying in order (`app.addresses.choices`) until one is
    verified; a risky one when none is. A check to wait on when an address can't be checked
    now (the credits are spent, or the verifier failed)."""
    risky: PersonEmail | None = None
    for row in await addresses.choices(session, ctx.candidate.id, ctx.person):
        if row.status == "invalid":
            continue
        if addresses.needs_verifying(row, at):
            if await credits.left(session, ctx.user, ctx.search) <= 0:
                await credits.ask_to_raise(session, ctx.user, ctx.search)
                return None, Check(
                    "address",
                    f"{ctx.search.title} has used its provider credits, so Parley can't check "
                    f"{row.email} before sending. Raise the allowance to send it.",
                    at + VERIFY_RETRY,
                )
            try:
                result = await outreach.verify_email(row, verifier, at)
            except ProviderError as e:
                return None, Check(
                    "address", f"Parley couldn't check the address ({e}).", at + VERIFY_RETRY
                )
            await credits.charge_check(session, ctx.user, ctx.search, ctx.candidate, result.result)
        if row.status == "verified":
            return row, None
        if row.status == "risky" and risky is None:
            risky = row
    return risky, None


def _thread_in(m: Message | None, mailbox: str) -> str | None:
    """The Gmail thread `m` is on, when it's a thread of `mailbox`: Gmail's thread ids belong to
    one mailbox, so after the recruiter reconnected as another address the email starts a new
    thread (its References still name the earlier emails)."""
    if m is None or not m.thread_id:
        return None
    if m.mailbox is not None and m.mailbox.lower() != mailbox.lower():
        return None
    return m.thread_id


def attempt_id(message_id: uuid.UUID, mailbox: str) -> str:
    """What a `sending` message keeps in `external_id`: our Message-ID and the mailbox sending
    it, so a retry looks in the Sent folder that has it."""
    return f"{outreach.header_id(message_id, mailbox)} {mailbox}"


def _attempt_of(external_id: str | None) -> tuple[str | None, str | None]:
    """The Message-ID and mailbox of an attempt. Rows written by older code hold the Message-ID
    alone."""
    rfc_id, _, mailbox = (external_id or "").partition(" ")
    return rfc_id or None, mailbox or None


async def _recorded(
    session: AsyncSession, ctx: Context, connection: Connection, sent: Sent, at: datetime
) -> None:
    ctx.message.external_id = sent.id
    await _record_sent(session, ctx, at=at, thread_id=sent.thread_id, sender=connection.handle)


async def proven_sent(
    session: AsyncSession, message_id: uuid.UUID, *, thread_id: str | None = None
) -> bool:
    """Something came back for an email still `sending` (a reply or a bounce naming it), so
    Gmail took it even though its answer was lost: it's recorded as sent at the attempt's time,
    on the reply's thread when there is one. The retry then finds it sent and never sends it
    again, and the person's reply or bounce doesn't leave it cancelled. True when it changed."""
    m = await session.get(Message, message_id)
    if m is None:
        return False
    await session.refresh(m, with_for_update=True)
    if m.status != "sending" or m.direction != "out":
        return False
    ctx = await context(session, m)
    if ctx is None:
        return False
    _, mailbox = _attempt_of(m.external_id)
    await _record_sent(
        session, ctx, at=m.due_at or datetime.now(UTC), thread_id=thread_id, sender=mailbox
    )
    return True


async def _record_sent(
    session: AsyncSession,
    ctx: Context,
    *,
    at: datetime,
    thread_id: str | None,
    sender: str | None,
) -> None:
    m = ctx.message
    m.status = "sent"
    m.sent_at = at
    if thread_id:
        m.thread_id = thread_id
    if sender:
        m.mailbox = sender
    ctx.person.last_contacted_at = at
    engaged(ctx.person)
    step = ctx.candidate.next_step
    if step is not None and step.message_id == str(m.id):
        ctx.candidate.next_step = NextStep(kind="none")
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
            "to": m.address,
            "from": sender,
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
NOT_FOUND = (
    "Gmail didn't confirm this email, and Parley couldn't find it in your Sent folder. Look "
    "there before you approve it again, so it doesn't go twice."
)


UNCHECKED = (
    "Gmail didn't confirm this email, and Parley couldn't reach Gmail to look for it in your "
    "Sent folder. Look there before you approve it again, so it doesn't go twice."
)
# How long looks in Sent may keep failing before Parley stops and asks the recruiter.
STOP_LOOKING = timedelta(hours=1)


def moved(mailbox: str) -> str:
    return (
        f"Parley couldn't check whether Gmail sent this, because it was sent from {mailbox}, "
        "which isn't connected any more. Look in that mailbox's Sent folder before you approve "
        "it again."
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

    Pass what `prepare` returned: `fresh` means this call made the attempt, so it sends;
    otherwise an earlier attempt's answer was lost and the message is only looked for in Sent
    (see the module docstring). `stop` is a check the message now fails. A message left
    `sending` means the caller should try again later (Gmail's answer is still unknown)."""
    at = now or datetime.now(UTC)
    message = await session.get(Message, message_id)
    if message is None:
        return False
    # The person's row before the message's, the order every action on a person takes, so a
    # Discard pressed during the Gmail call waits for it rather than deadlocking with it.
    await candidates.lock(session, [message.candidate_id])
    await session.refresh(message, with_for_update=True)
    if message.status == "sent":
        return True
    if message.status != "sending":
        return False
    ctx = await context(session, message)
    gmail = gmail_client()
    connection = await checks.gmail_connection(session, message.user_id)
    if ctx is None or gmail is None or connection is None or ctx.address is None:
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
        return await _settle(session, ctx, gmail, token, connection, at, stop)

    parent = await outreach.thread_parent(session, message)
    thread_id = _thread_in(parent, connection.handle)
    reply_id = outreach.answer_reply_id(message.key)
    in_reply_to: str | None = None
    if reply_id is not None:
        reply = await session.get(Message, reply_id)
        if reply is not None and reply.user_id == message.user_id:
            thread_id = _thread_in(reply, connection.handle) or thread_id
            in_reply_to = reply.rfc_id
    try:
        raw = outreach.render(
            user=ctx.user,
            rules=ctx.rules,
            sender=connection.handle,
            candidate=ctx.candidate,
            person=ctx.person,
            address=ctx.address.email,
            message=message,
            replying_to=parent,
            at=at,
            in_reply_to=in_reply_to,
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


async def _settle(
    session: AsyncSession,
    ctx: Context,
    gmail: Gmail,
    token: str,
    connection: Connection,
    at: datetime,
    stop: Check | None,
) -> bool:
    """An earlier attempt's answer was lost: look for it in the Sent folder of the mailbox that
    made it, and never send it again."""
    m = ctx.message
    rfc_id, mailbox = _attempt_of(m.external_id)
    if mailbox is not None and mailbox.lower() != connection.handle.lower():
        await fail(session, ctx, Check("unconfirmed", moved(mailbox)))
        return False
    try:
        earlier = await gmail.find_sent(
            token,
            mailbox=connection.handle,
            rfc_id=rfc_id or outreach.header_id(m.id, connection.handle),
        )
    except GmailError as e:
        # Not knowing isn't "not sent": stay `sending` and look again on the retry, until the
        # looks have failed for long enough that the recruiter should check Sent themselves.
        log.warning("looking for message %s in Sent failed: %s", m.id, e.message)
        if m.due_at is not None and at - m.due_at >= STOP_LOOKING:
            await fail(session, ctx, Check("unconfirmed", UNCHECKED))
        return False
    if earlier is not None:
        await _recorded(session, ctx, connection, earlier, m.due_at or at)
        return True
    if stop is not None and not stop.defers:
        await fail(session, ctx, stop)
        return False
    if await _missed_before(session, ctx, at):
        await fail(session, ctx, Check("unconfirmed", NOT_FOUND))
    return False


async def _missed_before(session: AsyncSession, ctx: Context, at: datetime) -> bool:
    """True when an earlier look in Sent for this attempt missed at least `LOOK_AGAIN` ago.
    Otherwise this miss is noted, and the caller looks again later."""
    m = ctx.message
    attempt = m.due_at.isoformat() if m.due_at else ""
    looked = await session.scalars(
        select(Activity.data["at"].astext).where(
            Activity.user_id == ctx.user.id,
            Activity.verb == NOT_IN_SENT,
            Activity.data["message_id"].astext == str(m.id),
            Activity.data["attempt"].astext == attempt,
        )
    )
    times = [datetime.fromisoformat(t) for t in looked.all() if t]
    if times:
        return at - min(times) >= LOOK_AGAIN
    await record(
        session,
        user_id=ctx.user.id,
        actor="system",
        verb=NOT_IN_SENT,
        data={"message_id": str(m.id), "attempt": attempt, "at": at.isoformat()},
    )
    return False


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
    elif error.operator:
        # Parley's OAuth client was refused (logged as an error where it was read): every
        # grant is still good, so nobody is asked to reconnect and the send waits for the fix.
        m.due_at = at + checks.GMAIL_RETRY
    elif error.limit == "mailbox":
        # The mailbox reached Gmail's sending limit, which can hold for hours: this email and
        # the rest wait until the time Gmail gave (at least `LIMIT_WAIT`), and the card says
        # Gmail's limit holds them (`checks.limits`). The card reads the hold back only from
        # the last `GMAIL_LIMIT_WINDOW` of activity, so a time further off than that (a
        # suspended mailbox, or a date misread) is brought inside it: the hold then lasts as
        # long as the card's explanation, and the next attempt asks Gmail again.
        until = max(at + LIMIT_WAIT, error.retry_at or at)
        longest = at + LONGEST_LIMIT_HOLD
        if until > longest:
            log.warning(
                "gmail gave a sending-limit retry time %s, holding until %s instead",
                until.isoformat(),
                longest.isoformat(),
            )
            until = longest
        m.due_at = until
        await record(
            session,
            user_id=ctx.user.id,
            actor="system",
            verb=checks.GMAIL_LIMITED,
            data={"until": until.isoformat(), "message_id": str(m.id)},
        )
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
    engaged(ctx.person)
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
            why="Sent a LinkedIn InMail" if outreach.is_inmail(m) else "Sent a LinkedIn note",
            name=ctx.person.name,
        )
