"""Searches: the sidebar list, creating a draft, reading one, and changing its status or rules.

Every query is scoped to the signed-in recruiter. A search that belongs to someone else answers
404, the same as one that doesn't exist.

`PATCH {status, closed_reason?}` allows the moves the search screen offers:

- to `running` (Start or Resume), with the same checks as the plan card's `start`;
- to `paused` only from `running`;
- to `closed` from any open status, with a reason (`filled` or `cancelled`, default
  `cancelled`);
- back to `draft` never.

`PATCH {rules}` changes the search's own rules (autonomy, target, sequence, answers, hand-off
triggers); a key set to null goes back to the recruiter's default.

The same moves have their own routes: `POST /api/searches/{id}/start`, `/pause`, `/resume` and
`/close {reason}`. `PUT /api/searches/{id}/brief/{section} {value}` edits one section of the
plan (role, objective, criteria, rubric, line, guidance); a rubric or fit-line change rescores
the search and tells its workflow.

Each search carries its status line ("Running · 18 in outreach · next send tomorrow 9:00"),
worked out in the recruiter's time zone, and its pipeline counts by stage.

A move that isn't allowed answers 409 `action_refused` with a message that can be shown as it is.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field, JsonValue
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, searches, status
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.refusals import ActionRefused, BadArgs
from app.shapes import Brief, Editable, NextStep, Rules, SearchRules, effective_rules
from app.stage import IN_OUTREACH
from app.tables import Candidate, ClosedReason, Json, Search, SearchStatus, Stage, User

router = APIRouter(prefix="/api", tags=["searches"], responses=UNAUTHENTICATED)

NOT_FOUND = errors(404)


class SearchSummary(BaseModel):
    id: str
    title: str
    status: SearchStatus
    needs: int
    status_line: str


class Pipeline(BaseModel):
    """People by stage, for the search header's pipeline strip."""

    found: int
    approved: int
    contacted: int
    replied: int
    interested: int
    handed_off: int
    skipped: int
    declined: int
    # Approved and not finished: approved, contacted, replied or interested.
    in_outreach: int


class SearchOut(BaseModel):
    id: str
    title: str
    status: SearchStatus
    closed_reason: ClosedReason | None
    brief: Brief
    rules: SearchRules
    effective: Rules
    pipeline: Pipeline
    # The soonest thing any candidate in this search is waiting for, for the status line.
    next_step: NextStep | None
    status_line: str
    needs: int
    started_at: datetime | None
    closed_at: datetime | None
    created_at: datetime


class NewSearch(BaseModel):
    title: str | None = Field(None, max_length=200)


class Close(BaseModel):
    reason: ClosedReason = "cancelled"


class Section(BaseModel):
    # The section's new value, shaped like `brief.{section}.value`.
    value: JsonValue


class SearchPatch(BaseModel):
    status: SearchStatus | None = None
    closed_reason: ClosedReason | None = None
    rules: Json | None = None


async def _pipelines(
    session: AsyncSession, search_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Pipeline]:
    rows = (
        await session.execute(
            select(Candidate.search_id, Candidate.stage, func.count())
            .where(Candidate.search_id.in_(search_ids))
            .group_by(Candidate.search_id, Candidate.stage)
        )
    ).all()
    counted: dict[uuid.UUID, dict[Stage, int]] = {s: {} for s in search_ids}
    for search_id, stage, n in rows:
        counted[search_id][stage] = int(n)
    return {
        search_id: Pipeline(
            found=sum(by.values()),
            approved=by.get("approved", 0),
            contacted=by.get("contacted", 0),
            replied=by.get("replied", 0),
            interested=by.get("interested", 0),
            handed_off=by.get("handed_off", 0),
            skipped=by.get("skipped", 0),
            declined=by.get("declined", 0),
            in_outreach=sum(by.get(stage, 0) for stage in IN_OUTREACH),
        )
        for search_id, by in counted.items()
    }


async def _steps(
    session: AsyncSession, search_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[NextStep]]:
    rows = (
        await session.execute(
            select(Candidate.search_id, Candidate.next_step).where(
                Candidate.search_id.in_(search_ids), Candidate.next_step.is_not(None)
            )
        )
    ).all()
    out: dict[uuid.UUID, list[NextStep]] = {}
    for search_id, step in rows:
        if step is not None:
            out.setdefault(search_id, []).append(step)
    return out


def _soonest(steps: list[NextStep]) -> NextStep | None:
    timed = [s for s in steps if s.at is not None]
    return min(timed, key=lambda s: s.at or datetime.max) if timed else None


def _line(user: User, search: Search, pipeline: Pipeline, steps: list[NextStep], needs: int) -> str:
    return status.search_line(
        status=search.status,
        closed_reason=search.closed_reason,
        in_outreach=pipeline.in_outreach,
        next_send=status.soonest(steps),
        needs=needs,
        tz=user.rules.quiet_hours.tz,
    )


async def search_out(session: AsyncSession, user: User, search: Search) -> SearchOut:
    pipeline = (await _pipelines(session, [search.id]))[search.id]
    steps = (await _steps(session, [search.id])).get(search.id, [])
    needs = (await decisions.needs(session, user.id, search_id=search.id)).total
    return SearchOut(
        id=str(search.id),
        title=search.title,
        status=search.status,
        closed_reason=search.closed_reason,
        brief=search.brief,
        rules=search.rules,
        effective=effective_rules(user.rules, search.rules),
        pipeline=pipeline,
        next_step=_soonest(steps),
        status_line=_line(user, search, pipeline, steps, needs),
        needs=needs,
        started_at=search.started_at,
        closed_at=search.closed_at,
        created_at=search.created_at,
    )


async def owned_search(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search:
    search = await searches.owned(session, user, search_id)
    if search is None:
        raise not_found("That search")
    return search


@router.get("/searches", response_model=list[SearchSummary])
async def list_searches(user: CurrentUser, session: Session) -> list[SearchSummary]:
    """Newest first; closed searches last."""
    rows = await session.scalars(
        select(Search)
        .where(Search.user_id == user.id)
        .order_by((Search.status == "closed").asc(), Search.created_at.desc())
    )
    found = list(rows.all())
    ids = [s.id for s in found]
    needs = await decisions.counts_by_search(session, user.id)
    pipelines = await _pipelines(session, ids)
    steps = await _steps(session, ids)
    out: list[SearchSummary] = []
    for s in found:
        pipeline = pipelines[s.id]
        n = needs.get(s.id, 0)
        out.append(
            SearchSummary(
                id=str(s.id),
                title=s.title,
                status=s.status,
                needs=n,
                status_line=_line(user, s, pipeline, steps.get(s.id, []), n),
            )
        )
    return out


@router.post("/searches", status_code=201, response_model=SearchOut)
async def create_search(body: NewSearch, user: CurrentUser, session: Session) -> SearchOut:
    search = await searches.create(session, user, body.title or "", actor="you")
    return await search_out(session, user, search)


@router.get("/searches/{search_id}", response_model=SearchOut, responses=NOT_FOUND)
async def get_search(search_id: uuid.UUID, user: CurrentUser, session: Session) -> SearchOut:
    return await search_out(session, user, await owned_search(session, user, search_id))


@router.patch("/searches/{search_id}", response_model=SearchOut, responses=errors(404, 409, 422))
async def patch_search(
    search_id: uuid.UUID, body: SearchPatch, user: CurrentUser, session: Session
) -> SearchOut:
    search = await owned_search(session, user, search_id)
    try:
        if body.rules is not None:
            await searches.set_rules(session, search, body.rules, actor="you")
        if body.status is not None:
            await change_status(session, search, body.status, body.closed_reason)
    except BadArgs as e:
        raise problem(422, "bad_rules", str(e)) from None
    return await search_out(session, user, search)


async def _move(
    session: AsyncSession,
    user: User,
    search_id: uuid.UUID,
    to: SearchStatus,
    reason: ClosedReason | None = None,
) -> SearchOut:
    search = await owned_search(session, user, search_id)
    await change_status(session, search, to, reason)
    return await search_out(session, user, search)


@router.post("/searches/{search_id}/start", response_model=SearchOut, responses=errors(404, 409))
async def start_search(search_id: uuid.UUID, user: CurrentUser, session: Session) -> SearchOut:
    """Start a draft search, or resume a paused one: its workflow starts sourcing."""
    return await _move(session, user, search_id, "running")


@router.post("/searches/{search_id}/pause", response_model=SearchOut, responses=errors(404, 409))
async def pause_search(search_id: uuid.UUID, user: CurrentUser, session: Session) -> SearchOut:
    return await _move(session, user, search_id, "paused")


@router.post("/searches/{search_id}/resume", response_model=SearchOut, responses=errors(404, 409))
async def resume_search(search_id: uuid.UUID, user: CurrentUser, session: Session) -> SearchOut:
    search = await owned_search(session, user, search_id)
    await searches.resume(session, search, actor="you")
    return await search_out(session, user, search)


@router.post("/searches/{search_id}/close", response_model=SearchOut, responses=errors(404, 409))
async def close_search(
    search_id: uuid.UUID, body: Close, user: CurrentUser, session: Session
) -> SearchOut:
    """Close as filled or cancelled: every sequence stops, and Parley suggests a closing note
    for people still in conversation."""
    search = await owned_search(session, user, search_id)
    await searches.close(session, search, body.reason, actor="you")
    return await search_out(session, user, search)


@router.put(
    "/searches/{search_id}/brief/{section}",
    response_model=SearchOut,
    responses=errors(404, 409, 422),
)
async def edit_section(
    search_id: uuid.UUID, section: Editable, body: Section, user: CurrentUser, session: Session
) -> SearchOut:
    search = await owned_search(session, user, search_id)
    try:
        await searches.edit_section(session, search, section, body.value, by="you")
    except BadArgs as e:
        raise problem(422, "bad_section", str(e)) from None
    return await search_out(session, user, search)


async def change_status(
    session: AsyncSession,
    search: Search,
    to: SearchStatus,
    reason: ClosedReason | None = None,
) -> None:
    if to == search.status:
        return
    if search.status == "closed":
        raise ActionRefused("This search is closed. Start a new search to hire for it again.")
    if to == "running":
        await searches.start(session, search, actor="you")
    elif to == "paused":
        await searches.pause(session, search, actor="you")
    elif to == "closed":
        await searches.close(session, search, reason or "cancelled", actor="you")
    else:
        raise ActionRefused("A search can't go back to draft. Pause it or close it instead.")
