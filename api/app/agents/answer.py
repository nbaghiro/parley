"""A reply run (plan sections 2, 7.3 and 8, M5): read a candidate's reply and draft the answer.

The reply job in the worker picks up every recorded reply, by email or LinkedIn, that hasn't
been read since the last `reply.reset` (`due_query`). Claiming writes `reply.requested`, which
takes the reply out of the due set; `answer(reply_id)` runs after the claim commits. A request
that comes to nothing (no `reply.classified` or `reply.failed`) within `replies.STALE_READ`
is taken as lost, say to a worker restart in the middle of a run, and the reply is due again.
When the run fails in a way it didn't plan for, `answer` still records `reply.failed` with the
Read again notice, so the reply never drops out of What needs you.

The due replies are taken in turns across recruiters (each recruiter's oldest first, then
their second oldest, and so on), so one recruiter with many replies doesn't hold up the rest.

The run:

1. Reads the reply (`app.agents.classify`, structured output at effort `low`) and applies what
   it says (`app.replies.apply_classification`): the intent is stored on the row, an opt-out
   blocks and declines, a decline declines, a hand-off rule hands the person to the recruiter,
   and interest moves them to `interested`.
2. When the reply wants an answer (interested, a question, not now), came from the candidate's
   own address and nobody has taken the conversation over, runs the Writer with the reply, the
   thread and the role. The Writer drafts an answer (`draft_answer`) and shows the reply card,
   or hands the conversation over.
3. Posts the outcome in the search's conversation as a `writer` message carrying the reply card.

Nothing is sent: the recruiter sends the answer from the reply card, and the worker sends it
after the send checks.

**A rewrite** (`rewrite`): the recruiter asks in chat for a different answer ("make the answer to
Fatima shorter"). The Planner's `rewrite_answer` tool runs the Writer there and then, inside the
Planner's run, with the reply, the answer as it stands and the recruiter's instructions
(`<asked>`). The Writer has only `draft_answer` and `show_reply`, so it replaces the answer's
text through `app.replies.save_answer`, the same function the reply card's Edit uses, and can't
hand the person over or touch anything else. The reply isn't read again.

When the reply can't be read (the model fails), a notice with Read again is posted with the
reply card, and the reply counts in What needs you, so the recruiter can read it themselves.
Read again (`read_again` on the notice) writes `reply.reset`, and the next tick reads it again.

A search that has used today's token allowance waits for tomorrow, as the Writer's other runs do:
the claim writes `reply.deferred` with `retry_at` (midnight in the recruiter's time zone) and
the reply stays out of the due set until then, so it doesn't take a place in every tick.
"""

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from typing import Any, get_args
from zoneinfo import ZoneInfo

from sqlalchemy import (
    TIMESTAMP,
    ColumnElement,
    Select,
    String,
    cast,
    exists,
    func,
    literal,
    literal_column,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import replies, scoring
from app.agents.classify import classify
from app.agents.llm import default_llm
from app.agents.reply import context_block
from app.agents.roles import WRITER
from app.agents.runtime import (
    AgentLLM,
    LLMError,
    Msg,
    RunContext,
    RunFinished,
    RunStatus,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    run_agent,
    run_subject,
)
from app.agents.write import post_notice
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.settings import get_settings
from app.shapes import Brief, Profile, Rules
from app.tables import Candidate, Log, Message, Search, User

log = logging.getLogger("parley.answer")

DAILY_LIMIT = (
    "Parley has used today's allowance for this search, so it will read new replies tomorrow. "
    "They're in each person's conversation in the meantime."
)
THREAD_LIMIT = 12


def due_query(now: datetime | None = None) -> Select[Any]:
    """Recorded replies that haven't been read since the last Read again: never asked about, or
    asked about more than `STALE_READ` ago with nothing to show for it, and not deferred to a
    later day. Taken in turns across recruiters, then oldest first."""
    at: Any = now if now is not None else func.now()
    requested, reset, outcome, deferred = aliased(Log), aliased(Log), aliased(Log), aliased(Log)
    subj = literal("message:") + cast(Message.id, String)
    since = func.coalesce(
        select(func.max(reset.created_at))
        .where(reset.subject == subj, reset.verb == replies.RESET)
        .correlate(Message)
        .scalar_subquery(),
        literal_column("'-infinity'::timestamptz"),
    )
    read: ColumnElement[bool] = exists().where(
        outcome.subject == subj,
        outcome.verb.in_((replies.CLASSIFIED, replies.FAILED)),
        outcome.created_at > since,
    )
    in_flight: ColumnElement[bool] = exists().where(
        requested.subject == subj,
        requested.verb == replies.REQUESTED,
        requested.created_at > since,
        requested.created_at > at - replies.STALE_READ,
    )
    waiting: ColumnElement[bool] = exists().where(
        deferred.subject == subj,
        deferred.verb == replies.DEFERRED,
        cast(deferred.data["retry_at"].astext, TIMESTAMP(timezone=True)) > at,
    )
    turns = (
        select(
            Message.id.label("id"),
            func.row_number()
            .over(partition_by=Message.user_id, order_by=(Message.created_at, Message.id))
            .label("turn"),
        )
        .where(
            Message.speaker == "candidate",
            Message.channel.in_(replies.REPLY_CHANNELS),
            Message.candidate_id.is_not(None),
            ~read,
            ~in_flight,
            ~waiting,
        )
        .subquery()
    )
    return (
        select(Message)
        .join(turns, turns.c.id == Message.id)
        .order_by(turns.c.turn, Message.created_at, Message.id)
    )


def next_day(tz: str, now: datetime | None = None) -> datetime:
    """Midnight tonight in `tz`, when today's allowance starts again."""
    zone = ZoneInfo(tz)
    local = (now or datetime.now(UTC)).astimezone(zone)
    return datetime.combine(local.date() + timedelta(days=1), clock(0), tzinfo=zone)


async def _noticed_today(session: AsyncSession, user: User, search: Search, tz: str) -> bool:
    from app.agents.runtime import day_start
    from app.cards import notice

    found = await session.scalar(
        select(Log.id)
        .where(
            Log.user_id == user.id,
            Log.verb == notice.RAISED,
            Log.subject == subject("search", search.id),
            Log.data["kind"].astext == "reply_daily_limit",
            Log.created_at >= day_start(tz),
        )
        .limit(1)
    )
    return found is not None


async def claim(session: AsyncSession, reply: Message) -> uuid.UUID | None:
    """Record that the reply is being read, in the claim's transaction. Returns None when the
    search has used today's allowance, deferring the reply to tomorrow (`reply.deferred`)."""
    c = await session.get(Candidate, reply.candidate_id) if reply.candidate_id else None
    search = await session.get(Search, c.search_id) if c else None
    user = await session.get(User, reply.user_id)
    if c is None or search is None or user is None:
        return None
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    if await daily_tokens(session, user, search, tz) >= get_settings().search_daily_tokens:
        if not await _noticed_today(session, user, search, tz):
            await post_notice(
                session,
                user,
                search,
                level="warning",
                text=DAILY_LIMIT,
                kind="reply_daily_limit",
                actor="worker",
            )
        await write_log(
            session,
            user_id=user.id,
            actor="worker",
            verb=replies.DEFERRED,
            subject=subject("message", reply.id),
            data={
                "candidate_id": str(c.id),
                "search_id": str(search.id),
                "retry_at": next_day(tz).isoformat(),
            },
        )
        return None
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb=replies.REQUESTED,
        subject=subject("message", reply.id),
        data={"candidate_id": str(c.id), "search_id": str(search.id)},
    )
    return reply.id


async def thread_of(session: AsyncSession, c: Candidate, *, until: Message) -> list[dict[str, str]]:
    """The emails and notes with the candidate up to the reply, oldest first."""
    rows = (
        await session.scalars(
            select(Message)
            .where(
                Message.candidate_id == c.id,
                Message.channel.in_(("email", "linkedin")),
                Message.created_at <= until.created_at,
                Message.id != until.id,
                (Message.speaker == "candidate") | (Message.status == "sent"),
            )
            .order_by(Message.created_at.desc())
            .limit(THREAD_LIMIT)
        )
    ).all()
    out = []
    for m in reversed(rows):
        out.append(
            {
                "from": "candidate" if m.speaker == "candidate" else "recruiter",
                "channel": m.channel,
                "subject": m.subject or "",
                "body": m.body[:2000],
            }
        )
    return out


def _role_text(brief: Brief) -> str:
    role = brief.role.value
    at = f" at {role.company}" if role.company else ""
    where = f", {role.location}" if role.location else ""
    return f"{role.title or 'A role'}{at}{where}"


async def _post(
    session: AsyncSession,
    user: User,
    search: Search,
    reply: Message,
    *,
    body: str,
    cards: list[dict[str, str]] | None = None,
) -> Message:
    card = {"type": "reply", "ref": f"message:{reply.id}"}
    row = Message(
        user_id=user.id,
        search_id=search.id,
        channel="chat",
        speaker=WRITER.speaker,
        body=body,
        cards=[card, *[c for c in (cards or []) if c != card]],
    )
    session.add(row)
    await session.flush()
    return row


def _outcome_line(c: Candidate, reading: replies.Reading, other: str | None = None) -> str:
    first = replies.first_name(c.name)
    if other:
        return (
            f"A reply on the thread with {first} came from {other}, not from {first}'s address, "
            "so I haven't acted on it or drafted an answer. It's yours to read and decide on."
        )
    if reading.intent == "opt_out":
        return (
            f"{first} asked not to be contacted again, so I added them to your never-contact "
            "list and stopped everything to them."
        )
    if reading.intent == "decline":
        return f"{first} isn't interested, so I've marked them declined and stopped the follow-ups."
    if reading.handoff:
        return f"{first} {reading.handoff}, so this one is yours. I haven't drafted an answer."
    if c.stage == "handed_off":
        return f"{first} replied. You took this conversation over, so I haven't drafted an answer."
    return f"{first} replied."


async def _failed(
    session: AsyncSession,
    user: User,
    c: Candidate,
    search: Search,
    reply: Message,
    run_id: uuid.UUID,
    error: str,
) -> Message:
    """Reading the reply failed: say so with Read again, and the reply waits on the recruiter."""
    await write_log(
        session,
        user_id=user.id,
        actor=WRITER.name,
        verb=replies.FAILED,
        subject=subject("message", reply.id),
        run_id=run_id,
        data={"error": error, "candidate_id": str(c.id), "search_id": str(search.id)},
    )
    return await post_notice(
        session,
        user,
        search,
        level="warning",
        text=f"Parley couldn't read {replies.first_name(c.name)}'s reply. You can read it and "
        "answer yourself, or try again.",
        kind="reply_failed",
        fix="read_again",
        cards=[{"type": "reply", "ref": f"message:{reply.id}"}],
        run_id=run_id,
        data={"reply_id": str(reply.id), "candidate_id": str(c.id)},
    )


async def answer(reply_id: uuid.UUID, *, llm: AgentLLM | None = None) -> uuid.UUID | None:
    """Read the reply and draft its answer. Returns the id of the conversation message posted.

    A run that fails in a way `_answer` doesn't handle (a database error, a bug) is still
    recorded: an unread reply gets `reply.failed` and the Read again notice; one already read
    keeps its intent, so it waits on the recruiter either way."""
    try:
        return await _answer(reply_id, llm=llm)
    except Exception as e:
        log.exception("reading reply %s failed", reply_id)
        return await _record_crash(reply_id, f"{type(e).__name__}: {e}"[:500])


async def _record_crash(reply_id: uuid.UUID, error: str) -> uuid.UUID | None:
    async with get_sessionmaker()() as session:
        reply = await session.get(Message, reply_id)
        user = await session.get(User, reply.user_id) if reply else None
        found = await replies.owned_reply(session, user, reply_id) if user and reply else None
        if reply is None or user is None or found is None:
            return None
        _, c, search = found
        run_id = uuid.uuid4()
        if reply.intent is not None:
            # Read, then the answer failed: the reply card offers to write one.
            await write_log(
                session,
                user_id=user.id,
                actor=WRITER.name,
                verb=replies.FINISHED,
                subject=subject("message", reply.id),
                run_id=run_id,
                data={
                    "status": "error",
                    "error": error,
                    "drafted": False,
                    "intent": reply.intent,
                    "candidate_id": str(c.id),
                    "search_id": str(search.id),
                },
            )
            await session.commit()
            return None
        posted = await _failed(session, user, c, search, reply, run_id, error)
        await session.commit()
        return posted.id


async def _answer(reply_id: uuid.UUID, *, llm: AgentLLM | None = None) -> uuid.UUID | None:
    model = llm or default_llm()
    async with get_sessionmaker()() as session:
        reply = await session.get(Message, reply_id)
        user = await session.get(User, reply.user_id) if reply else None
        found = await replies.owned_reply(session, user, reply_id) if user and reply else None
        if reply is None or user is None or found is None:
            return None
        _, c, search = found
        brief = Brief.model_validate(search.brief)
        run_id = uuid.uuid4()
        first = replies.first_name(c.name)
        thread = await thread_of(session, c, until=reply)

        rules = replies.handoff_rules(user, search)
        try:
            reading, usage = await classify(
                model,
                role=_role_text(brief),
                candidate=c.name,
                thread=thread,
                reply=reply.body,
                rules=rules,
            )
        except (LLMError, ValueError) as e:
            posted = await _failed(session, user, c, search, reply, run_id, str(e))
            await session.commit()
            return posted.id
        await write_log(
            session,
            user_id=user.id,
            actor=WRITER.name,
            verb="run.structured",
            subject=run_subject(user, search),
            run_id=run_id,
            data={"task": "classify", "usage": usage.as_dict(), "tokens": usage.total},
        )
        await replies.apply_classification(
            session, user, reply, c, search, reading, actor=WRITER.name, run_id=run_id
        )
        # What the reply said is kept even if drafting the answer fails after this.
        await session.commit()
        await session.refresh(c)
        other = await replies.other_sender(session, reply)

        wants_answer = (
            other is None
            and reading.intent in replies.ANSWERED_INTENTS
            and not reading.handoff
            and c.stage not in ("declined", "handed_off")
            and search.status != "closed"
        )
        if not wants_answer:
            posted = await _post(
                session, user, search, reply, body=_outcome_line(c, reading, other)
            )
            await _finished(session, user, c, search, reply, run_id, posted, "done", drafted=False)
            await session.commit()
            return posted.id

        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=run_id,
            role=WRITER.name,
            llm=model,
            commit_steps=True,
            inputs={"reply_id": str(reply.id), "candidate_id": str(c.id)},
        )
        system = [
            SystemBlock(WRITER.system, cache=True),
            SystemBlock(context_block(user, search, datetime.now(UTC)), cache=True),
        ]
        history: list[Msg] = [UserText(trigger_text(user, brief, c, reply, reading, thread))]
        body: list[str] = []
        finished: RunFinished | None = None
        async for event in run_agent(
            ctx, system=system, history=history, tools=list(WRITER.tools), effort=WRITER.effort
        ):
            if isinstance(event, TextDelta):
                body.append(event.text)
            elif isinstance(event, RunFinished):
                finished = event
        status = finished.status if finished else "error"
        await session.refresh(c)
        drafted = await replies.answer_for(session, reply) is not None
        text = "".join(body).strip() if status == "done" else ""
        if not text:
            text = (
                f"{first} replied. I couldn't draft an answer, so it's yours to write or hand back."
                if not drafted and c.stage != "handed_off"
                else _outcome_line(c, reading)
            )
        posted = await _post(session, user, search, reply, body=text, cards=list(ctx.cards))
        await _finished(session, user, c, search, reply, run_id, posted, status, drafted=drafted)
        await session.commit()
        return posted.id


def trigger_text(
    user: User,
    brief: Brief,
    c: Candidate,
    reply: Message,
    reading: replies.Reading,
    thread: list[dict[str, str]],
    *,
    asked: dict[str, Any] | None = None,
) -> str:
    role = brief.role.value
    profile = Profile.model_validate(c.profile)
    first_name = user.name.split()[0] if user.name.split() else user.name
    lead = (
        f"The recruiter asked for a new version of the answer to {c.name}'s reply. Write it "
        "with draft_answer, then show the reply card."
        if asked is not None
        else f"{c.name} replied"
        + (" on LinkedIn" if reply.channel == "linkedin" else "")
        + ". Draft the answer for the recruiter to send, or hand it over."
    )
    return "\n".join(
        [
            lead,
            "<role>"
            + json.dumps(
                {
                    "title": role.title,
                    "company": role.company,
                    "location": role.location,
                    "salary": role.salary,
                    "recruiter": first_name,
                }
            )
            + "</role>",
            "<candidate>"
            + json.dumps(
                {
                    "id": str(c.id),
                    "name": c.name,
                    "title": profile.title,
                    "company": profile.company,
                    "stage": c.stage,
                    "fit": scoring.score(c.stage, c.verdicts, brief).fit,
                }
            )
            + "</candidate>",
            f"<thread>{json.dumps(thread)}</thread>",
            "<reply>"
            + json.dumps(
                {
                    "id": str(reply.id),
                    "channel": replies.answer_channel(reply),
                    "subject": reply.subject or "",
                    "body": reply.body,
                    "intent": reading.intent,
                    "summary": reading.summary,
                }
            )
            + "</reply>",
            *([f"<asked>{json.dumps(asked)}</asked>"] if asked is not None else []),
        ]
    )


# The Writer's tools on a rewrite: it rewrites the answer and shows it, nothing else.
REWRITE_TOOLS = ("draft_answer", "show_reply")


@dataclass(frozen=True)
class Rewritten:
    status: RunStatus
    # What the Writer said about the new version, for the Planner to pass on.
    text: str
    tokens: int
    error: str | None


async def rewrite(
    outer: RunContext, reply: Message, c: Candidate, search: Search, instructions: str
) -> Rewritten:
    """Run the Writer on the answer to `reply` with the recruiter's instructions, inside
    `outer` (the Planner's run): same session and model, its own `run_id` and trace. The
    caller checks the reply is open and has been read. Cards the Writer shows join the
    Planner's reply, and its tokens count against the Planner's run as well as the day."""
    session, user = outer.session, outer.user
    brief = Brief.model_validate(search.brief)
    thread = await thread_of(session, c, until=reply)
    read = await replies.classification(session, reply)
    intent: replies.Intent = next(
        (known for known in get_args(replies.Intent) if known == reply.intent), "question"
    )
    reading = replies.Reading(
        intent=intent,
        summary=str(read.data.get("summary") or "") if read else "",
        handoff=None,
    )
    current = await replies.answer_for(session, reply)
    asked: dict[str, Any] = {
        "again": True,
        "instructions": instructions.strip(),
        "current": {"subject": current.subject or "", "body": current.body}
        if current is not None
        else None,
    }
    ctx = RunContext(
        session=session,
        user=user,
        search=search,
        run_id=uuid.uuid4(),
        role=WRITER.name,
        llm=outer.llm,
        inputs={"reply_id": str(reply.id), "candidate_id": str(c.id), "rewrite": True},
    )
    system = [
        SystemBlock(WRITER.system, cache=True),
        SystemBlock(context_block(user, search, datetime.now(UTC)), cache=True),
    ]
    history: list[Msg] = [
        UserText(trigger_text(user, brief, c, reply, reading, thread, asked=asked))
    ]
    tools = [t for t in WRITER.tools if t.name in REWRITE_TOOLS]
    body: list[str] = []
    finished: RunFinished | None = None
    async for event in run_agent(
        ctx, system=system, history=history, tools=tools, effort=WRITER.effort
    ):
        if isinstance(event, TextDelta):
            body.append(event.text)
        elif isinstance(event, RunFinished):
            finished = event
    for card in ctx.cards:
        outer.show(card["type"], card["ref"])
    if finished is None:
        return Rewritten("error", "", 0, "The Writer's run ended without finishing.")
    outer.spent += finished.tokens
    return Rewritten(finished.status, "".join(body).strip(), finished.tokens, finished.error)


async def _finished(
    session: AsyncSession,
    user: User,
    c: Candidate,
    search: Search,
    reply: Message,
    run_id: uuid.UUID,
    posted: Message,
    status: str,
    *,
    drafted: bool,
) -> None:
    await write_log(
        session,
        user_id=user.id,
        actor=WRITER.name,
        verb=replies.FINISHED,
        subject=subject("message", reply.id),
        run_id=run_id,
        data={
            "status": status,
            "drafted": drafted,
            "intent": reply.intent,
            "candidate_id": str(c.id),
            "search_id": str(search.id),
            "message_id": str(posted.id),
        },
    )
