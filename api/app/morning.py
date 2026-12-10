"""The morning brief (`.docs/agent-runtime.md` section 2.4): written once a day per recruiter,
and what Today reads back.

Once the recruiter's `brief_at` has passed in their time zone, the day workflow writes the brief
into the Today conversation: two sentences on what changed and what needs them, with the
`needs` card and, when there's anything to count, the `stats` card.

Who is due (`due_query`): a recruiter whose `brief_at` has passed today, with no
`brief.requested` activity row for today's date, and with a search that's still open and
existed before this morning's `brief_at`.

1. `claim` records `brief.requested` with the local date, so the recruiter isn't due again
   today, even if the run fails. It has no wording, so the Activity screen doesn't show it.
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
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Date, DateTime, Interval, Select, Text, cast, exists, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, stats, turns
from app.activity import record
from app.agents import card_text
from app.agents.roles import PLANNER
from app.agents.runtime import (
    AgentLLM,
    Effort,
    RunContext,
    RunFinished,
    TextDelta,
    UserText,
    daily_tokens,
    run_agent,
)
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.db import get_sessionmaker
from app.settings import get_settings
from app.shapes import CardRef, Rules
from app.tables import Activity, Search, Turn, User

REQUESTED = "brief.requested"
POSTED = "brief.sent"
EFFORT: Effort = "high"
DEFAULT_TZ = Rules().quiet_hours.tz
DEFAULT_AT = Rules().brief_at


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
                Activity.user_id == User.id,
                Activity.verb == REQUESTED,
                Activity.data["date"].astext == cast(day, Text),
            ),
        )
        .order_by(User.id)
    )


async def claim(session: AsyncSession, user: User, now: datetime | None = None) -> date:
    """Record that today's summary is under way, in the claim's transaction."""
    rules = Rules.model_validate(user.rules)
    day = local_date(rules.quiet_hours.tz, now)
    await record(
        session, user_id=user.id, actor="system", verb=REQUESTED, data={"date": day.isoformat()}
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
    """Write the recruiter's brief into the Today conversation. Returns its turn's id."""
    from app.agents import context
    from app.agents.llm import default_llm

    model = llm or default_llm("chat")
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
        if await daily_tokens(session, user, tz, when) < get_settings().daily_tokens:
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
        cards = [c for c in ctx.cards if c.get("type") in (needs_card.TYPE, stats_card.TYPE)]
        if status != "done" or not body:
            body = plain_summary(facts)
            cards = []
        needs_entry = {"type": needs_card.TYPE, "ref": needs_card.ref_of(user)}
        if needs_entry not in cards:
            cards.insert(0, needs_entry)
        if facts.searches and not any(c["type"] == stats_card.TYPE for c in cards):
            cards.append({"type": stats_card.TYPE, "ref": stats_card.ref_of_user(user)})
        turn = await turns.write_turn(
            session,
            user_id=user.id,
            search_id=None,
            speaker="parley",
            kind="update",
            body=body,
            cards=[CardRef.model_validate(c) for c in cards],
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


# --- reading it back -------------------------------------------------------------------------


async def todays_brief(
    session: AsyncSession, user: User, now: datetime | None = None
) -> Turn | None:
    """Today's brief in the recruiter's time zone, if it has been written."""
    day = local_date(Rules.model_validate(user.rules).quiet_hours.tz, now)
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
    from app.checks import day_start

    tz = Rules.model_validate(user.rules).quiet_hours.tz
    found = await session.scalar(
        select(Turn.id)
        .where(
            Turn.user_id == user.id,
            Turn.search_id.is_(None),
            Turn.speaker == "you",
            Turn.created_at >= day_start(tz, now or datetime.now(UTC)),
        )
        .limit(1)
    )
    return found is not None
