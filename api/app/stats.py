"""Funnel, reply rate and trends (`.docs/data-model.md` section 7), derived from `candidate`
and `message`.

Nothing here is stored. `for_searches` counts over a set of the recruiter's searches; the
`stats` card, the Planner's `read_stats` tool and the morning summary all read it.

The funnel, each step counting people (not messages):

- `sourced`: every candidate in the searches;
- `qualified`: scored at or above the search's bar, or chosen by the recruiter (approved, or
  anywhere past it);
- `contacted`: at least one message of the sequence sent to them (answers to replies don't
  count). `contacted()` is that rule as a query condition, so People, the search's pipeline and
  the chat cards count "Contacted" the same way;
- `replied`: at least one reply from them, by email or pasted in from LinkedIn;
- `interested`: their stage is `interested`, or a reply of theirs was read as interested;
- `handed_off`: their stage is `handed_off`, or a hand-off to the recruiter is waiting in Needs
  you (`handed_off()`).

`reply_rate` is replied over contacted, as a whole percent, or null before anyone is contacted.
`trend` is replies per day and `sent_trend` sequence messages sent per day, over the last
`TREND_DAYS` days in the recruiter's time zone, oldest first, today last.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import outreach
from app.tables import Candidate, Decision, Message, Search

TREND_DAYS = 12
CHOSEN = frozenset({"approved", "contacted", "replied", "interested", "handed_off"})


@dataclass
class Funnel:
    sourced: int = 0
    qualified: int = 0
    contacted: int = 0
    replied: int = 0
    interested: int = 0
    handed_off: int = 0

    def add(self, other: "Funnel") -> None:
        self.sourced += other.sourced
        self.qualified += other.qualified
        self.contacted += other.contacted
        self.replied += other.replied
        self.interested += other.interested
        self.handed_off += other.handed_off


def contacted() -> ColumnElement[bool]:
    """Parley has sent the candidate a message of the sequence: what "Contacted" counts."""
    return exists().where(
        Message.candidate_id == Candidate.id,
        Message.direction == "out",
        Message.status == "sent",
        outreach.steps_only(),
    )


def handed_off() -> ColumnElement[bool]:
    """The candidate is handed to the recruiter: marked handled or taken over, or a hand-off
    still waiting in Needs you."""
    return or_(
        Candidate.stage == "handed_off",
        and_(
            Candidate.stage != "declined",
            exists().where(
                Decision.candidate_id == Candidate.id,
                Decision.kind == "handoff",
                Decision.status == "open",
            ),
        ),
    )


async def contacted_among(
    session: AsyncSession, candidate_ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    if not candidate_ids:
        return set()
    found = await session.scalars(
        select(Candidate.id).where(Candidate.id.in_(candidate_ids), contacted())
    )
    return set(found.all())


def rate(replied: int, contacted: int) -> int | None:
    return round(replied * 100 / contacted) if contacted else None


@dataclass
class Numbers:
    funnel: Funnel = field(default_factory=Funnel)
    trend: list[int] = field(default_factory=lambda: [0] * TREND_DAYS)
    sent_trend: list[int] = field(default_factory=lambda: [0] * TREND_DAYS)
    # Today in the recruiter's time zone.
    sent_today: int = 0
    replies_today: int = 0
    added_today: int = 0
    since: datetime | None = None

    @property
    def reply_rate(self) -> int | None:
        return rate(self.funnel.replied, self.funnel.contacted)


@dataclass
class Stats:
    total: Numbers
    by_search: dict[uuid.UUID, Numbers]


def days(tz: str, now: datetime) -> list[date]:
    """The trend's days, oldest first, ending today in `tz`."""
    today = now.astimezone(ZoneInfo(tz)).date()
    return [today - timedelta(days=TREND_DAYS - 1 - i) for i in range(TREND_DAYS)]


def _local_day(at: datetime, tz: str) -> date:
    return at.astimezone(ZoneInfo(tz)).date()


async def for_searches(
    session: AsyncSession,
    user_id: uuid.UUID,
    searches: Sequence[Search],
    tz: str,
    now: datetime | None = None,
) -> Stats:
    """Counts for each of `searches` (which must be the recruiter's) and their total."""
    now = now or datetime.now(UTC)
    window = days(tz, now)
    index = {d: i for i, d in enumerate(window)}
    today = window[-1]
    by_search = {s.id: Numbers(since=s.created_at) for s in searches}
    total = Numbers(since=min((s.created_at for s in searches), default=None))
    if not searches:
        return Stats(total, by_search)
    ids = list(by_search)
    briefs = {s.id: s.brief for s in searches}

    people = (
        await session.execute(
            select(
                Candidate.id,
                Candidate.search_id,
                Candidate.stage,
                Candidate.fit,
                Candidate.created_at,
            ).where(Candidate.search_id.in_(ids))
        )
    ).all()
    search_of: dict[uuid.UUID, uuid.UUID] = {}
    funnels = {s_id: Funnel() for s_id in ids}
    interested: set[uuid.UUID] = set()
    # Anyone chosen, or at or above the line while still open. Everyone contacted joins below, so
    # someone who declined after an intro still counts.
    qualified: set[uuid.UUID] = set()
    for c_id, s_id, stage, fit, created_at in people:
        search_of[c_id] = s_id
        f = funnels[s_id]
        f.sourced += 1
        brief = briefs[s_id]
        if stage in CHOSEN or (
            stage not in ("skipped", "declined", "bounced")
            and fit is not None
            and fit >= brief.line.value
        ):
            qualified.add(c_id)
        if stage == "interested":
            interested.add(c_id)
        if _local_day(created_at, tz) == today:
            by_search[s_id].added_today += 1

    handed = await session.execute(
        select(Candidate.search_id, func.count())
        .where(Candidate.search_id.in_(ids), handed_off())
        .group_by(Candidate.search_id)
    )
    for s_id, n in handed.all():
        funnels[s_id].handed_off = int(n)

    # Sequence messages sent, per candidate and per day.
    sent = (
        await session.execute(
            select(Message.candidate_id, Message.sent_at)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .where(
                Candidate.search_id.in_(ids),
                Message.user_id == user_id,
                Message.direction == "out",
                Message.status == "sent",
                outreach.steps_only(),
            )
        )
    ).all()
    contacted: set[uuid.UUID] = set()
    for c_id, sent_at in sent:
        contacted.add(c_id)
        if sent_at is None:
            continue
        day = _local_day(sent_at, tz)
        numbers = by_search[search_of[c_id]]
        if day in index:
            numbers.sent_trend[index[day]] += 1
        if day == today:
            numbers.sent_today += 1

    # Replies, per candidate and per day.
    got = (
        await session.execute(
            select(
                Message.candidate_id,
                Message.intent,
                func.coalesce(Message.sent_at, Message.created_at),
            )
            .join(Candidate, Candidate.id == Message.candidate_id)
            .where(
                Candidate.search_id.in_(ids),
                Message.user_id == user_id,
                Message.direction == "in",
            )
        )
    ).all()
    replied: set[uuid.UUID] = set()
    for c_id, intent, at in got:
        replied.add(c_id)
        if intent == "interested":
            interested.add(c_id)
        day = _local_day(at, tz)
        numbers = by_search[search_of[c_id]]
        if day in index:
            numbers.trend[index[day]] += 1
        if day == today:
            numbers.replies_today += 1

    for c_id in contacted:
        funnels[search_of[c_id]].contacted += 1
    for c_id in qualified | contacted:
        funnels[search_of[c_id]].qualified += 1
    for c_id in replied:
        funnels[search_of[c_id]].replied += 1
    for c_id in interested:
        funnels[search_of[c_id]].interested += 1

    for s_id, numbers in by_search.items():
        numbers.funnel = funnels[s_id]
        total.funnel.add(numbers.funnel)
        total.trend = [a + b for a, b in zip(total.trend, numbers.trend, strict=True)]
        total.sent_trend = [
            a + b for a, b in zip(total.sent_trend, numbers.sent_trend, strict=True)
        ]
        total.sent_today += numbers.sent_today
        total.replies_today += numbers.replies_today
        total.added_today += numbers.added_today
    return Stats(total, by_search)


async def open_searches(session: AsyncSession, user_id: uuid.UUID) -> list[Search]:
    rows = await session.scalars(
        select(Search)
        .where(Search.user_id == user_id, Search.status != "closed")
        .order_by(Search.created_at.desc(), Search.id.desc())
    )
    return list(rows.all())
