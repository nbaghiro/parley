"""Parley's turn in a chat (`.docs/agent-runtime.md` section 3.1).

`POST /api/chat` saves the recruiter's turn and starts `reply` as a background task that feeds a
queue; the route streams the queue as server-sent events. The run lives in its own task, so a
recruiter who closes the tab mid-reply still gets the finished turn saved.

1. **The thread's lock.** The run holds the thread's Postgres advisory lock for the whole turn,
   on a connection of its own (`thread_lock`). `turns.write_turn` takes the same lock, so a
   second chat turn in the thread, or an update a workflow posts, waits for this turn to finish
   and lands after it.
2. **The context** is built by `app.agents.context` in a fixed order, folding old turns into a
   summary when the thread gets long.
3. **The Planner runs** with streaming. Parley's turn (`speaker = 'parley'`) is written first so
   the stream can name it, then filled in: the streamed text becomes its body and every card a
   tool shows joins its `cards`. When the run fails or hits a limit, a sentence saying so ends
   the body. The run's outcome is one `run.finished` activity row with its tokens.
4. **After the commit**, the signals the turn queued are sent to the workflows. When a turn on
   Today changed a search, that search's thread gets one update line saying what changed.

Events, in order (each `data` is JSON):

    message  {"id", "speaker"}           the turn's id, once
    status   {"text"}                    progress, while a tool works
    text     {"delta"}                   text as it streams
    card     {"type", "ref", "key"}      a card added to the turn
    error    {"text"}                    the run failed or hit a limit
    done     {"id"}                      always last
"""

import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals, turns
from app.activity import tokens_today
from app.agents import card_text, context
from app.agents.engine import UserText
from app.agents.roles import PLANNER, Role
from app.agents.runtime import (
    AgentLLM,
    CardAdded,
    RunContext,
    RunFinished,
    RunInputs,
    StatusLine,
    TextDelta,
    run_agent,
)
from app.agents.tools.planner import holds_description
from app.cards import plan as plan_card
from app.cards.base import key_of
from app.db import get_engine, get_sessionmaker
from app.settings import get_settings
from app.shapes import CardRef, FileRef
from app.tables import Search, Turn, User

log = logging.getLogger("parley.agents")

Emit = Callable[[str, dict[str, str | None]], None]

FAILURES: dict[str, str] = {
    "error": "Parley couldn't finish this reply. Your message is saved, so you can try again.",
    "timeout": "This reply took too long and was stopped. Try again, or ask for something smaller.",
    "over_budget": (
        "This request needed more work than one reply allows, so Parley stopped. Try asking "
        "for it in smaller steps."
    ),
    "max_steps": (
        "This request needed more steps than one reply allows, so Parley stopped. Try asking "
        "for it in smaller steps."
    ),
    "refused": "Parley can't help with that request. Try rephrasing it, or ask about the search.",
}
DAILY_LIMIT = (
    "Parley has used today's allowance, so it will pick up again tomorrow. Your plan and "
    "messages are saved."
)


@contextlib.asynccontextmanager
async def thread_lock(
    user_id: uuid.UUID, search_id: uuid.UUID | None
) -> AsyncIterator[AsyncSession]:
    """A session on its own connection holding the thread's advisory lock until the block
    ends. Its commits don't release the lock, since it's held by the connection, not a
    transaction; and its own `write_turn` calls take the same lock again without waiting."""
    key = func.hashtextextended(turns.thread_key(user_id, search_id), 0)
    async with get_engine().connect() as conn:
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            await session.execute(select(func.pg_advisory_lock(key)))
            await session.commit()
            yield session
        finally:
            try:
                await session.rollback()
                await session.execute(select(func.pg_advisory_unlock(key)))
                await session.commit()
            except Exception:
                # A connection that can't unlock may still hold the lock: never reuse it.
                log.exception("releasing a thread lock failed")
                await conn.invalidate()
            finally:
                await session.close()


async def reply(
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    turn_id: uuid.UUID,
    llm: AgentLLM,
    emit: Emit,
    role: Role = PLANNER,
) -> uuid.UUID | None:
    """Run the Planner on the recruiter's turn `turn_id` and save Parley's turn. Emits the
    stream events through `emit`. Returns Parley's turn's id."""
    reply_id: uuid.UUID | None = None
    started: list[uuid.UUID] = []
    changed: dict[uuid.UUID, list[str]] = {}
    try:
        async with thread_lock(user_id, search_id) as session:
            try:
                changed = await _reply(
                    session,
                    user_id=user_id,
                    search_id=search_id,
                    turn_id=turn_id,
                    llm=llm,
                    emit=emit,
                    role=role,
                    started=started,
                )
            finally:
                reply_id = started[0] if started else None
        if reply_id is not None:
            await _tell_searches(user_id, search_id, reply_id, changed)
        return reply_id
    except Exception as e:  # never leave the stream hanging or the turn empty
        log.exception("chat reply failed", extra={"turn_id": str(turn_id)})
        if reply_id is not None:
            await _save_failure(reply_id, e)
        emit("error", {"text": FAILURES["error"]})
        return reply_id
    finally:
        emit("done", {"id": str(reply_id) if reply_id else None})


async def _reply(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    turn_id: uuid.UUID,
    llm: AgentLLM,
    emit: Emit,
    role: Role,
    started: list[uuid.UUID],
) -> dict[uuid.UUID, list[str]]:
    """Parley's turn, under the thread's lock. Appends the turn's id to `started` as soon as
    it's written, so a failure later can still be saved on it."""
    user = await session.get(User, user_id)
    search = await session.get(Search, search_id) if search_id else None
    recruiter = await session.get(Turn, turn_id)
    if user is None or recruiter is None or (search is not None and search.user_id != user.id):
        return {}
    row = await turns.write_turn(
        session, user_id=user.id, search_id=search_id, speaker="parley", kind="message", body=""
    )
    await session.commit()
    started.append(row.id)
    emit("message", {"id": str(row.id), "speaker": "parley"})

    cap = get_settings().daily_tokens
    tz = user.rules.quiet_hours.tz
    if await tokens_today(session, user.id, tz) >= cap:
        row.body = DAILY_LIMIT
        emit("error", {"text": row.body})
        await session.commit()
        return {}

    run_id = uuid.uuid4()
    row.run_id = run_id
    files = await context.attachments(user.id, recruiter)
    said = context.recruiter_text(recruiter, files)
    # A people CSV sent with the job description is imported as people, never kept in the brief.
    described = [f for f in files if holds_description(f)]
    ctx = RunContext(
        session=session,
        user=user,
        search=search,
        run_id=run_id,
        role=role.name,
        llm=llm,
        commit_steps=True,
        inputs=RunInputs(
            text=context.recruiter_text(recruiter, described),
            source_text="\n\n".join(f.text for f in described) or recruiter.body,
            files=[FileRef(key=f.key, name=f.name) for f in files],
            body=recruiter.body,
        ),
    )
    built = await context.build(
        session, user, search, llm, exclude=(row.id, recruiter.id), answering=recruiter, role=role
    )
    for usage in built.usage:
        await ctx.spend("summarise", usage)
    history = [*built.history, UserText(said)]

    body: list[str] = []
    finished: RunFinished | None = None
    # A card reference the model writes as text is taken out of the stream and shown as the
    # card it names, when that's clear (app.agents.card_text).
    refs = card_text.CardTextFilter()

    async def place(found: list[tuple[str, str]]) -> None:
        for card_type, label in found:
            card = await card_text.resolve(session, user, ctx.search or search, card_type, label)
            if card is None:
                continue
            entry = CardRef(type=card[0], ref=card[1])
            if entry not in ctx.cards:
                ctx.cards.append(entry)
                emit("card", {"type": card[0], "ref": card[1], "key": key_of(*card)})

    async for event in run_agent(
        ctx,
        system=built.system,
        history=history,
        tools=list(role.tools),
        effort=role.effort,
        retries=1,
    ):
        if isinstance(event, TextDelta):
            shown, found = refs.feed(event.text)
            if shown:
                body.append(shown)
                emit("text", {"delta": shown})
            await place(found)
        elif isinstance(event, CardAdded):
            emit(
                "card", {"type": event.type, "ref": event.ref, "key": key_of(event.type, event.ref)}
            )
        elif isinstance(event, StatusLine):
            emit("status", {"text": event.text})
        else:
            finished = event

    rest = refs.flush()
    if rest:
        body.append(rest)
        emit("text", {"delta": rest})
    text = card_text.tidy("".join(body))
    row.cards = list(ctx.cards)
    if search is None and ctx.search is not None:
        await _open_new_search(session, user, ctx.search)
    failure = None
    if finished is not None and finished.status != "done":
        failure = FAILURES[finished.status]
    elif await tokens_today(session, user.id, tz) >= cap:
        failure = DAILY_LIMIT
    if failure is not None:
        text = f"{text}\n\n{failure}".strip()
        emit("error", {"text": failure})
    row.body = text
    await session.commit()
    await signals.deliver(session)
    return ctx.changed


async def _open_new_search(session: AsyncSession, user: User, search: Search) -> None:
    """A search the Planner started from a Today message has its plan card in the Today thread
    only. Post it in the search's own thread too, so opening the search shows the plan."""
    await turns.write_turn(
        session,
        user_id=user.id,
        search_id=search.id,
        speaker="parley",
        kind="update",
        body=f"I wrote this plan for {search.title} from the description you pasted on Today. "
        "Change anything here, then start it when it looks right.",
        cards=[CardRef(type=plan_card.TYPE, ref=plan_card.ref_of(search))],
        key=f"plan:{search.id}",
    )


async def _tell_searches(
    user_id: uuid.UUID,
    thread: uuid.UUID | None,
    reply_id: uuid.UUID,
    changed: dict[uuid.UUID, list[str]],
) -> None:
    """One update line in each search a turn elsewhere changed, so the search's thread stays a
    complete history. Written after the turn's own lock is released."""
    others = {s: lines for s, lines in changed.items() if s != thread and lines}
    if not others:
        return
    where = "Today" if thread is None else "another search's thread"
    async with get_sessionmaker()() as session:
        for search_id, lines in others.items():
            await turns.write_turn(
                session,
                user_id=user_id,
                search_id=search_id,
                speaker="parley",
                kind="update",
                body=f"Asked from {where}: {' '.join(lines)}",
                key=f"elsewhere:{reply_id}:{search_id}",
            )
            await session.commit()


async def _save_failure(reply_id: uuid.UUID, error: Exception) -> None:
    """Say on the turn that it failed, in a fresh transaction."""
    try:
        async with get_sessionmaker()() as session:
            row = await session.get(Turn, reply_id)
            if row is None:
                return
            row.body = f"{row.body}\n\n{FAILURES['error']}".strip()
            await session.commit()
    except Exception:
        log.exception("saving a failed chat turn failed", extra={"error": str(error)})
