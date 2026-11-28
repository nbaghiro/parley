"""Searches (plan section 6): the sidebar list, creating a draft, reading one, changing status.

Every query is scoped to the signed-in recruiter. A search that belongs to someone else answers
404, the same as one that doesn't exist.

`PATCH {status}` allows the moves the search screen offers and nothing that skips a check:

- to `live` (Start or Resume) goes through the plan card's `start`, so it gets the same checks
  (a job title and a weighted rubric, never from closed) and sets `next_source_at` for the
  source job;
- to `paused` only from `live`;
- to `closed` from any open status;
- back to `draft` never.

A move that isn't allowed answers 409 `action_refused` with a message that can be shown as it is.
"""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import scoring
from app.auth import CurrentUser
from app.cards import notice, plan
from app.cards.base import ActionRefused
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.log import subject, write_log
from app.shapes import Brief, dump
from app.tables import Candidate, Message, Search, User

router = APIRouter(prefix="/api", tags=["searches"], responses=UNAUTHENTICATED)

SearchStatus = Literal["draft", "live", "paused", "closed"]
NOT_FOUND = errors(404)


class SearchSummary(BaseModel):
    id: str
    title: str
    status: SearchStatus
    needs: int


class SearchOut(BaseModel):
    id: str
    title: str
    status: SearchStatus
    brief: Brief
    next_source_at: datetime | None
    created_at: datetime


class NewSearch(BaseModel):
    title: str | None = Field(None, max_length=200)


class SearchPatch(BaseModel):
    status: SearchStatus


def _out(search: Search) -> SearchOut:
    return SearchOut(
        id=str(search.id),
        title=search.title,
        status=search.status,
        brief=Brief.model_validate(search.brief),
        next_source_at=search.next_source_at,
        created_at=search.created_at,
    )


async def owned_search(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search:
    search = await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )
    if search is None:
        raise not_found("That search")
    return search


async def needs_by_search(session: AsyncSession, user: User) -> dict[uuid.UUID, int]:
    """What waits on the recruiter, per search: proposed candidates (still new and at or above
    the bar, on a search that isn't closed), drafts to approve, handed-off candidates and
    unresolved notices.

    Unanswered replies join this count with replies (M5); the full definition is in plan
    section 4.3.
    """
    counts: dict[uuid.UUID, int] = {}
    drafts = await session.execute(
        select(Message.search_id, func.count())
        .where(
            Message.user_id == user.id,
            Message.status == "draft",
            Message.search_id.is_not(None),
        )
        .group_by(Message.search_id)
    )
    handed = await session.execute(
        select(Candidate.search_id, func.count())
        .join(Search, Search.id == Candidate.search_id)
        .where(Search.user_id == user.id, Candidate.stage == "handed_off")
        .group_by(Candidate.search_id)
    )
    waiting = await session.execute(
        select(Candidate.search_id, Candidate.stage, Candidate.verdicts, Search.brief)
        .join(Search, Search.id == Candidate.search_id)
        .where(Search.user_id == user.id, Search.status != "closed", Candidate.stage == "new")
    )
    briefs: dict[uuid.UUID, Brief] = {}
    for search_id, stage, verdicts, raw_brief in waiting.all():
        brief = briefs.get(search_id) or briefs.setdefault(
            search_id, Brief.model_validate(raw_brief)
        )
        if scoring.score(stage, verdicts, brief).proposed:
            counts[search_id] = counts.get(search_id, 0) + 1
    for search_id, count in [*drafts.all(), *handed.all()]:
        if search_id is not None:
            counts[search_id] = counts.get(search_id, 0) + count
    for row in (await session.scalars(notice.unresolved_query(user))).all():
        raw = row.data.get("search_id")
        if raw:
            found = uuid.UUID(raw)
            counts[found] = counts.get(found, 0) + 1
    return counts


@router.get("/searches", response_model=list[SearchSummary])
async def list_searches(user: CurrentUser, session: Session) -> list[SearchSummary]:
    """Newest first; closed searches last."""
    rows = await session.scalars(
        select(Search)
        .where(Search.user_id == user.id)
        .order_by((Search.status == "closed").asc(), Search.created_at.desc())
    )
    needs = await needs_by_search(session, user)
    return [
        SearchSummary(
            id=str(s.id),
            title=s.title,
            status=s.status,
            needs=needs.get(s.id, 0),
        )
        for s in rows.all()
    ]


@router.post("/searches", status_code=201, response_model=SearchOut)
async def create_search(body: NewSearch, user: CurrentUser, session: Session) -> SearchOut:
    title = (body.title or "").strip() or "New search"
    search = Search(user_id=user.id, title=title, brief=dump(Brief()))
    session.add(search)
    await session.flush()
    await session.refresh(search)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="search.created",
        subject=subject("search", search.id),
        data={"title": title},
    )
    return _out(search)


@router.get("/searches/{search_id}", response_model=SearchOut, responses=NOT_FOUND)
async def get_search(search_id: uuid.UUID, user: CurrentUser, session: Session) -> SearchOut:
    return _out(await owned_search(session, user, search_id))


@router.patch("/searches/{search_id}", response_model=SearchOut, responses=errors(404, 409, 422))
async def patch_search(
    search_id: uuid.UUID, body: SearchPatch, user: CurrentUser, session: Session
) -> SearchOut:
    search = await owned_search(session, user, search_id)
    try:
        await _change_status(session, user, search, body.status)
    except ActionRefused as e:
        raise problem(409, "action_refused", str(e)) from None
    return _out(search)


async def _change_status(
    session: AsyncSession, user: User, search: Search, to: SearchStatus
) -> None:
    if to == "live":
        if search.status != "live":
            await plan.start(session, user, search, actor="user")
        return
    await plan.lock(session, search)
    old = search.status
    if old == to:
        return
    if old == "closed":
        raise ActionRefused("This search is closed. Start a new search to hire for it again.")
    if to == "draft":
        raise ActionRefused("A search can't go back to draft. Pause it or close it instead.")
    if to == "paused" and old != "live":
        raise ActionRefused("Only a running search can be paused.")
    search.status = to
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="search.status_changed",
        subject=subject("search", search.id),
        data={"from": old, "to": to},
    )
