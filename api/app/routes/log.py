"""Activity (plan section 6): `GET /api/log?subject=&search=&before=`.

The recruiter's own `log` rows, newest first, a page at a time:

- `subject` narrows it to one thing, as `type:id` (`candidate:0193...`, `search:0193...`);
- `search` gives everything about one search: rows whose subject is the search, and rows about
  its candidates (approvals, skips, scores, imports), which carry the `search_id`;
- `before` (a log row id) is the cursor for the next older page; the answer's `before` is the
  cursor to pass next, or null at the end.

- `decisions=true` keeps only the decisions Ground rules lists under "Recent decisions":
  approvals, skips, sends, discards, plan and rule changes, the block list, connections, and
  what candidates decided (`app.activity.DECISION_VERBS`).

Each entry carries `who` ("You", "Planner", "Writer", "Parley") and `text`, a line saying what
happened in the recruiter's words ("Approved Priya Raman"), or null for a row with no wording,
and `why` when the row records one.

The agent's own trace (`run.step`, `run.structured`, `run.finished`) and the mail job's polling
(`mail.synced`, `mail.failed`, one row per poll) are left out unless `runs=true`, so the
activity reads as what happened rather than how.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import or_, select, tuple_

from app.activity import DECISION_VERBS, describe
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem
from app.routes.searches import owned_search
from app.tables import Log

router = APIRouter(prefix="/api", tags=["log"], responses=UNAUTHENTICATED)

PAGE = 50
RUN_VERBS = ("run.step", "run.structured", "run.finished", "mail.synced", "mail.failed")


class LogEntry(BaseModel):
    id: str
    run_id: str | None
    actor: str
    verb: str
    subject: str
    data: dict[str, Any]
    created_at: datetime
    # Who did it, for the recruiter: "You", "Planner", "Sourcer", "Writer" or "Parley".
    who: str
    # What happened in plain words, or null when this kind of row has no wording.
    text: str | None
    # The reason recorded with it, when there is one.
    why: str | None


class LogPage(BaseModel):
    entries: list[LogEntry]
    before: str | None


def _why(data: dict[str, Any]) -> str | None:
    for key in ("why", "reason"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


@router.get("/log", response_model=LogPage, responses=errors(404, 422))
async def read_log(
    user: CurrentUser,
    session: Session,
    subject: Annotated[str | None, Query(max_length=200)] = None,
    search: uuid.UUID | None = None,
    before: uuid.UUID | None = None,
    runs: bool = False,
    decisions: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> LogPage:
    query = select(Log).where(Log.user_id == user.id)
    if subject:
        query = query.where(Log.subject == subject)
    if search is not None:
        await owned_search(session, user, search)
        query = query.where(
            or_(Log.subject == f"search:{search}", Log.data["search_id"].astext == str(search))
        )
    if not runs:
        query = query.where(Log.verb.not_in(RUN_VERBS))
    if decisions:
        query = query.where(Log.verb.in_(DECISION_VERBS))
    if before is not None:
        cursor = await session.scalar(
            select(Log.created_at).where(Log.id == before, Log.user_id == user.id)
        )
        if cursor is None:
            raise problem(422, "bad_cursor", "That page of the activity couldn't be found.")
        query = query.where(tuple_(Log.created_at, Log.id) < tuple_(cursor, before))
    rows = list(
        (
            await session.scalars(
                query.order_by(Log.created_at.desc(), Log.id.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    words = await describe(session, rows)
    return LogPage(
        entries=[
            LogEntry(
                id=str(r.id),
                run_id=str(r.run_id) if r.run_id else None,
                actor=r.actor,
                verb=r.verb,
                subject=r.subject,
                data=r.data,
                created_at=r.created_at,
                who=words[r.id].who,
                text=words[r.id].text,
                why=_why(r.data),
            )
            for r in rows
        ],
        before=str(rows[-1].id) if more and rows else None,
    )
