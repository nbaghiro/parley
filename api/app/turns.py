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

`redact(...)` replaces a person's name, email addresses and LinkedIn URL with "someone" in the
recruiter's stored turns, when the person is deleted or reduced (`app.people`), so neither the
recruiter nor the model reads them again.
"""

import re
import uuid
from datetime import datetime

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.shapes import Attachment, By, CardRef
from app.tables import Turn, TurnKind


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
    speaker: By,
    kind: TurnKind,
    body: str,
    cards: list[CardRef] | None = None,
    key: str | None = None,
    run_id: uuid.UUID | None = None,
    at: datetime | None = None,
) -> Turn:
    """Write a turn under the thread's lock. With a `key`, a second write finds the first.
    `at` backdates it (a summary takes the time of the last turn it folds)."""
    await lock_thread(session, user_id, search_id)
    values: dict[str, object] = {
        "user_id": user_id,
        "search_id": search_id,
        "speaker": speaker,
        "kind": kind,
        "body": body,
        "cards": list(cards or []),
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
    speaker: By,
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
        cards=list(cards or []),
        attachments=list(attachments or []),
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


REDACTED = "someone"


def _patterns(name: str, emails: list[str], linkedin: str | None) -> list[re.Pattern[str]]:
    """Emails and the LinkedIn URL first, so a name inside them doesn't split them."""
    out = [
        re.compile(rf"(?<![\w.+-]){re.escape(e)}(?![\w-]|\.[\w-])", re.IGNORECASE)
        for e in emails
        if e
    ]
    if linkedin and "/in/" in linkedin:
        slug = linkedin.rstrip("/").rsplit("/in/", 1)[1]
        out.append(
            re.compile(
                rf"(?:https?://)?(?:[a-z]{{2,3}}\.)?linkedin\.com/in/{re.escape(slug)}/?(?![\w-])",
                re.IGNORECASE,
            )
        )
    words = name.split()
    if words and name.strip() != "Unnamed":
        joined = r"\s+".join(re.escape(w) for w in words)
        out.append(re.compile(rf"(?<!\w){joined}(?!\w)", re.IGNORECASE))
    return out


def redact_text(text: str, patterns: list[re.Pattern[str]]) -> str:
    for pattern in patterns:
        text = pattern.sub(REDACTED, text)
    return text


async def redact(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    name: str,
    emails: list[str],
    linkedin: str | None,
) -> int:
    """Replace a person's whole name (any case), email addresses and LinkedIn URL with
    "someone" in every turn of the recruiter's. Returns how many turns changed."""
    patterns = _patterns(name, emails, linkedin)
    if not patterns:
        return 0
    needles = [e for e in emails if e]
    if linkedin and "/in/" in linkedin:
        needles.append(linkedin.rstrip("/").rsplit("/in/", 1)[1])
    if name.split():
        needles.append(name.split()[0])
    rows = (
        await session.scalars(
            select(Turn).where(
                Turn.user_id == user_id,
                or_(*(Turn.body.icontains(n, autoescape=True) for n in needles)),
            )
        )
    ).all()
    changed = 0
    for turn in rows:
        body = redact_text(turn.body, patterns)
        if body != turn.body:
            turn.body = body
            changed += 1
    return changed


async def rekey_file(session: AsyncSession, user_id: uuid.UUID, old: str, new: str) -> None:
    """A file moved: the recruiter's turns that attached it, or show its card, point at its new
    key."""
    attached = func.jsonb_build_array(func.jsonb_build_object("key", old))
    carded = func.jsonb_build_array(func.jsonb_build_object("ref", f"file:{old}"))
    rows = (
        await session.scalars(
            select(Turn).where(
                Turn.user_id == user_id,
                or_(Turn.attachments.op("@>")(attached), Turn.cards.op("@>")(carded)),
            )
        )
    ).all()
    for turn in rows:
        turn.attachments = [
            a.model_copy(update={"key": new}) if a.key == old else a for a in turn.attachments
        ]
        turn.cards = [
            c.model_copy(update={"ref": f"file:{new}"}) if c.ref == f"file:{old}" else c
            for c in turn.cards
        ]
