"""The morning brief (`.docs/agent-runtime.md` section 2.4): written once a day per recruiter,
and what Today reads back.

Each recruiter's daily schedule starts the day workflow at their `brief_at` in their time zone,
and its `day.brief` activity (`app.activities.day`) writes the brief into the Today conversation:
two sentences on what changed and what needs them, with the `needs` card and, when there's
anything to count, the `stats` card. It writes one only while the recruiter has a running or
paused search, and once per local date.

1. `claim` records `brief.requested` with the local date, once per date, before the brief is
   written. It has no wording, so the Activity screen doesn't show it.
2. `write` gathers the facts (`gather`: what needs the recruiter, and the funnel and trends over
   their open searches) and gives them to the Planner.
3. The brief is saved as one Parley turn in the Today conversation, and a `brief.sent` row (the
   turn id and the date in its data) marks it as the day's brief. When the run fails, hits a
   limit, or the Today conversation has used today's allowance, the brief is written from the
   facts without the model (`plain_summary`), so Today always has one.

`GET /api/today` reads the day's brief back with `todays_brief`.
"""

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from datetime import time as clock
from typing import TypedDict
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, stats, turns
from app.activity import day_start, record, tokens_today
from app.agents import card_text, context
from app.agents.engine import UserText
from app.agents.llm import llm_for
from app.agents.roles import PLANNER
from app.agents.runtime import (
    AgentLLM,
    Effort,
    RunContext,
    RunFinished,
    TextDelta,
    run_agent,
)
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.db import get_sessionmaker
from app.settings import get_settings
from app.shapes import CardRef, Rules
from app.status import first_name
from app.tables import Activity, SearchStatus, Turn, User

REQUESTED = "brief.requested"
POSTED = "brief.sent"
EFFORT: Effort = "high"


def local_date(tz: str, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date()


def brief_moment(rules: Rules, now: datetime | None = None) -> datetime:
    """Today's `brief_at` in the recruiter's time zone, as an aware datetime."""
    zone = ZoneInfo(rules.quiet_hours.tz)
    day = local_date(rules.quiet_hours.tz, now)
    return datetime.combine(day, clock.fromisoformat(rules.brief_at), tzinfo=zone)


async def claim(session: AsyncSession, user: User, now: datetime | None = None) -> date:
    """Record that today's summary is under way, in the claim's transaction."""
    rules = user.rules
    day = local_date(rules.quiet_hours.tz, now)
    await record(
        session, user_id=user.id, actor="system", verb=REQUESTED, data={"date": day.isoformat()}
    )
    return day


@dataclass(frozen=True)
class NeedCount:
    group: str
    label: str
    count: int
    line: str


class SearchFacts(TypedDict):
    title: str
    status: SearchStatus
    qualified: int
    contacted: int
    replied: int
    reply_rate: int | None
    replies_yesterday: int
    sent_yesterday: int


@dataclass
class Facts:
    name: str
    day: date
    needs: list[NeedCount] = field(default_factory=list)
    total: stats.Numbers = field(default_factory=stats.Numbers)
    searches: list[SearchFacts] = field(default_factory=list)

    @property
    def first_name(self) -> str:
        return first_name(self.name)

    @property
    def waiting(self) -> int:
        return sum(n.count for n in self.needs)

    @property
    def yesterday(self) -> tuple[int, int]:
        """Messages sent and replies received yesterday."""
        return self.total.sent_trend[-2], self.total.trend[-2]

    def as_json(self) -> dict[str, object]:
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
    rules = user.rules
    tz = rules.quiet_hours.tz
    facts = Facts(name=user.name, day=local_date(tz, now))
    found = await decisions.needs(session, user.id)
    for group in decisions.GROUPS:
        items = found.groups[group]
        facts.needs.append(
            NeedCount(
                group,
                decisions.LABELS[group],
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


def plain_summary(facts: Facts) -> str:
    """A short line from the facts alone, for when the model can't write the summary. The needs
    card below it lists what's waiting, so this only says how much, and what changed yesterday
    when anything did."""
    if facts.waiting:
        many = f"{facts.waiting} things need"
        first = f"{'One thing needs' if facts.waiting == 1 else many} you this morning."
    else:
        first = "Nothing needs you this morning."
    sent, got = facts.yesterday
    if not (sent or got):
        return first
    return (
        f"{first} Yesterday {sent} {'message' if sent == 1 else 'messages'} went out and "
        f"{got} {'reply' if got == 1 else 'replies'} came in."
    )


def trigger_text(facts: Facts) -> str:
    return (
        f"Write this morning's summary for {facts.first_name}, as described under Morning "
        f"summary. The facts:\n<morning>{json.dumps(facts.as_json(), sort_keys=True)}</morning>"
    )


async def write(
    user_id: uuid.UUID,
    *,
    llm: AgentLLM | None = None,
    now: datetime | None = None,
) -> uuid.UUID | None:
    """Write the recruiter's brief into the Today conversation. Returns its turn's id."""
    model = llm or llm_for("chat")
    async with get_sessionmaker()() as session:
        user = await session.get(User, user_id)
        if user is None:
            return None
        when = now or datetime.now(UTC)
        rules = user.rules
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
        )
        status = "over_allowance"
        body = ""
        tz = rules.quiet_hours.tz
        if await tokens_today(session, user.id, tz, now=when) < get_settings().daily_tokens:
            built = await context.build(session, user, None, model, now=when, fold_history=False)
            system = built.system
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
            body = card_text.strip("".join(text))
        cards = [c for c in ctx.cards if c.type in (needs_card.TYPE, stats_card.TYPE)]
        if status != "done" or not body:
            body = plain_summary(facts)
            cards = []
        needs_entry = CardRef(type=needs_card.TYPE, ref=needs_card.ref_of(user))
        if needs_entry not in cards:
            cards.insert(0, needs_entry)
        if facts.searches and not any(c.type == stats_card.TYPE for c in cards):
            cards.append(CardRef(type=stats_card.TYPE, ref=stats_card.ref_of_user(user)))
        turn = await turns.write_turn(
            session,
            user_id=user.id,
            search_id=None,
            speaker="parley",
            kind="update",
            body=body,
            cards=cards,
            key=f"brief:{facts.day.isoformat()}",
            run_id=run_id,
        )
        if turn.run_id != run_id:
            # Today's brief was already written; this run only repeated it.
            await session.commit()
            return turn.id
        await record(
            session,
            user_id=user.id,
            actor="parley",
            verb=POSTED,
            run_id=run_id,
            data={"date": facts.day.isoformat(), "status": status, "turn_id": str(turn.id)},
        )
        await session.commit()
        return turn.id


async def todays_brief(
    session: AsyncSession, user: User, now: datetime | None = None
) -> Turn | None:
    """Today's brief in the recruiter's time zone, if it has been written."""
    day = local_date(user.rules.quiet_hours.tz, now)
    row = await session.scalar(
        select(Activity)
        .where(
            Activity.user_id == user.id,
            Activity.verb == POSTED,
            Activity.data["date"].astext == day.isoformat(),
        )
        .order_by(Activity.created_at.desc(), Activity.id.desc())
        .limit(1)
    )
    if row is None:
        return None
    try:
        turn_id = uuid.UUID(str(row.data.get("turn_id")))
    except ValueError:
        return None
    return await session.scalar(select(Turn).where(Turn.id == turn_id, Turn.user_id == user.id))


async def started_today(session: AsyncSession, user: User, now: datetime | None = None) -> bool:
    """The recruiter has written in the Today conversation since midnight, their time."""
    tz = user.rules.quiet_hours.tz
    found = await session.scalar(
        select(Turn.id)
        .where(
            Turn.user_id == user.id,
            Turn.search_id.is_(None),
            Turn.speaker == "you",
            Turn.created_at >= day_start(tz, now),
        )
        .limit(1)
    )
    return found is not None
