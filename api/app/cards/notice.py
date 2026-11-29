"""The `notice` card (plan section 5): something went wrong or a limit was reached, and what to
do about it.

A notice is a `log` row with verb `notice.raised`, so it sits in the activity history with
everything else. Its `data` holds `level`, `text`, the `fix` (an action, or none), and where it
belongs (`search_id`, and the recruiter `message_id` it answers, if any). Resolving it writes a
`notice.resolved` row whose subject is `log:<notice id>`; an unresolved notice counts in What
needs you.

Actions: `dismiss`, and the fix:

- `retry` resolves the notice; the web app then sends the recruiter's message (`message_id`)
  again.
- `open_settings` (M3) resolves the notice; the web app then opens Settings, where the
  recruiter connects or fixes a people search key.
- `reconnect_gmail` (M4) resolves the notice; the web app then starts the Gmail connection
  (`GET /api/connections/gmail/start`). Connecting Gmail again also resolves every open
  `reconnect_gmail` notice by itself.
- `draft_again` (M4) resolves the notice and asks the Writer to try the candidate's next message
  again (a `draft.reset` log row on the candidate, which the write job picks up).
- `read_again` (M5) resolves the notice and asks Parley to read a candidate's reply again (a
  `reply.reset` log row on the reply, which the reply job picks up).
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import String, cast, exists, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.cards.base import ActionRefused, Args, CardData, CardNotFound, Ref, key_of
from app.log import subject, write_log
from app.tables import Log, User

TYPE = "notice"
RAISED = "notice.raised"
RESOLVED = "notice.resolved"

Level = Literal["info", "warning", "error"]
FixVerb = Literal["retry", "open_settings", "reconnect_gmail", "draft_again", "read_again"]
FIX_LABELS: dict[str, str] = {
    "retry": "Try again",
    "open_settings": "Open Settings",
    "reconnect_gmail": "Reconnect Gmail",
    "draft_again": "Draft again",
    "read_again": "Read again",
}
DRAFT_RESET = "draft.reset"
# The same verb as `app.replies.RESET` (not imported: replies imports the cards).
REPLY_RESET = "reply.reset"


class Fix(BaseModel):
    verb: FixVerb
    label: str


class NoticeCard(CardData):
    type: Literal["notice"] = "notice"
    notice_id: str
    level: Level
    text: str
    fix: Fix | None
    resolved: bool
    search_id: str | None
    message_id: str | None
    created_at: datetime


async def raise_notice(
    session: AsyncSession,
    user: User,
    *,
    level: Level,
    text: str,
    fix: FixVerb | None = None,
    search_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    actor: str = "system",
    run_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> Log:
    """Write a notice and return its log row; `notice:log:<row.id>` is its card key."""
    return await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=RAISED,
        subject=subject("search", search_id) if search_id else subject("user", user.id),
        run_id=run_id,
        data={
            "level": level,
            "text": text,
            "fix": fix,
            "search_id": str(search_id) if search_id else None,
            "message_id": str(message_id) if message_id else None,
            **(data or {}),
        },
    )


def ref_of(row: Log) -> str:
    return f"log:{row.id}"


def unresolved_query(user: User) -> Any:
    """Notices of this recruiter that nobody has resolved yet."""
    resolved = aliased(Log)
    return select(Log).where(
        Log.user_id == user.id,
        Log.verb == RAISED,
        ~exists().where(
            resolved.user_id == user.id,
            resolved.verb == RESOLVED,
            resolved.subject == literal("log:") + cast(Log.id, String),
        ),
    )


async def _row(session: AsyncSession, user: User, ref: Ref) -> Log:
    if ref.kind != "log":
        raise CardNotFound
    try:
        notice_id = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    row = await session.scalar(
        select(Log).where(Log.id == notice_id, Log.user_id == user.id, Log.verb == RAISED)
    )
    if row is None:
        raise CardNotFound
    return row


async def _resolved(session: AsyncSession, user: User, row: Log) -> bool:
    found = await session.scalar(
        select(Log.id).where(
            Log.user_id == user.id, Log.verb == RESOLVED, Log.subject == ref_of(row)
        )
    )
    return found is not None


async def load(session: AsyncSession, user: User, ref: Ref) -> NoticeCard:
    row = await _row(session, user, ref)
    data = row.data
    fix = data.get("fix")
    return NoticeCard(
        key=key_of(TYPE, str(ref)),
        ref=str(ref),
        notice_id=str(row.id),
        level=data.get("level", "info"),
        text=data.get("text", ""),
        fix=Fix(verb=fix, label=FIX_LABELS[fix]) if fix in FIX_LABELS else None,
        resolved=await _resolved(session, user, row),
        search_id=data.get("search_id"),
        message_id=data.get("message_id"),
        created_at=row.created_at,
    )


async def resolve_row(
    session: AsyncSession, user: User, row: Log, how: str, *, actor: str = "user"
) -> bool:
    """Mark the notice resolved. Returns False when it already was."""
    if await _resolved(session, user, row):
        return False
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=RESOLVED,
        subject=ref_of(row),
        data={"how": how},
    )
    return True


async def _resolve(session: AsyncSession, user: User, ref: Ref, how: str) -> None:
    await resolve_row(session, user, await _row(session, user, ref), how)


async def open_with_fix(session: AsyncSession, user: User, fix: FixVerb) -> list[Log]:
    """The recruiter's unresolved notices whose fix is `fix`, oldest first."""
    rows = await session.scalars(
        unresolved_query(user).where(Log.data["fix"].astext == fix).order_by(Log.created_at, Log.id)
    )
    return list(rows.all())


async def dismiss(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _resolve(session, user, ref, "dismiss")


async def retry(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    row = await _row(session, user, ref)
    if row.data.get("fix") != "retry":
        raise ActionRefused("This notice can't be retried.")
    await _resolve(session, user, ref, "retry")


async def open_settings(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    row = await _row(session, user, ref)
    if row.data.get("fix") != "open_settings":
        raise ActionRefused("This notice has no settings to open.")
    await _resolve(session, user, ref, "open_settings")


async def reconnect_gmail(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    row = await _row(session, user, ref)
    if row.data.get("fix") != "reconnect_gmail":
        raise ActionRefused("This notice isn't about Gmail.")
    await _resolve(session, user, ref, "reconnect_gmail")


async def draft_again(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    row = await _row(session, user, ref)
    candidate_id = row.data.get("candidate_id")
    if row.data.get("fix") != "draft_again" or not candidate_id:
        raise ActionRefused("This notice has no draft to try again.")
    if not await _resolved(session, user, row):
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb=DRAFT_RESET,
            subject=subject("candidate", candidate_id),
            data={"notice_id": str(row.id), "search_id": row.data.get("search_id")},
        )
    await _resolve(session, user, ref, "draft_again")


async def read_again(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    row = await _row(session, user, ref)
    reply_id = row.data.get("reply_id")
    if row.data.get("fix") != "read_again" or not reply_id:
        raise ActionRefused("This notice has no reply to read again.")
    if not await _resolved(session, user, row):
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb=REPLY_RESET,
            subject=subject("message", reply_id),
            data={"notice_id": str(row.id), "search_id": row.data.get("search_id")},
        )
    await _resolve(session, user, ref, "read_again")


ACTIONS = {
    "dismiss": dismiss,
    "retry": retry,
    "open_settings": open_settings,
    "reconnect_gmail": reconnect_gmail,
    "draft_again": draft_again,
    "read_again": read_again,
}
