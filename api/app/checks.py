"""The send checks (plan section 8) and the block list they read.

`send_checks` runs before every email the worker sends, in the plan's order, and stops at the
first that doesn't pass:

1. `stage`: the message is approved, its search isn't closed, and the candidate's stage still
   allows it (`approved` for the intro, `contacted` for a follow-up). Also `address` and
   `footer`: the candidate has a work email that didn't fail verification, and the recruiter's
   footer has the postal address CAN-SPAM requires.
2. `block`: neither the address nor the LinkedIn URL is on the block list, the recruiter's own
   or the platform-wide one (`user_id` null).
3. `recent`: the person wasn't contacted from another search in the last 90 days (another
   candidate of this recruiter with the same email or LinkedIn URL and an outbound message sent
   since then, or an email whose send is under way).
4. `daily_limit`: emails sent today, in the recruiter's time zone, plus emails whose send is
   under way, are under `daily_limit`.
5. `quiet_hours`: now is outside quiet hours in the recruiter's time zone. Quiet hours with the
   same start and end mean none.
6. `gmail`: the recruiter's Gmail connection is there and `ok`.

Between 3 and 4, `schedule` holds a follow-up until its day in the sequence (the intro's send
time plus the step's `day`), whatever its `due_at` says, so nothing that moves `due_at` forward
can send a follow-up early.

An answer to a candidate's reply (M5, `app.outreach.ANSWER`) goes through the same checks, with
two differences: the candidate may also be `replied` or `interested` (they wrote to us), and
`recent` and `schedule` don't apply (it answers them, it isn't outreach or a sequence step).

A failing check either fails the message (1 to 3: sending later wouldn't change the answer) or
defers it (`schedule` and 4 to 6: `retry_at` says when to look again). Each `reason` is written
for the recruiter and shown on the draft card.

`problem` runs the checks that don't depend on the time (1, 2, 3 and 6) for the draft card, so
it can say why a draft can't go before it's approved.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app import outreach
from app.imports import normalize_linkedin
from app.outreach import email_status
from app.shapes import Brief, Rules
from app.tables import Block, Candidate, Connection, Log, Message, Search, User

CheckName = Literal[
    "stage",
    "address",
    "footer",
    "block",
    "recent",
    "schedule",
    "daily_limit",
    "quiet_hours",
    "gmail",
    "gmail_limit",
    "unconfirmed",
    "content",
]
SENDABLE_STAGES = frozenset({"approved", "contacted"})
# Where a candidate can be for an answer to their reply to go.
ANSWERABLE_STAGES = frozenset({"contacted", "replied", "interested"})
RECENT_DAYS = 90
# How long a send waits for Gmail to be connected or reconnected before it looks again.
GMAIL_RETRY = timedelta(minutes=10)
# The log row that marks a send as under way (`app.sending.prepare` writes it), and the rows
# that say where a send stands, newest first: the marker, its outcomes, and the recruiter
# approving it (again).
STARTED = "send.started"
ATTEMPT_VERBS = (
    STARTED,
    "send.deferred",
    "send.failed",
    "send.retried",
    "message.sent",
    "draft.approved",
    "send.released",
)

STAGE_WORDS = {
    "new": "waiting for a decision",
    "skipped": "skipped",
    "replied": "in conversation with you",
    "interested": "interested and talking with you",
    "declined": "declined",
    "handed_off": "handed to you",
}


@dataclass(frozen=True)
class Check:
    name: CheckName
    reason: str
    # Set when the message should wait and be checked again then, rather than fail.
    retry_at: datetime | None = None

    @property
    def defers(self) -> bool:
        return self.retry_at is not None


# --- the block list --------------------------------------------------------------------------

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def normalize_block(value: str) -> str | None:
    """An email address (lower-cased) or a LinkedIn profile URL (`https://www.linkedin.com/in/
    <slug>`), or None for anything else."""
    text = value.strip()
    if _EMAIL.match(text):
        return text.lower()
    return normalize_linkedin(text)


async def block_for(
    session: AsyncSession, user_id: uuid.UUID, values: Sequence[str | None]
) -> Block | None:
    """The block row covering any of `values`, the recruiter's own or platform-wide."""
    wanted = [v for v in values if v]
    if not wanted:
        return None
    return await session.scalar(
        select(Block)
        .where(
            Block.value.in_(wanted),
            or_(Block.user_id == user_id, Block.user_id.is_(None)),
        )
        .order_by(Block.user_id.is_(None))
        .limit(1)
    )


# --- time ------------------------------------------------------------------------------------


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
    return datetime.combine(end_day, end, tzinfo=zone).astimezone(UTC)


def next_day(tz: str, now: datetime) -> datetime:
    """Midnight tomorrow in `tz`."""
    zone = ZoneInfo(tz)
    local = now.astimezone(zone)
    return datetime.combine(local.date() + timedelta(days=1), clock(0), tzinfo=zone).astimezone(UTC)


def day_start(tz: str, now: datetime) -> datetime:
    zone = ZoneInfo(tz)
    local = now.astimezone(zone)
    return datetime.combine(local.date(), clock(0), tzinfo=zone).astimezone(UTC)


def _clock_label(at: datetime, tz: str) -> str:
    return at.astimezone(ZoneInfo(tz)).strftime("%H:%M")


async def sends_today(session: AsyncSession, user: User, tz: str, now: datetime) -> int:
    """Emails sent today in the recruiter's time zone. LinkedIn notes are sent by hand and
    don't count against the limit, which protects the Gmail account's reputation."""
    found = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.user_id == user.id,
            Message.channel == "email",
            Message.speaker != "candidate",
            or_(
                (Message.status == "sent") & (Message.sent_at >= day_start(tz, now)),
                Message.id.in_(under_way(user.id)),
            ),
        )
    )
    return int(found or 0)


def under_way(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """The recruiter's approved emails whose send has started and has no outcome yet: the
    newest attempt row is `send.started`. They count as sent for the daily limit and the
    90-day check, so one worker batch (or two workers) can't send past either: each
    `prepare` in a batch sees the ones before it."""
    approved = select(Message.id).where(
        Message.user_id == user_id, Message.channel == "email", Message.status == "approved"
    )
    latest = (
        select(Log.subject, Log.verb)
        .where(
            Log.user_id == user_id,
            Log.verb.in_(ATTEMPT_VERBS),
            Log.subject.in_(
                select(func.concat("message:", Message.id)).where(Message.id.in_(approved))
            ),
        )
        .ext(distinct_on(Log.subject))
        .order_by(Log.subject, Log.created_at.desc(), Log.id.desc())
        .subquery()
    )
    return (
        select(Message.id)
        .join(latest, latest.c.subject == func.concat("message:", Message.id))
        .where(Message.id.in_(approved), latest.c.verb == STARTED)
    )


async def recently_contacted(
    session: AsyncSession, user: User, candidate: Candidate, now: datetime
) -> bool:
    """Another candidate of this recruiter with the same email or LinkedIn URL had an outbound
    message sent in the last 90 days."""
    same = [
        cond
        for cond in (
            Candidate.email == candidate.email if candidate.email else None,
            Candidate.linkedin == candidate.linkedin if candidate.linkedin else None,
        )
        if cond is not None
    ]
    if not same:
        return False
    found = await session.scalar(
        select(Message.id)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Search.user_id == user.id,
            Candidate.id != candidate.id,
            or_(*same),
            Message.channel.in_(("email", "linkedin")),
            Message.speaker != "candidate",
            or_(
                (Message.status == "sent") & (Message.sent_at >= now - timedelta(days=RECENT_DAYS)),
                Message.id.in_(under_way(user.id)),
            ),
        )
        .limit(1)
    )
    return found is not None


async def gmail_connection(session: AsyncSession, user: User) -> Connection | None:
    return await session.scalar(
        select(Connection).where(Connection.user_id == user.id, Connection.provider == "gmail")
    )


async def follow_up_day(session: AsyncSession, message: Message, search: Search) -> datetime | None:
    """When a follow-up's step comes due (the intro's send time plus the step's day); None for
    the intro or a step the brief doesn't have."""
    if message.candidate_id is None or await outreach.is_answer(session, message.id):
        return None
    number = await outreach.step_of(session, message)
    if number == 0:
        return None
    info = outreach.step_info(Brief.model_validate(search.brief), number)
    first = await outreach.first_sent_at(session, message.candidate_id)
    if info is None or first is None:
        return None
    return first + timedelta(days=info.day)


# --- the checks ------------------------------------------------------------------------------


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


async def _standing(
    session: AsyncSession,
    *,
    message: Message,
    candidate: Candidate,
    search: Search,
    user: User,
    rules: Rules,
    now: datetime,
) -> Check | None:
    """Checks 1 to 3, which don't change with the time of day."""
    if search.status == "closed":
        return Check("stage", "This search is closed, so nothing more is sent from it.")
    answer = message.id is not None and await outreach.is_answer(session, message.id)
    if candidate.stage not in (ANSWERABLE_STAGES if answer else SENDABLE_STAGES):
        words = STAGE_WORDS.get(candidate.stage, candidate.stage)
        return Check("stage", f"{candidate.name} is {words}, so this can't be sent.")
    if message.channel == "email":
        if not candidate.email:
            return Check("address", f"There's no work email for {_first(candidate.name)} yet.")
        if await email_status(session, user.id, candidate) == "invalid":
            return Check(
                "address", f"{candidate.email} didn't pass verification, so Parley won't use it."
            )
        if not rules.footer.address.strip():
            return Check(
                "footer",
                "Add your postal address to the email footer in Settings. Every email needs one.",
            )
    if await block_for(session, user.id, [candidate.email, candidate.linkedin]) is not None:
        return Check("block", f"{candidate.name} is on your never-contact list.")
    if not answer and await recently_contacted(session, user, candidate, now):
        return Check(
            "recent",
            f"{_first(candidate.name)} was contacted from another search in the last "
            f"{RECENT_DAYS} days.",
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


async def send_checks(
    session: AsyncSession,
    *,
    message: Message,
    candidate: Candidate,
    search: Search,
    user: User,
    now: datetime,
) -> tuple[Check | None, Connection | None]:
    """The first check that doesn't pass (or None) and the Gmail connection to send with."""
    rules = Rules.model_validate(user.rules)
    if message.status != "approved":
        return Check("stage", "This message isn't approved."), None
    found = await _standing(
        session,
        message=message,
        candidate=candidate,
        search=search,
        user=user,
        rules=rules,
        now=now,
    )
    if found is not None:
        return found, None
    day = await follow_up_day(session, message, search)
    if day is not None and now < day:
        return (
            Check("schedule", "This follow-up goes on its day in the sequence.", day),
            None,
        )
    tz = rules.quiet_hours.tz
    if await sends_today(session, user, tz, now) >= rules.daily_limit:
        emails = "email" if rules.daily_limit == 1 else "emails"
        return (
            Check(
                "daily_limit",
                f"You've reached today's limit of {rules.daily_limit} {emails}, so this goes "
                "tomorrow.",
                next_day(tz, now),
            ),
            None,
        )
    ends = quiet_until(rules, now)
    if ends is not None:
        return (
            Check(
                "quiet_hours",
                f"It's within your quiet hours, so this goes at {_clock_label(ends, tz)}.",
                ends,
            ),
            None,
        )
    connection = await gmail_connection(session, user)
    gmail = _gmail_check(connection, now)
    if gmail is not None:
        return gmail, None
    return None, connection


async def problem(
    session: AsyncSession,
    *,
    message: Message,
    candidate: Candidate,
    search: Search,
    user: User,
    now: datetime | None = None,
) -> str:
    """Why this message couldn't go as things stand, for the draft card; empty when nothing
    stands in the way."""
    at = now or datetime.now(UTC)
    rules = Rules.model_validate(user.rules)
    found = await _standing(
        session, message=message, candidate=candidate, search=search, user=user, rules=rules, now=at
    )
    if found is not None:
        return found.reason
    if message.channel == "email":
        gmail = _gmail_check(await gmail_connection(session, user), at)
        if gmail is not None:
            return gmail.reason
    return ""
