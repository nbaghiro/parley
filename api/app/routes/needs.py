"""Needs you: `GET /api/needs[?search=<id>]`.

Everything waiting on the recruiter (`app.decisions.needs`): the open decisions, hand-offs
first, and the connections that stopped working. Each item names its card (`type`, `ref`,
`key`), its decision and its search, and carries the card's current data (`data`, the same as
`GET /api/cards` would return), so the screen can show it without another request. A group
lists at most `ITEMS` cards; `count` is the full number.

`GET /api/needs/count` answers only the total, for the sidebar and Today. Answering goes
through the decision routes (`app.routes.decisions`).
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from app import cards, decisions
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors
from app.routes.searches import owned_search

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
        out = [
            NeedItem(
                key=i.key,
                type=i.type,
                ref=i.ref,
                decision_id=str(i.decision_id) if i.decision_id else None,
                search_id=str(i.search_id) if i.search_id else None,
                search_title=i.search_title,
                data=await cards.load(session, user, i.key),
            )
            for i in items[:ITEMS]
        ]
        groups.append(
            NeedGroup(key=group, label=decisions.LABELS[group], count=len(items), items=out)
        )
    return Needs(total=found.total, groups=groups)
