"""Activity: `GET /api/activity?search=&candidate=&before=&decisions=`.

The recruiter's activity rows, newest first, a page at a time, each with `who` ("You" or
"Parley") and `text`, a line in the recruiter's words ("Approved Priya Raman"). Rows with no
wording are left out.

- `search` narrows it to one search, `candidate` to one person in a search;
- `before` (an activity id) is the cursor for the next older page; the answer's `before` is the
  cursor to pass next, or null at the end;
- `decisions=true` keeps only what Ground rules lists under "Recent decisions"
  (`app.activity.DECISION_VERBS`).
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select, tuple_

from app.activity import DECISION_VERBS, WHO, describe
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.routes.searches import owned_search
from app.status import CLOSED_WHY
from app.tables import Activity, Candidate, Json

router = APIRouter(prefix="/api", tags=["activity"], responses=UNAUTHENTICATED)

PAGE = 50


class ActivityEntry(BaseModel):
    id: str
    run_id: str | None
    actor: str
    verb: str
    search_id: str | None
    candidate_id: str | None
    data: Json
    created_at: datetime
    # Who did it, for the recruiter: "You" or "Parley".
    who: str
    text: str
    why: str | None


class ActivityPage(BaseModel):
    entries: list[ActivityEntry]
    before: str | None


def _why(verb: str, data: Json) -> str | None:
    if verb == "search.closed":
        reason = data.get("reason")
        return next((why for code, why in CLOSED_WHY.items() if code == reason), None)
    # A never-contact row's reason is a code (`opted_out`), and its text already words it.
    for key in ("why",) if verb == "person.do_not_contact" else ("why", "reason"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


@router.get("/activity", response_model=ActivityPage, responses=errors(404, 422))
async def read_activity(
    user: CurrentUser,
    session: Session,
    search: uuid.UUID | None = None,
    candidate: uuid.UUID | None = None,
    before: uuid.UUID | None = None,
    decisions: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> ActivityPage:
    query = select(Activity).where(Activity.user_id == user.id)
    if search is not None:
        await owned_search(session, user, search)
        query = query.where(Activity.search_id == search)
    if candidate is not None:
        owned = await session.scalar(
            select(Candidate.id).where(Candidate.id == candidate, Candidate.user_id == user.id)
        )
        if owned is None:
            raise not_found("That person")
        query = query.where(Activity.candidate_id == candidate)
    if decisions:
        query = query.where(Activity.verb.in_(DECISION_VERBS))
    if before is not None:
        cursor = await session.scalar(
            select(Activity.created_at).where(Activity.id == before, Activity.user_id == user.id)
        )
        if cursor is None:
            raise problem(422, "bad_cursor", "That page of the activity couldn't be found.")
        query = query.where(tuple_(Activity.created_at, Activity.id) < tuple_(cursor, before))
    entries: list[ActivityEntry] = []
    # Rows with no wording are skipped, so read a little past the page to fill it, and on to
    # one more worded row: only that one says there's an older page worth offering.
    batch = query.order_by(Activity.created_at.desc(), Activity.id.desc())
    offset = 0
    while len(entries) <= limit:
        rows = list((await session.scalars(batch.offset(offset).limit(limit * 2))).all())
        if not rows:
            break
        offset += len(rows)
        words = await describe(session, rows)
        for r in rows:
            text = words[r.id]
            if text is None:
                continue
            entries.append(
                ActivityEntry(
                    id=str(r.id),
                    run_id=str(r.run_id) if r.run_id else None,
                    actor=r.actor,
                    verb=r.verb,
                    search_id=str(r.search_id) if r.search_id else None,
                    candidate_id=str(r.candidate_id) if r.candidate_id else None,
                    data=r.data,
                    created_at=r.created_at,
                    who=WHO.get(r.actor, "Parley"),
                    text=text,
                    why=_why(r.verb, r.data),
                )
            )
            if len(entries) > limit:
                break
        if len(rows) < limit * 2:
            break
    before_next = entries[limit - 1].id if len(entries) > limit else None
    return ActivityPage(entries=entries[:limit], before=before_next)
