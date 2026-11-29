"""The morning summary (plan sections 2, 8 and 13, M6): the brief job and what Today reads.

Each morning, once the recruiter's `brief_at` has passed in their time zone, the worker's brief
job claims them and the Planner writes the summary into the Today conversation: two sentences on
what changed and what needs them, with the `needs` card and, when there's anything to count,
the `stats` card. It runs at effort `high` (plan section 7.2).

Who is due (`due_query`): a recruiter whose `brief_at` has passed today, with no
`brief.requested` row for today's date, and with a search that's still open and existed before
this morning's `brief_at`. So a recruiter with nothing set up gets no summary, and someone who
signs up or starts their first search after the morning's time gets their first summary the
next morning rather than a few seconds later.

The job (`claim`, then `write` as the follow-up after the claim commits):

1. The claim records `brief.requested` with the local date, so the recruiter isn't due again
   today, even if the run fails.
2. `write` gathers the facts (`gather`: what needs the recruiter, and the funnel and trends over
   their open searches) and gives them to the Planner with the tools it shows cards with.
3. The reply is saved as one `planner` message in the Today conversation, and `brief.posted`
   (subject `message:<id>`, the date in its data) marks it as the day's summary. When the run
   fails, hits a limit, or the Today conversation has used today's allowance, the summary is
   written from the facts without the model (`plain_summary`), so Today always has one, and
   the run's status is on the `brief.posted` row.

`GET /api/today` reads the day's summary back with `todays_brief`.
"""

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from datetime import time as clock
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Date, DateTime, Interval, Select, Text, cast, exists, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import needs, stats
from app.agents.roles import PLANNER
from app.agents.runtime import (
    AgentLLM,
    Effort,
    RunContext,
    RunFinished,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    run_agent,
)
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.settings import get_settings
from app.shapes import Rules
from app.tables import Log, Message, Search, User

REQUESTED = "brief.requested"
POSTED = "brief.posted"
EFFORT: Effort = "high"
DEFAULT_TZ = Rules().quiet_hours.tz
DEFAULT_AT = Rules().brief_at

# How each group reads in a sentence, singular and plural.
PHRASES: dict[str, tuple[str, str]] = {
    "replies": ("reply to answer", "replies to answer"),
    "people": ("person to review", "people to review"),
    "drafts": ("message to approve", "messages to approve"),
    "handoffs": ("person handed to you", "people handed to you"),
    "notices": ("check", "checks"),
}


def local_date(tz: str, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date()


def brief_moment(rules: Rules, now: datetime | None = None) -> datetime:
    """Today's `brief_at` in the recruiter's time zone, as an aware datetime."""
    zone = ZoneInfo(rules.quiet_hours.tz)
    day = local_date(rules.quiet_hours.tz, now)
    return datetime.combine(day, clock.fromisoformat(rules.brief_at), tzinfo=zone)


# --- who is due ------------------------------------------------------------------------------


def due_query(now: datetime) -> Select[Any]:
    """Recruiters whose summary is due at `now` (see the module docstring)."""
    at = literal(now, DateTime(timezone=True))
    tz = func.coalesce(User.rules["quiet_hours"]["tz"].astext, DEFAULT_TZ)
    brief_at = func.coalesce(User.rules["brief_at"].astext, DEFAULT_AT)
    day = cast(func.timezone(tz, at), Date)
    moment = func.timezone(tz, cast(day, DateTime) + cast(brief_at, Interval))
    return (
        select(User)
        .where(
            at >= moment,
            exists().where(
                Search.user_id == User.id,
                Search.status != "closed",
                Search.created_at <= moment,
            ),
            ~exists().where(
                Log.user_id == User.id,
                Log.verb == REQUESTED,
                Log.data["date"].astext == cast(day, Text),
            ),
        )
        .order_by(User.id)
    )


async def claim(session: AsyncSession, user: User, now: datetime | None = None) -> date:
    """Record that today's summary is under way, in the claim's transaction."""
    rules = Rules.model_validate(user.rules)
    day = local_date(rules.quiet_hours.tz, now)
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb=REQUESTED,
        subject=subject("user", user.id),
        data={"date": day.isoformat()},
    )
    return day


# --- the facts -------------------------------------------------------------------------------


@dataclass(frozen=True)
class NeedCount:
    group: str
    label: str
    count: int
    line: str


@dataclass
class Facts:
    name: str
    day: date
    needs: list[NeedCount] = field(default_factory=list)
    total: stats.Numbers = field(default_factory=stats.Numbers)
    searches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name.split() else self.name

    @property
    def waiting(self) -> int:
        return sum(n.count for n in self.needs)

    @property
    def yesterday(self) -> tuple[int, int]:
        """Messages sent and replies received yesterday."""
        return self.total.sent_trend[-2], self.total.trend[-2]

    def as_json(self) -> dict[str, Any]:
        sent, got = self.yesterday
        return {
            "recruiter": self.first_name,
            "date": self.day.isoformat(),
            "waiting_on_the_recruiter": [
                {"group": n.group, "label": n.label, "count": n.count, "line": n.line}
                for n in self.needs
                if n.count
            ],
            "yesterday": {"messages_sent": sent, "replies": got},
            "today_so_far": {
                "messages_sent": self.total.sent_today,
                "replies": self.total.replies_today,
                "people_added": self.total.added_today,
            },
            "funnel": stats_card.funnel_out(self.total.funnel).model_dump(),
            "reply_rate": self.total.reply_rate,
            "searches": self.searches,
        }


async def gather(session: AsyncSession, user: User, now: datetime | None = None) -> Facts:
    now = now or datetime.now(UTC)
    rules = Rules.model_validate(user.rules)
    tz = rules.quiet_hours.tz
    facts = Facts(name=user.name, day=local_date(tz, now))
    found = await needs.collect(session, user)
    for group in needs.GROUPS:
        items = found.groups[group]
        facts.needs.append(
            NeedCount(
                group,
                needs.LABELS[group],
                len(items),
                await needs_card.line_for(session, group, items),
            )
        )
    searches = await stats.open_searches(session, user.id)
    counted = await stats.for_searches(session, user.id, searches, tz, now)
    facts.total = counted.total
    for s in searches:
        n = counted.by_search[s.id]
        facts.searches.append(
            {
                "title": s.title,
                "status": s.status,
                "qualified": n.funnel.qualified,
                "contacted": n.funnel.contacted,
                "replied": n.funnel.replied,
                "reply_rate": n.reply_rate,
                "replies_yesterday": n.trend[-2],
                "sent_yesterday": n.sent_trend[-2],
            }
        )
    return facts


def _count(n: int, group: str) -> str:
    one, many = PHRASES[group]
    return f"{n} {one if n == 1 else many}"


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def plain_summary(facts: Facts) -> str:
    """Two sentences from the facts alone, for when the model can't write the summary."""
    waiting = [_count(n.count, n.group) for n in facts.needs if n.count]
    if waiting:
        first = f"{'One thing is' if facts.waiting == 1 else f'{facts.waiting} things are'} "
        first += f"waiting on you: {_join(waiting)}."
    else:
        first = "Nothing is waiting on you this morning."
    sent, got = facts.yesterday
    if sent or got:
        second = (
            f"Yesterday {sent} {'message' if sent == 1 else 'messages'} went out and "
            f"{got} {'reply' if got == 1 else 'replies'} came in."
        )
    else:
        second = "Nothing went out and no replies came in yesterday."
    return f"{first} {second}"


def trigger_text(facts: Facts) -> str:
    return "\n".join(
        [
            f"Write this morning's summary for {facts.first_name}, as described under Morning "
            "summary. The facts:",
            f"<morning>{json.dumps(facts.as_json(), sort_keys=True)}</morning>",
        ]
    )


# --- writing it ------------------------------------------------------------------------------


async def write(
    user_id: uuid.UUID,
    *,
    llm: AgentLLM | None = None,
    now: datetime | None = None,
) -> uuid.UUID | None:
    """Write the recruiter's summary into the Today conversation. Returns its message id."""
    from app.agents.llm import default_llm
    from app.agents.reply import context_block

    model = llm or default_llm()
    async with get_sessionmaker()() as session:
        user = await session.get(User, user_id)
        if user is None:
            return None
        when = now or datetime.now(UTC)
        rules = Rules.model_validate(user.rules)
        facts = await gather(session, user, when)
        run_id = uuid.uuid4()
        ctx = RunContext(
            session=session,
            user=user,
            search=None,
            run_id=run_id,
            role=PLANNER.name,
            llm=model,
            commit_steps=True,
            inputs={"morning": True},
        )
        status = "over_allowance"
        body = ""
        tz = rules.quiet_hours.tz
        if await daily_tokens(session, user, None, tz, when) < get_settings().search_daily_tokens:
            system = [
                SystemBlock(PLANNER.system, cache=True),
                SystemBlock(context_block(user, None, when), cache=True),
            ]
            text: list[str] = []
            finished: RunFinished | None = None
            async for event in run_agent(
                ctx,
                system=system,
                history=[UserText(trigger_text(facts))],
                tools=list(PLANNER.tools),
                effort=EFFORT,
            ):
                if isinstance(event, TextDelta):
                    text.append(event.text)
                elif isinstance(event, RunFinished):
                    finished = event
            status = finished.status if finished else "error"
            body = "".join(text).strip()
        cards = [c for c in ctx.cards if c.get("type") in (needs_card.TYPE, stats_card.TYPE)]
        if status != "done" or not body:
            body = plain_summary(facts)
            cards = []
        needs_entry = {"type": needs_card.TYPE, "ref": needs_card.ref_of(user)}
        if needs_entry not in cards:
            cards.insert(0, needs_entry)
        if facts.searches and not any(c["type"] == stats_card.TYPE for c in cards):
            cards.append({"type": stats_card.TYPE, "ref": stats_card.ref_of_user(user)})
        message = Message(
            user_id=user.id,
            search_id=None,
            channel="chat",
            speaker=PLANNER.speaker,
            body=body,
            cards=cards,
        )
        session.add(message)
        await session.flush()
        await write_log(
            session,
            user_id=user.id,
            actor=PLANNER.name,
            verb=POSTED,
            subject=subject("message", message.id),
            run_id=run_id,
            data={"date": facts.day.isoformat(), "status": status},
        )
        await session.commit()
        return message.id


# --- reading it back -------------------------------------------------------------------------


async def todays_brief(
    session: AsyncSession, user: User, now: datetime | None = None
) -> Message | None:
    """Today's summary in the recruiter's time zone, if it has been written."""
    day = local_date(Rules.model_validate(user.rules).quiet_hours.tz, now)
    row = await session.scalar(
        select(Log)
        .where(
            Log.user_id == user.id, Log.verb == POSTED, Log.data["date"].astext == day.isoformat()
        )
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )
    if row is None:
        return None
    try:
        message_id = uuid.UUID(row.subject.partition(":")[2])
    except ValueError:
        return None
    return await session.scalar(
        select(Message).where(Message.id == message_id, Message.user_id == user.id)
    )


async def started_today(session: AsyncSession, user: User, now: datetime | None = None) -> bool:
    """The recruiter has written in the Today conversation since midnight, their time."""
    from app.checks import day_start

    tz = Rules.model_validate(user.rules).quiet_hours.tz
    found = await session.scalar(
        select(Message.id)
        .where(
            Message.user_id == user.id,
            Message.search_id.is_(None),
            Message.channel == "chat",
            Message.speaker == "user",
            Message.created_at >= day_start(tz, now or datetime.now(UTC)),
        )
        .limit(1)
    )
    return found is not None
