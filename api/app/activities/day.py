"""The day workflow's activities (`.docs/agent-runtime.md` section 2.4), one per job, each safe
to run twice on the same day:

- `brief`: the morning brief in the Today conversation, once per local date.
- `digest`: the daily digest email from the recruiter's own Gmail, once per local date.
- `quiet_searches`: a running search with no replies for a week gets a proposal to widen it.
- `skip_patterns`: when the recruiter skips most of the people a search proposes, a proposal
  to raise its fit line.
- `sweep`: the retention sweep for the recruiter's expired people and their files.

Proposals are `proposal` decisions asked by the day workflow, keyed so each is asked once, and
posted to the search's thread.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity

from app import decisions, morning, outreach, people, signals
from app.activities.common import email_recruiter, post, uid
from app.agents.llm import default_llm
from app.cards import proposal as proposal_card
from app.db import get_sessionmaker
from app.settings import get_settings
from app.shapes import Brief, CardRef, Rules
from app.tables import Activity, Candidate, Decision, Message, Search, User
from app.workflows.shared import DayIn

QUIET_DAYS = 7
# Proposing a higher fit line takes at least this many recent decisions, three in four skips.
SKIP_WINDOW = 12
SKIP_MIN = 8
LINE_STEP = 5


async def _user(session: AsyncSession, user_id: str) -> User | None:
    return await session.get(User, uid(user_id))


async def _open_searches(session: AsyncSession, user_id: uuid.UUID) -> list[Search]:
    rows = await session.scalars(
        select(Search).where(Search.user_id == user_id, Search.status.in_(("running", "paused")))
    )
    return list(rows.all())


@activity.defn(name="day.brief")
async def brief(inp: DayIn) -> str | None:
    async with get_sessionmaker()() as session:
        user = await _user(session, inp.user_id)
        if user is None or not await _open_searches(session, user.id):
            return None
        day = morning.local_date(Rules.model_validate(user.rules).quiet_hours.tz, inp.at)
        stamp = day.isoformat()

        async def has(verb: str) -> bool:
            found = await session.scalar(
                select(Activity.id).where(
                    Activity.user_id == user.id,
                    Activity.verb == verb,
                    Activity.data["date"].astext == stamp,
                )
            )
            return found is not None

        if await has(morning.POSTED):
            return None
        if not await has(morning.REQUESTED):
            await morning.claim(session, user, inp.at)
            await session.commit()
    turn_id = await morning.write(user.id, llm=default_llm("chat"), now=inp.at)
    return str(turn_id) if turn_id else None


@activity.defn(name="day.digest")
async def digest(inp: DayIn) -> bool:
    async with get_sessionmaker()() as session:
        user = await _user(session, inp.user_id)
        if user is None:
            return False
        facts = await morning.gather(session, user, inp.at)
        if not facts.searches:
            return False
        lines = [morning.plain_summary(facts), ""]
        lines += [f"{n.label}: {n.count}" for n in facts.needs if n.count]
        for s in facts.searches:
            lines.append(
                f"{s['title']}: {s['contacted']} contacted, {s['replied']} replied"
                + (f" ({s['reply_rate']}% reply rate)" if s["reply_rate"] is not None else "")
            )
        lines += ["", f"Open Parley: {get_settings().app_url.rstrip('/')}/"]
        sent = await email_recruiter(
            session,
            user,
            key=f"digest:{facts.day.isoformat()}",
            subject=f"Parley, {facts.day.strftime('%A %-d %B')}",
            body="\n".join(lines) + "\n",
        )
        await session.commit()
        return sent


async def _propose(
    session: AsyncSession,
    user: User,
    search: Search,
    *,
    key: str,
    change: dict[str, object],
    why: str,
    lead: str,
) -> str:
    d = await decisions.ask(
        session,
        user_id=user.id,
        kind="proposal",
        workflow_id=signals.day_workflow(user.id),
        key=key,
        search_id=search.id,
        payload={"change": change, "why": why},
    )
    await post(
        session,
        user_id=user.id,
        search_id=search.id,
        body=lead,
        cards=[CardRef(type="proposal", ref=proposal_card.ref_of(d))],
        key=f"proposal:{d.id}",
    )
    return str(d.id)


@activity.defn(name="day.quiet_searches")
async def quiet_searches(inp: DayIn) -> list[str]:
    """Running searches with emails out and no reply for a week: propose a lower fit line, so
    Parley reaches more people."""
    quiet = outreach.sequence_day(QUIET_DAYS)
    asked: list[str] = []
    async with get_sessionmaker()() as session:
        user = await _user(session, inp.user_id)
        if user is None:
            return []
        for search in await _open_searches(session, user.id):
            if search.status != "running" or search.started_at is None:
                continue
            if search.started_at > inp.at - quiet:
                continue
            in_search = Message.candidate_id.in_(
                select(Candidate.id).where(Candidate.search_id == search.id)
            )
            last_in = await session.scalar(
                select(func.max(Message.sent_at)).where(in_search, Message.direction == "in")
            )
            sent = await session.scalar(
                select(func.count())
                .select_from(Message)
                .where(in_search, Message.direction == "out", Message.status == "sent")
            )
            anchor = last_in or search.started_at
            if not sent or anchor > inp.at - quiet:
                continue
            line = Brief.model_validate(search.brief).line.value
            change: dict[str, object] = {"line": max(line - LINE_STEP, 0)} if line > 50 else {}
            emails = "email" if sent == 1 else "emails"
            why = f"No replies in {QUIET_DAYS} days after {sent} {emails}." + (
                f" Lowering the fit line to {line - LINE_STEP} lets Parley reach more people."
                if change
                else " Consider rewriting the intro or widening the criteria."
            )
            asked.append(
                await _propose(
                    session,
                    user,
                    search,
                    key=f"quiet:{search.id}:{anchor.date().isoformat()}",
                    change=change,
                    why=why,
                    lead=f"{search.title} has gone quiet: nobody has replied in {QUIET_DAYS} days.",
                )
            )
        await session.commit()
    return asked


@activity.defn(name="day.skip_patterns")
async def skip_patterns(inp: DayIn) -> list[str]:
    """When most of the people a search proposed were skipped, propose a higher fit line."""
    asked: list[str] = []
    async with get_sessionmaker()() as session:
        user = await _user(session, inp.user_id)
        if user is None:
            return []
        for search in await _open_searches(session, user.id):
            recent = (
                await session.scalars(
                    select(Decision)
                    .where(
                        Decision.search_id == search.id,
                        Decision.kind == "person",
                        Decision.status == "resolved",
                    )
                    .order_by(Decision.resolved_at.desc())
                    .limit(SKIP_WINDOW)
                )
            ).all()
            skipped = sum(1 for d in recent if not (d.answer or {}).get("approve"))
            if len(recent) < SKIP_MIN or skipped * 4 < len(recent) * 3:
                continue
            line = Brief.model_validate(search.brief).line.value
            if line >= 95:
                continue
            higher = min(line + LINE_STEP, 95)
            asked.append(
                await _propose(
                    session,
                    user,
                    search,
                    key=f"skips:{search.id}:{recent[0].id}",
                    change={"line": higher},
                    why=(
                        f"You skipped {skipped} of the last {len(recent)} people Parley "
                        f"proposed. A fit line of {higher} shows you fewer like them."
                    ),
                    lead=f"Most of the people proposed for {search.title} were skipped.",
                )
            )
        await session.commit()
    return asked


@activity.defn(name="day.sweep")
async def sweep(inp: DayIn) -> int:
    async with get_sessionmaker()() as session:
        gone = await people.sweep(session, uid(inp.user_id), inp.at)
        await session.commit()
        return gone


ACTIVITIES = [brief, digest, quiet_searches, skip_patterns, sweep]
