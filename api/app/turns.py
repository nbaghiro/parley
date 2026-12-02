"""The conversation with Parley (`.docs/data-model.md` section 2.7): a search's thread, or the
Today conversation when `search_id` is null.

`say(...)` adds a turn: the recruiter's (`speaker = 'you'`) or Parley's. Parley also writes
turns on its own when something is worth telling the recruiter ("Found 14 people overnight"),
with no turn from the recruiter before them. A `summary` turn folds the older turns of a long
conversation for the model's context; the web app never shows it (`visible`).

`write_turn(...)` is the one writer for Parley's own updates (`.docs/agent-runtime.md` section
3.4): it takes the thread's advisory lock, the same lock a chat turn holds while it runs, so an
update lands after the turn in progress, and an update with a `key` is written once whatever
retries happen.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.shapes import Attachment, CardRef, dump
from app.tables import Turn

Speaker = Literal["you", "parley"]
Kind = Literal["message", "update", "summary"]


def thread_key(user_id: uuid.UUID, search_id: uuid.UUID | None) -> str:
    return f"thread:{user_id}:{search_id or 'today'}"


async def lock_thread(
    session: AsyncSession, user_id: uuid.UUID, search_id: uuid.UUID | None
) -> None:
    """Hold the thread's advisory lock until the transaction ends."""
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(thread_key(user_id, search_id), 0)))
    )


async def write_turn(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    speaker: Speaker,
    kind: Kind,
    body: str,
    cards: list[CardRef] | None = None,
    key: str | None = None,
    run_id: uuid.UUID | None = None,
    at: datetime | None = None,
) -> Turn:
    """Write a turn under the thread's lock. With a `key`, a second write finds the first.
    `at` backdates it (a summary takes the time of the last turn it folds)."""
    await lock_thread(session, user_id, search_id)
    values: dict[str, Any] = {
        "user_id": user_id,
        "search_id": search_id,
        "speaker": speaker,
        "kind": kind,
        "body": body,
        "cards": dump(list(cards or [])),
        "key": key,
        "run_id": run_id,
    }
    if at is not None:
        values["created_at"] = at
    if key is None:
        turn = Turn(**values)
        session.add(turn)
        await session.flush()
        await session.refresh(turn)
        return turn
    await session.execute(
        insert(Turn)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Turn.user_id, Turn.key], index_where=Turn.key.is_not(None)
        )
    )
    found = await session.scalar(select(Turn).where(Turn.user_id == user_id, Turn.key == key))
    assert found is not None
    return found


async def say(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    speaker: Speaker,
    body: str,
    cards: list[CardRef] | None = None,
    attachments: list[Attachment] | None = None,
    run_id: uuid.UUID | None = None,
) -> Turn:
    turn = Turn(
        user_id=user_id,
        search_id=search_id,
        speaker=speaker,
        body=body,
        cards=dump(list(cards or [])),
        attachments=dump(list(attachments or [])),
        run_id=run_id,
    )
    session.add(turn)
    await session.flush()
    await session.refresh(turn)
    return turn


def in_thread(user_id: uuid.UUID, search_id: uuid.UUID | None) -> list[ColumnElement[bool]]:
    where = [Turn.user_id == user_id]
    where.append(Turn.search_id == search_id if search_id else Turn.search_id.is_(None))
    return where


def visible() -> ColumnElement[bool]:
    return Turn.kind != "summary"


async def recent(
    session: AsyncSession, user_id: uuid.UUID, search_id: uuid.UUID | None, limit: int | None = 40
) -> list[Turn]:
    """The thread's latest turns after its latest summary, oldest first, with the summary
    itself first when there is one. `limit=None` returns every turn after the summary."""
    summary = await session.scalar(
        select(Turn)
        .where(*in_thread(user_id, search_id), Turn.kind == "summary")
        .order_by(Turn.created_at.desc())
        .limit(1)
    )
    query = select(Turn).where(*in_thread(user_id, search_id), visible())
    if summary is not None:
        query = query.where(Turn.created_at > summary.created_at)
    query = query.order_by(Turn.created_at.desc())
    if limit is not None:
        query = query.limit(limit)
    rows = list((await session.scalars(query)).all())
    rows.reverse()
    return ([summary] if summary is not None else []) + rows
