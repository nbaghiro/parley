"""Parley's reply to a recruiter's chat message (plan sections 6 and 7.3).

`POST /api/messages` saves the recruiter's message and starts `reply` as a background task that
feeds a queue; the route streams the queue as server-sent events. The run lives in its own
task, so a recruiter who closes the tab mid-reply still gets the finished reply saved.

The reply is one `message` row (speaker `planner`, channel `chat`). It's created and committed
first, so the stream can name it, then filled in as the Planner runs: the streamed text becomes
its body and every card a tool shows joins its `cards`. When the run fails or hits a limit, a
`notice` explains what happened and joins the cards, so the thread shows it after a reload too.

Events, in order (each `data` is JSON):

    message  {"id", "speaker"}           the reply's id, once
    status   {"text"}                    progress, while a tool works
    text     {"delta"}                   reply text as it streams
    card     {"type", "ref", "key"}      a card added to the reply
    error    {"text", "notice"}          the run failed or hit a limit; `notice` is its card key,
                                         or null when not even the notice could be saved
    done     {"id"}                      always last
"""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.roles import PLANNER, Role
from app.agents.runtime import (
    AgentLLM,
    AssistantTurn,
    CardAdded,
    Msg,
    RunContext,
    RunFinished,
    StatusLine,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    run_agent,
)
from app.cards import notice
from app.cards import plan as plan_card
from app.cards.base import key_of
from app.db import get_sessionmaker
from app.providers import storage
from app.settings import get_settings
from app.shapes import Brief, Rules, dump
from app.tables import Message, Search, User

log = logging.getLogger("parley.agents")

THREAD_LIMIT = 40
Event = dict[str, Any]
Emit = Callable[[str, dict[str, Any]], None]

NOTICES: dict[str, tuple[notice.Level, str, notice.FixVerb | None]] = {
    "error": (
        "error",
        "Parley couldn't finish this reply. Your message is saved, so you can try again.",
        "retry",
    ),
    "timeout": (
        "error",
        "This reply took too long and was stopped. Try again, or ask for something smaller.",
        "retry",
    ),
    "over_budget": (
        "warning",
        "This request needed more work than one reply allows, so Parley stopped. Try asking "
        "for it in smaller steps.",
        None,
    ),
    "max_steps": (
        "warning",
        "This request needed more steps than one reply allows, so Parley stopped. Try asking "
        "for it in smaller steps.",
        None,
    ),
    "refused": (
        "warning",
        "Parley can't help with that request. Try rephrasing it, or ask about the search.",
        None,
    ),
}


def daily_limit_text(search: Search | None) -> str:
    where = "this search" if search is not None else "the Today conversation"
    return (
        f"Parley has used today's allowance for {where}, so it will pick up again tomorrow. "
        "Your plan and messages are saved."
    )


def _cards_line(cards: list[dict[str, str]]) -> str:
    return " ".join(
        f"[Showed the {c.get('type', 'unknown')} card for {c.get('ref', '')}]" for c in cards
    )


def _attachments(user_id: uuid.UUID, message: Message) -> list[storage.StoredFile]:
    found = []
    for card in message.cards:
        if card.get("type") == "file":
            key = str(card.get("ref", "")).removeprefix("file:")
            stored = storage.get(user_id, key)
            if stored is not None:
                found.append(stored)
    return found


CSV_PREVIEW_LINES = 6


def _csv_preview(f: storage.StoredFile) -> str:
    """A CSV is shown by its first lines and size, not whole: an export of a few hundred people
    would fill the model's context. `import_candidates` reads the whole file from storage."""
    lines = f.text.splitlines()
    rows = max(0, len([ln for ln in lines if ln.strip()]) - 1)
    head = "\n".join(lines[:CSV_PREVIEW_LINES])
    return f'Attached file "{f.name}" (a CSV export, about {rows} rows). Its first lines:\n{head}'


def recruiter_text(user_id: uuid.UUID, message: Message, *, with_files: bool) -> str:
    parts = [message.body.strip()] if message.body.strip() else []
    for f in _attachments(user_id, message):
        pages = f" ({f.pages} pages)" if f.pages and f.pages > 1 else ""
        if with_files and f.content_type == "text/csv":
            parts.append(_csv_preview(f))
        elif with_files:
            parts.append(f'Attached file "{f.name}"{pages}:\n{f.text}')
        else:
            parts.append(f'[Attached file "{f.name}"]')
    return "\n\n".join(parts)


async def thread_history(
    session: AsyncSession,
    user: User,
    search_id: uuid.UUID | None,
    *,
    exclude: tuple[uuid.UUID, ...] = (),
) -> list[Msg]:
    """The thread as the model sees it: the last `THREAD_LIMIT` chat messages, oldest first,
    starting with a recruiter message. Attachments are named, not included: the caller adds
    the newest recruiter message with its files' text."""
    where = Message.search_id == search_id if search_id else Message.search_id.is_(None)
    rows = list(
        (
            await session.scalars(
                select(Message)
                .where(
                    Message.user_id == user.id,
                    Message.channel == "chat",
                    Message.id.not_in(exclude),
                    where,
                )
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(THREAD_LIMIT)
            )
        ).all()
    )
    rows.reverse()
    while rows and rows[0].speaker != "user":
        rows.pop(0)
    history: list[Msg] = []
    for m in rows:
        if m.speaker == "user":
            history.append(UserText(recruiter_text(user.id, m, with_files=False)))
        else:
            text = "\n\n".join(p for p in (m.body.strip(), _cards_line(m.cards)) if p)
            if text:
                history.append(AssistantTurn(text))
    return history


def context_block(user: User, search: Search | None, now: datetime) -> str:
    rules = Rules.model_validate(user.rules)
    lines = [
        "# The recruiter",
        f"Name: {user.name}",
        f"Today: {now.date().isoformat()}",
        "Rules: " + json.dumps(dump(rules), sort_keys=True),
        "",
        "# This conversation",
    ]
    if search is None:
        lines.append(
            "The Today conversation, not tied to a search. If the recruiter pastes a job "
            "description here, write_brief creates a search for it."
        )
    else:
        brief = Brief.model_validate(search.brief)
        lines += [
            f'Search "{search.title}" (id {search.id}), status {search.status}.',
            "Brief: " + json.dumps(dump(brief), sort_keys=True),
        ]
    return "\n".join(lines)


async def reply(
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    message_id: uuid.UUID,
    llm: AgentLLM,
    emit: Emit,
    role: Role = PLANNER,
) -> uuid.UUID | None:
    """Run the Planner on the recruiter's message `message_id` and save its reply. Emits the
    stream events through `emit`. Returns the reply's id."""
    maker = get_sessionmaker()
    reply_id: uuid.UUID | None = None
    try:
        async with maker() as session:
            user = await session.get(User, user_id)
            search = await session.get(Search, search_id) if search_id else None
            recruiter = await session.get(Message, message_id)
            if user is None or recruiter is None:
                return None
            row = Message(
                user_id=user.id,
                search_id=search_id,
                channel="chat",
                speaker=role.speaker,
                body="",
            )
            session.add(row)
            await session.commit()
            reply_id = row.id
            emit("message", {"id": str(row.id), "speaker": role.speaker})

            settings = get_settings()
            rules = Rules.model_validate(user.rules)
            tz = rules.quiet_hours.tz
            cap = settings.search_daily_tokens
            if await daily_tokens(session, user, search, tz) >= cap:
                await _notice_reply(
                    session,
                    user,
                    row,
                    search,
                    recruiter.id,
                    emit,
                    "warning",
                    daily_limit_text(search),
                    None,
                    data={"limit": "daily"},
                )
                await session.commit()
                return row.id

            run_id = uuid.uuid4()
            files = _attachments(user.id, recruiter)
            ctx = RunContext(
                session=session,
                user=user,
                search=search,
                run_id=run_id,
                role=role.name,
                llm=llm,
                commit_steps=True,
                inputs={
                    "text": recruiter_text(user.id, recruiter, with_files=True),
                    "source_text": "\n\n".join(f.text for f in files) or recruiter.body,
                    "files": [f.key for f in files],
                    "body": recruiter.body,
                },
            )
            history = await thread_history(session, user, search_id, exclude=(row.id, recruiter.id))
            history.append(UserText(recruiter_text(user.id, recruiter, with_files=True)))
            system = [
                SystemBlock(role.system, cache=True),
                SystemBlock(context_block(user, search, datetime.now(UTC)), cache=True),
            ]

            body: list[str] = []
            finished: RunFinished | None = None
            async for event in run_agent(
                ctx, system=system, history=history, tools=list(role.tools), effort=role.effort
            ):
                if isinstance(event, TextDelta):
                    body.append(event.text)
                    emit("text", {"delta": event.text})
                elif isinstance(event, CardAdded):
                    emit(
                        "card",
                        {
                            "type": event.type,
                            "ref": event.ref,
                            "key": key_of(event.type, event.ref),
                        },
                    )
                elif isinstance(event, StatusLine):
                    emit("status", {"text": event.text})
                else:
                    finished = event

            row.body = "".join(body).strip()
            row.cards = list(ctx.cards)
            if search is None and ctx.search is not None:
                _open_new_search(session, user, ctx.search, role)
            if finished is not None and finished.status != "done":
                level, text, fix = NOTICES[finished.status]
                await _notice_reply(
                    session,
                    user,
                    row,
                    ctx.search,
                    recruiter.id,
                    emit,
                    level,
                    text,
                    fix,
                    run_id=run_id,
                    data={"status": finished.status, "error": finished.error},
                )
            elif await daily_tokens(session, user, search, tz) >= cap:
                await _notice_reply(
                    session,
                    user,
                    row,
                    search,
                    recruiter.id,
                    emit,
                    "warning",
                    daily_limit_text(search),
                    None,
                    run_id=run_id,
                    data={"limit": "daily"},
                )
            await session.commit()
            return row.id
    except Exception as e:  # never leave the stream hanging or the reply empty
        log.exception("chat reply failed", extra={"message_id": str(message_id)})
        ref = None
        if reply_id is not None:
            ref = await _save_failure(user_id, search_id, message_id, reply_id, e)
        key = None
        if ref is not None:
            key = key_of(notice.TYPE, ref)
            emit("card", {"type": notice.TYPE, "ref": ref, "key": key})
        emit("error", {"text": NOTICES["error"][1], "notice": key})
        return reply_id
    finally:
        emit("done", {"id": str(reply_id) if reply_id else None})


def _open_new_search(session: AsyncSession, user: User, search: Search, role: Role) -> None:
    """A search the Planner started from a Today message (write_brief with no search yet) has
    its plan card in the Today thread only. Post it in the search's own thread too, so opening
    the search shows the plan to change and start rather than an empty conversation."""
    session.add(
        Message(
            user_id=user.id,
            search_id=search.id,
            channel="chat",
            speaker=role.speaker,
            body=(
                f"I wrote this plan for {search.title} from the description you pasted on Today. "
                "Change anything here, then start it when it looks right."
            ),
            cards=[{"type": plan_card.TYPE, "ref": plan_card.ref_of(search)}],
        )
    )


async def _notice_reply(
    session: AsyncSession,
    user: User,
    row: Message,
    search: Search | None,
    message_id: uuid.UUID,
    emit: Emit,
    level: notice.Level,
    text: str,
    fix: notice.FixVerb | None,
    *,
    run_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    raised = await notice.raise_notice(
        session,
        user,
        level=level,
        text=text,
        fix=fix,
        search_id=search.id if search else None,
        message_id=message_id,
        actor=row.speaker,
        run_id=run_id,
        data=data,
    )
    ref = notice.ref_of(raised)
    row.cards = [*row.cards, {"type": notice.TYPE, "ref": ref}]
    key = key_of(notice.TYPE, ref)
    emit("card", {"type": notice.TYPE, "ref": ref, "key": key})
    emit("error", {"text": text, "notice": key})


async def _save_failure(
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    message_id: uuid.UUID,
    reply_id: uuid.UUID,
    error: Exception,
) -> str | None:
    """Record an unexpected failure on the reply in a fresh transaction, as a notice with Try
    again. Returns the notice's ref, or None when even that couldn't be saved."""
    try:
        async with get_sessionmaker()() as session:
            user = await session.get(User, user_id)
            row = await session.get(Message, reply_id)
            if user is None or row is None:
                return None
            level, text, fix = NOTICES["error"]
            raised = await notice.raise_notice(
                session,
                user,
                level=level,
                text=text,
                fix=fix,
                search_id=search_id,
                message_id=message_id,
                actor=row.speaker,
                data={"status": "error", "error": f"{type(error).__name__}: {error}"},
            )
            ref = notice.ref_of(raised)
            row.cards = [*row.cards, {"type": notice.TYPE, "ref": ref}]
            await session.commit()
            return ref
    except Exception:
        return None
