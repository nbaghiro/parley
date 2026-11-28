"""A sourcing run (plan sections 7.3 and 8): the Sourcer on one live search, from the worker.

The source job claims a live search whose `next_source_at` has passed, moves `next_source_at`
to the next morning, and then calls `source(search_id)` after its own transaction commits, so a
run that takes a minute never holds the search's row lock.

The run:

1. Stops if the search isn't live any more, or has used today's token allowance (a notice says
   so, once a day).
2. Without a connected people search and with nobody waiting to be scored, it posts a notice in
   the search's conversation, once per search: connect People Data Labs or Apollo in Settings,
   or add people from LinkedIn. No model call is made.
3. Otherwise it runs the Sourcer, telling it who isn't scored yet and whether a people search is
   connected. The Sourcer scores, searches, scores what it found and shows the proposed people.
4. When the run showed a card or failed, its reply is saved in the search's conversation as a
   `sourcer` message. A run that found nobody new posts nothing, so a quiet morning doesn't
   fill the thread.

A large import leaves more people unscored than one run scores (`scorer.BATCH`). When a run
scores someone and people are still waiting, it sets `next_source_at` back to now and records
`more_to_score` on its `source.finished` row, so the next worker tick catches up. A catch-up
run scores the next batch directly, without the Sourcer and without searching the providers
again, and posts one message with the shortlist once nobody is left waiting. It stops at the
daily token allowance, and when a batch scores nobody (the model keeps failing), so it can't
loop. A recruiter asking for people (`search.source_requested`) ends the catch-up and the
next run is a full one.
"""

import uuid
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates
from app.agents import scorer
from app.agents.llm import default_llm
from app.agents.reply import context_block
from app.agents.roles import SOURCER
from app.agents.runtime import (
    AgentLLM,
    Msg,
    RunContext,
    RunFinished,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    day_start,
    run_agent,
)
from app.agents.scorer import BATCH
from app.cards import notice, people
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.providers.people import NAMES, connections_for
from app.settings import get_settings
from app.shapes import Rules
from app.tables import Candidate, Log, Message, Search, User

# The source job runs each live search once a day, early enough that the shortlist is ready
# before the recruiter's morning.
SOURCE_AT = clock(5, 0)

NO_PEOPLE_SEARCH = (
    "Parley can't look for people for this search yet: no people search is connected. Add a "
    "People Data Labs or Apollo key in Settings, or paste LinkedIn profiles, a profile PDF or a "
    "Recruiter export here."
)
RUN_FAILED = (
    "Parley couldn't finish looking for people for this search. It will try again tomorrow, or "
    "ask it to find people now."
)
CAUGHT_UP = "I've scored everyone you added. {clear} your bar."
DAILY_LIMIT = (
    "Parley has used today's allowance for this search, so it will look for people again tomorrow."
)


def next_morning(tz: str, now: datetime | None = None) -> datetime:
    """`SOURCE_AT` tomorrow in the recruiter's time zone, as an aware UTC datetime."""
    zone = ZoneInfo(tz)
    local = (now or datetime.now(UTC)).astimezone(zone)
    return datetime.combine(local.date() + timedelta(days=1), SOURCE_AT, tzinfo=zone).astimezone(
        UTC
    )


async def _noticed(
    session: AsyncSession, user: User, search: Search, kind: str, since: datetime | None
) -> bool:
    query = select(Log.id).where(
        Log.user_id == user.id,
        Log.verb == notice.RAISED,
        Log.subject == subject("search", search.id),
        Log.data["kind"].astext == kind,
    )
    if since is not None:
        query = query.where(Log.created_at >= since)
    return await session.scalar(query.limit(1)) is not None


async def _post_notice(
    session: AsyncSession,
    user: User,
    search: Search,
    *,
    level: notice.Level,
    text: str,
    kind: str,
    fix: notice.FixVerb | None = None,
    run_id: uuid.UUID | None = None,
    body: str = "",
    cards: list[dict[str, str]] | None = None,
) -> Message:
    raised = await notice.raise_notice(
        session,
        user,
        level=level,
        text=text,
        fix=fix,
        search_id=search.id,
        actor="sourcer",
        run_id=run_id,
        data={"kind": kind},
    )
    row = Message(
        user_id=user.id,
        search_id=search.id,
        channel="chat",
        speaker="sourcer",
        body=body,
        cards=[*(cards or []), {"type": notice.TYPE, "ref": notice.ref_of(raised)}],
    )
    session.add(row)
    await session.flush()
    return row


async def _catching_up(session: AsyncSession, user: User, search: Search) -> bool:
    """True when the last run left people waiting and asked to be continued, and the
    recruiter hasn't asked for a fresh search since."""
    where = (Log.user_id == user.id, Log.subject == subject("search", search.id))
    last = await session.scalar(
        select(Log)
        .where(*where, Log.verb == "source.finished")
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )
    if last is None or not last.data.get("more_to_score"):
        return False
    asked = await session.scalar(
        select(Log.id)
        .where(*where, Log.verb == "search.source_requested", Log.created_at >= last.created_at)
        .limit(1)
    )
    return asked is None


async def _more_to_score(
    session: AsyncSession, user: User, search: Search, tz: str, *, progressed: bool
) -> bool:
    """Whether to run again on the next tick: someone was scored this run, people are still
    waiting, and the day's allowance isn't used up."""
    if not progressed or search.status != "live":
        return False
    if await candidates.count_unscored(session, search) == 0:
        return False
    return await daily_tokens(session, user, search, tz) < get_settings().search_daily_tokens


def _clear(n: int) -> str:
    if n == 0:
        return "Nobody clears"
    return "1 person clears" if n == 1 else f"{n} people clear"


async def _catch_up(
    session: AsyncSession,
    user: User,
    search: Search,
    rows: list[Candidate],
    model: AgentLLM,
    tz: str,
) -> uuid.UUID | None:
    """Score the next batch of people waiting, without the Sourcer or a provider search."""
    run_id = uuid.uuid4()
    ctx = RunContext(
        session=session, user=user, search=search, run_id=run_id, role=SOURCER.name, llm=model
    )
    batch = await scorer.score_all(
        session,
        user,
        search,
        rows,
        model,
        spend=lambda task, usage: ctx.spend(task, usage, counts_toward_run=False),
        actor=SOURCER.name,
        run_id=run_id,
    )
    progressed = any(r.error is None for r in batch.results)
    more = await _more_to_score(session, user, search, tz, progressed=progressed)
    if more:
        search.next_source_at = datetime.now(UTC)
    posted: Message | None = None
    if progressed and await candidates.count_unscored(session, search) == 0:
        ref = people.ref_of(search, "proposed")
        shortlist = await people.card(session, search, "proposed", people.DEFAULT_LIMIT)
        posted = Message(
            user_id=user.id,
            search_id=search.id,
            channel="chat",
            speaker=SOURCER.speaker,
            body=CAUGHT_UP.format(clear=_clear(shortlist.counts.proposed)),
            cards=[{"type": people.TYPE, "ref": ref}],
        )
        session.add(posted)
        await session.flush()
    await write_log(
        session,
        user_id=user.id,
        actor=SOURCER.name,
        verb="source.finished",
        subject=subject("search", search.id),
        run_id=run_id,
        data={
            "status": "done",
            "catch_up": True,
            "scored": sum(1 for r in batch.results if r.error is None),
            "more_to_score": more,
            "message_id": str(posted.id) if posted else None,
        },
    )
    await session.commit()
    return posted.id if posted else None


def trigger_text(search: Search, connected: list[str], backlog: list[str]) -> str:
    lines = [f'Look for people for the search "{search.title}" and score them.']
    if connected:
        lines.append(f"People search: connected ({', '.join(connected)}).")
    else:
        lines.append("People search: not connected, so only score the people listed below.")
    if backlog:
        lines.append(f"Not scored yet: {', '.join(backlog)}")
    else:
        lines.append("Everyone already in the search is scored.")
    return "\n".join(lines)


async def source(search_id: uuid.UUID, *, llm: AgentLLM | None = None) -> uuid.UUID | None:
    """Run the Sourcer on the search. Returns the id of the message it posted, if any."""
    model = llm or default_llm()
    async with get_sessionmaker()() as session:
        search = await session.get(Search, search_id)
        if search is None or search.status != "live":
            return None
        user = await session.get(User, search.user_id)
        if user is None:
            return None
        tz = Rules.model_validate(user.rules).quiet_hours.tz

        if await daily_tokens(session, user, search, tz) >= get_settings().search_daily_tokens:
            if await _noticed(session, user, search, "source_daily_limit", day_start(tz)):
                return None
            row = await _post_notice(
                session, user, search, level="warning", text=DAILY_LIMIT, kind="source_daily_limit"
            )
            await session.commit()
            return row.id

        waiting = await candidates.unscored(session, search, BATCH)
        if waiting and await _catching_up(session, user, search):
            return await _catch_up(session, user, search, waiting, model, tz)

        connected = [NAMES[c.provider] for c in await connections_for(session, user)]
        backlog = [str(c.id) for c in waiting]
        if not connected and not backlog:
            if await _noticed(session, user, search, "no_people_search", None):
                return None
            row = await _post_notice(
                session,
                user,
                search,
                level="info",
                text=NO_PEOPLE_SEARCH,
                kind="no_people_search",
                fix="open_settings",
            )
            await session.commit()
            return row.id

        scored_before = await candidates.count_scored(session, search)
        run_id = uuid.uuid4()
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=run_id,
            role=SOURCER.name,
            llm=model,
            commit_steps=True,
        )
        system = [
            SystemBlock(SOURCER.system, cache=True),
            SystemBlock(context_block(user, search, datetime.now(UTC)), cache=True),
        ]
        history: list[Msg] = [UserText(trigger_text(search, connected, backlog))]
        body: list[str] = []
        finished: RunFinished | None = None
        async for event in run_agent(
            ctx, system=system, history=history, tools=list(SOURCER.tools), effort=SOURCER.effort
        ):
            if isinstance(event, TextDelta):
                body.append(event.text)
            elif isinstance(event, RunFinished):
                finished = event

        text = "".join(body).strip()
        # Notices a tool raised during the run (a refused key) go out with the reply.
        raised = (
            await session.scalars(
                select(Log)
                .where(Log.run_id == run_id, Log.verb == notice.RAISED)
                .order_by(Log.created_at, Log.id)
            )
        ).all()
        for entry in raised:
            ctx.cards.append({"type": notice.TYPE, "ref": notice.ref_of(entry)})
        posted: Message | None = None
        if finished is not None and finished.status != "done":
            posted = await _post_notice(
                session,
                user,
                search,
                level="warning",
                text=RUN_FAILED,
                kind="source_failed",
                run_id=run_id,
                body=text,
                cards=list(ctx.cards),
            )
        elif ctx.cards:
            posted = Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker=SOURCER.speaker,
                body=text,
                cards=list(ctx.cards),
            )
            session.add(posted)
            await session.flush()
        progressed = await candidates.count_scored(session, search) > scored_before
        more = await _more_to_score(session, user, search, tz, progressed=progressed)
        if more:
            # A large import: the next tick scores the next batch.
            search.next_source_at = datetime.now(UTC)
        await write_log(
            session,
            user_id=user.id,
            actor=SOURCER.name,
            verb="source.finished",
            subject=subject("search", search.id),
            run_id=run_id,
            data={
                "status": finished.status if finished else "error",
                "more_to_score": more,
                "message_id": str(posted.id) if posted else None,
            },
        )
        await session.commit()
        return posted.id if posted else None
