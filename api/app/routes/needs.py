"""Needs you: `GET /api/needs[?search=<id>]` and `POST /api/needs/approve`.

Everything waiting on the recruiter (`app.decisions.needs`): the open decisions, hand-offs
first, and the connections that stopped working. Each item names its card (`type`, `ref`,
`key`), its decision and its search, and carries the card's current data (`data`, the same as
`GET /api/cards` would return), so the screen can show it without another request. A group
lists at most `ITEMS` cards; `count` is the full number.

`GET /api/needs/count` answers only the total, for the sidebar and Today.

`POST /api/needs/approve {decision_ids}` approves several `person` decisions at once, all or
none.
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import candidates, cards, decisions
from app.auth import CurrentUser
from app.cards.base import ActionRefused, CardNotFound
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.routes.searches import owned_search
from app.tables import Decision, Search

router = APIRouter(prefix="/api", tags=["needs"], responses=UNAUTHENTICATED)

ITEMS = 50


class NeedItem(BaseModel):
    key: str
    type: str
    ref: str
    decision_id: str | None
    search_id: str | None
    search_title: str
    data: cards.Card


class NeedGroup(BaseModel):
    key: decisions.Group
    label: str
    count: int
    items: list[NeedItem]


class Needs(BaseModel):
    total: int
    groups: list[NeedGroup]


class NeedsCount(BaseModel):
    total: int


class Approve(BaseModel):
    decision_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


class Approved(BaseModel):
    approved: int


@router.get("/needs/count", response_model=NeedsCount)
async def count_needs(user: CurrentUser, session: Session) -> NeedsCount:
    return NeedsCount(total=(await decisions.needs(session, user.id)).total)


@router.get("/needs", response_model=Needs, responses=errors(404))
async def get_needs(user: CurrentUser, session: Session, search: uuid.UUID | None = None) -> Needs:
    if search is not None:
        await owned_search(session, user, search)
    found = await decisions.needs(session, user.id, search_id=search)
    groups: list[NeedGroup] = []
    for group in decisions.GROUPS:
        items = found.groups[group]
        out = []
        for i in items[:ITEMS]:
            out.append(
                NeedItem(
                    key=i.key,
                    type=i.type,
                    ref=i.ref,
                    decision_id=str(i.decision_id) if i.decision_id else None,
                    search_id=str(i.search_id) if i.search_id else None,
                    search_title=i.search_title,
                    data=await cards.load(session, user, i.key),
                )
            )
        groups.append(
            NeedGroup(key=group, label=decisions.LABELS[group], count=len(items), items=out)
        )
    return Needs(total=found.total, groups=groups)


@router.post("/needs/approve", response_model=Approved, responses=errors(404, 409))
async def approve_many(body: Approve, user: CurrentUser, session: Session) -> Approved:
    rows = (
        await session.scalars(
            select(Decision).where(
                Decision.id.in_(body.decision_ids),
                Decision.user_id == user.id,
                Decision.kind == "person",
                Decision.status == "open",
            )
        )
    ).all()
    if len(rows) != len(set(body.decision_ids)):
        raise not_found("One of those people")
    by_search: dict[uuid.UUID, list[uuid.UUID]] = {}
    for d in rows:
        if d.search_id is None or d.candidate_id is None:
            raise not_found("One of those people")
        by_search.setdefault(d.search_id, []).append(d.candidate_id)
    approved = 0
    try:
        for search_id, ids in by_search.items():
            search = await session.get(Search, search_id)
            assert search is not None
            chosen = await candidates.in_search(session, search, ids)
            approved += await candidates.decide(
                session, search, chosen, "approve", actor="you", why="Approved from Needs you"
            )
    except CardNotFound:
        raise not_found("One of those people") from None
    except ActionRefused as e:
        raise problem(409, "action_refused", str(e)) from None
    return Approved(approved=approved)
