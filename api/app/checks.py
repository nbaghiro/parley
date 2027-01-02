"""The send checks (`.docs/data-model.md` section 4.3).

A message goes only when all of these hold, checked in this order:

1. `stage`: the message is approved, the search isn't closed, the candidate's stage still
   allows it (`approved` or `contacted` for a sequence step; also `replied` and `interested`
   for an answer to their reply), and a sequence step is still in the sequence.
2. `paused`: the recruiter, the search and the candidate are not paused.
3. `do_not_contact`: the person isn't on the never-contact list. The short note confirming an
   opt-out is the one exception: it skips the stage, never-contact and exclusion checks.
4. `excluded`: their company and the domains of their addresses aren't in the account's
   exclusions. Then `elsewhere`: no other search is writing to them or wrote to them in the
   last 90 days (`app.people.elsewhere`). Only a sequence step from a search that hasn't
   written to them yet is held to it, and `sending.prepare` runs it under the recruiter's lock,
   so of two searches sending an intro at once only the first goes.
5. `address` and `footer` (email): there's an address to use (`app.addresses`: the one the
   conversation is on, else the first, personal before work, that didn't fail verification),
   and the footer has the postal address CAN-SPAM requires.
6. `schedule`: a follow-up waits for its day in the sequence.
7. `daily_limit`: the mailbox is under its daily limit (sends today in the recruiter's time
   zone, counting those under way), and Gmail hasn't said the mailbox reached its own sending
   limit (a `GMAIL_LIMITED` row whose time hasn't come).
8. `quiet_hours`: it's outside quiet hours.
9. `gmail`: the recruiter's Gmail is connected and working.

A check that fails because of the stage or the person (1, 3 to 5) cancels the message:
sending later wouldn't change the answer. One that fails because of time (2, 6 to 9) defers
it: `retry_at` says when to look again. Each `reason` is written for the recruiter and shown
on the draft card.

`problem` runs the checks that don't depend on the time, for the draft card, so it can say why
a draft can't go before it's approved.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, outreach
from app.activity import day_start
from app.people import elsewhere, excluded
from app.shapes import Rules, effective_rules
from app.stage import IN_CONVERSATION
from app.status import clock_label, first_name, when
from app.tables import (
    Activity,
    Candidate,
    Connection,
    Message,
    Person,
    PersonEmail,
    Search,
    Stage,
    User,
)

CheckName = Literal[
    "stage",
    "paused",
    "do_not_contact",
    "excluded",
    "elsewhere",
    "address",
    "footer",
    "schedule",
    "daily_limit",
    "quiet_hours",
    "gmail",
    "unconfirmed",
    "content",
]
SENDABLE_STAGES: frozenset[Stage] = frozenset({"approved", "contacted"})
# Where a candidate can be for an answer to their reply to go.
ANSWERABLE_STAGES: frozenset[Stage] = frozenset(IN_CONVERSATION)
# How long a held send waits before it's looked at again.
GMAIL_RETRY = timedelta(minutes=10)
PAUSE_RETRY = timedelta(minutes=10)
# Gmail refused a send because the mailbox reached its sending limit (`app.sending`); `until`
# is when sending may start again. It has no wording, so the Activity screen doesn't show it.
GMAIL_LIMITED = "gmail.limited"
# How far back a `GMAIL_LIMITED` row is looked for. Gmail's sending limit is a rolling 24 hours,
# so no hold reaches further, and the bound keeps the lookup to a few days of the recruiter's
# activity (ix_activity_user_id_created_at) when there's none.
GMAIL_LIMIT_WINDOW = timedelta(days=2)

STAGE_WORDS: dict[Stage, str] = {
    "new": "waiting for a decision",
    "skipped": "skipped",
    "replied": "in conversation with you",
    "interested": "interested and talking with you",
    "declined": "declined",
    "bounced": "unreachable at every address",
    "handed_off": "handed to you",
}


@dataclass(frozen=True)
class Check:
    name: CheckName
    reason: str
    # Set when the message should wait and be checked again then, rather than be cancelled.
    retry_at: datetime | None = None

    @property
    def defers(self) -> bool:
        return self.retry_at is not None


def quiet_until(rules: Rules, now: datetime) -> datetime | None:
    """When quiet hours end, if `now` is inside them; None when it isn't."""
    q = rules.quiet_hours
    if q.from_ == q.to:
        return None
    zone = ZoneInfo(q.tz)
    local = now.astimezone(zone)
    start = clock.fromisoformat(q.from_)
    end = clock.fromisoformat(q.to)
    t = local.time()
    today = local.date()
    if start < end:
        inside = start <= t < end
        end_day = today
    else:  # overnight, such as 19:00 to 08:00
        inside = t >= start or t < end
        end_day = today if t < end else today + timedelta(days=1)
    if not inside:
        return None
    # On the night the clocks go back the end can happen twice: the first time still ahead of
    # `now` is when quiet hours end. On the night they go forward it may not happen at all:
    # neither reading turns back into the same wall-clock time, and the later one is used.
    naive = datetime.combine(end_day, end)
    readings = [naive.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)]
    real = [r for r in readings if r.astimezone(zone).replace(tzinfo=None) == naive and r > now]
    return min(real) if real else max(readings)


def next_day(tz: str, now: datetime) -> datetime:
    """Midnight tomorrow in `tz`."""
    zone = ZoneInfo(tz)
    local = now.astimezone(zone)
    return datetime.combine(local.date() + timedelta(days=1), clock(0), tzinfo=zone).astimezone(UTC)


def _after_quiet_hours(rules: Rules, at: datetime) -> datetime:
    """`at`, or when quiet hours end if `at` falls inside them."""
    return quiet_until(rules, at) or at


async def sends_today(session: AsyncSession, user_id: uuid.UUID, tz: str, now: datetime) -> int:
    """Emails sent today in the recruiter's time zone, and those being sent right now.
    LinkedIn notes are sent by hand and don't count."""
    found = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.user_id == user_id,
            Message.channel == "email",
            Message.direction == "out",
            or_(
                (Message.status == "sent") & (Message.sent_at >= day_start(tz, now)),
                # `prepare` stamps due_at with the attempt's time.
                (Message.status == "sending") & (Message.due_at >= day_start(tz, now)),
            ),
        )
    )
    return int(found or 0)


async def gmail_connection(session: AsyncSession, user_id: uuid.UUID) -> Connection | None:
    return await session.scalar(
        select(Connection).where(Connection.user_id == user_id, Connection.provider == "gmail")
    )


async def follow_up_day(session: AsyncSession, message: Message, rules: Rules) -> datetime | None:
    """When a follow-up's step comes due (the intro's send time plus the step's day); None for
    the intro, an answer or a step the sequence doesn't have."""
    number = outreach.step_number(message.key)
    if number is None or number == 0:
        return None
    info = outreach.step_info(rules.sequence, number)
    first = await outreach.first_sent_at(session, message.candidate_id)
    if info is None or first is None:
        return None
    return first + outreach.sequence_day(info.day)


@dataclass(frozen=True)
class Context:
    message: Message
    candidate: Candidate
    person: Person
    search: Search
    user: User
    # The address an email goes to: the one its send started with, else the one Parley would
    # use next (`addresses.next_for`). None when there's none to use.
    address: PersonEmail | None

    @property
    def rules(self) -> Rules:
        return effective_rules(self.user.rules, self.search.rules)


async def context(
    session: AsyncSession,
    message: Message,
    candidate: Candidate,
    person: Person,
    search: Search,
    user: User,
    now: datetime | None = None,
) -> Context:
    if message.address is not None:
        address = addresses.find(person, message.address)
    else:
        address = await addresses.next_for(session, candidate.id, person, now or datetime.now(UTC))
    return Context(message, candidate, person, search, user, address)


def no_address(person: Person) -> Check:
    """Why there's no address to email the person at."""
    failed = next((r for r in addresses.ordered(person.emails) if r.status == "invalid"), None)
    if failed is not None:
        return Check("address", f"{failed.email} didn't pass verification, so Parley won't use it.")
    return Check("address", f"There's no email address for {first_name(person.name)} yet.")


def paused(ctx: Context, now: datetime) -> Check | None:
    if ctx.user.plan_ended(now):
        return Check(
            "paused",
            "Your trial or plan has ended, so nothing is sent. Choose a plan in Settings.",
            now + PAUSE_RETRY,
        )
    if ctx.user.paused_at is not None:
        return Check("paused", "You paused everything, so nothing is sent.", now + PAUSE_RETRY)
    if ctx.search.status == "paused":
        return Check("paused", "This search is paused.", now + PAUSE_RETRY)
    if ctx.candidate.paused_at is not None:
        return Check("paused", f"You paused {first_name(ctx.person.name)}.", now + PAUSE_RETRY)
    return None


def standing(ctx: Context) -> Check | None:
    """The checks that don't change with the time: stage, the never-contact rules, the address
    and the footer."""
    m, c, p, s = ctx.message, ctx.candidate, ctx.person, ctx.search
    if outreach.is_confirmation(m):
        # Confirming an opt-out goes to someone who just asked to be left alone, whatever the
        # search or their stage: it's the one message the never-contact list allows.
        return _address(ctx)
    if outreach.is_closing(m):
        # The closing note goes after the search closed, to people still in conversation.
        allowed = ANSWERABLE_STAGES
    elif s.status == "closed":
        return Check("stage", "This search is closed, so nothing more is sent from it.")
    else:
        allowed = ANSWERABLE_STAGES if outreach.is_answer(m) else SENDABLE_STAGES
    if c.stage not in allowed:
        words = STAGE_WORDS.get(c.stage, c.stage)
        return Check("stage", f"{p.name} is {words}, so this can't be sent.")
    number = outreach.step_number(m.key)
    if number is not None and outreach.step_info(ctx.rules.sequence, number) is None:
        return Check("stage", "This step was taken out of the sequence, so it won't be sent.")
    if p.do_not_contact is not None:
        return Check("do_not_contact", f"{p.name} is on your never-contact list.")
    why = excluded(ctx.rules, p)
    if why is not None:
        return Check("excluded", why)
    return _address(ctx)


async def another_search(session: AsyncSession, ctx: Context, now: datetime) -> Check | None:
    """Another search has the person (`app.people.elsewhere`). A step of a sequence this
    search hasn't started with them is held to it; answers and final notes aren't."""
    if outreach.step_number(ctx.message.key) is None:
        return None
    held = await elsewhere(session, ctx.candidate, now=now)
    if held is None:
        return None
    return Check("elsewhere", held.note(ctx.person.name, ctx.rules.quiet_hours.tz))


def _address(ctx: Context) -> Check | None:
    m, rules = ctx.message, ctx.rules
    if m.channel == "email":
        if ctx.address is None or ctx.address.status == "invalid":
            return no_address(ctx.person)
        if not rules.footer.address.strip():
            return Check(
                "footer",
                "Add your postal address to the email footer in Settings. Every email needs one.",
            )
    return None


def _gmail_check(connection: Connection | None, now: datetime) -> Check | None:
    if connection is None:
        return Check("gmail", "Connect Gmail in Settings to send this.", now + GMAIL_RETRY)
    if connection.status != "ok":
        return Check(
            "gmail", "Gmail needs reconnecting in Settings before this can send.", now + GMAIL_RETRY
        )
    return None


async def gmail_limited_until(
    session: AsyncSession, user_id: uuid.UUID, now: datetime
) -> datetime | None:
    """When Gmail will take sends again, if it said this mailbox reached its sending limit in
    the last `GMAIL_LIMIT_WINDOW` and that time hasn't come."""
    until = await session.scalar(
        select(Activity.data["until"].astext)
        .where(
            Activity.user_id == user_id,
            Activity.created_at > now - GMAIL_LIMIT_WINDOW,
            Activity.verb == GMAIL_LIMITED,
        )
        .order_by(Activity.created_at.desc())
        .limit(1)
    )
    if not until:
        return None
    at = datetime.fromisoformat(until)
    return at if at > now else None


async def limits(
    session: AsyncSession, user_id: uuid.UUID, rules: Rules, now: datetime
) -> Check | None:
    """The mailbox's limits, which hold an email sent now even with Send now: the daily limit
    (Parley's and Gmail's own), then quiet hours."""
    tz = rules.quiet_hours.tz
    if await sends_today(session, user_id, tz, now) >= rules.daily_limit:
        emails = "email" if rules.daily_limit == 1 else "emails"
        return Check(
            "daily_limit",
            f"You've reached today's limit of {rules.daily_limit} {emails}, so this goes tomorrow.",
            _after_quiet_hours(rules, next_day(tz, now)),
        )
    until = await gmail_limited_until(session, user_id, now)
    if until is not None:
        return Check(
            "daily_limit",
            "Gmail says your mailbox has reached its sending limit, so this waits until "
            f"{when(until, tz, now)}.",
            until,
        )
    ends = quiet_until(rules, now)
    if ends is not None:
        return Check(
            "quiet_hours",
            f"It's within your quiet hours, so this goes at {clock_label(ends, tz)}.",
            ends,
        )
    return None


async def send_checks(
    session: AsyncSession, ctx: Context, now: datetime, *, early: bool = False
) -> tuple[Check | None, Connection | None]:
    """The first check that doesn't pass (or None) and the Gmail connection to send with.
    `early` is Send now: a follow-up goes before its day."""
    if ctx.message.status not in ("approved", "sending"):
        return Check("stage", "This message isn't approved."), None
    found = standing(ctx) or await another_search(session, ctx, now) or paused(ctx, now)
    if found is not None:
        return found, None
    rules = ctx.rules
    day = None if early else await follow_up_day(session, ctx.message, rules)
    if day is not None and now < day:
        goes = when(day, rules.quiet_hours.tz, now)
        return Check(
            "schedule", f"This follow-up waits for its day in the sequence and goes {goes}.", day
        ), None
    if ctx.message.channel != "email":
        return None, None
    held = await limits(session, ctx.user.id, rules, now)
    if held is not None:
        return held, None
    connection = await gmail_connection(session, ctx.user.id)
    gmail = _gmail_check(connection, now)
    if gmail is not None:
        return gmail, None
    return None, connection


async def problem(session: AsyncSession, ctx: Context, now: datetime | None = None) -> str:
    """Why this message couldn't go as things stand, for the draft card; empty when nothing
    stands in the way."""
    at = now or datetime.now(UTC)
    found = standing(ctx) or await another_search(session, ctx, at)
    if found is not None:
        return found.reason
    if ctx.message.channel == "email":
        gmail = _gmail_check(await gmail_connection(session, ctx.user.id), at)
        if gmail is not None:
            return gmail.reason
    return ""
