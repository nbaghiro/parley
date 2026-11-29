"""What needs you (plan sections 4.3 and 6): `GET /api/needs[?search=<id>]`.

Everything waiting on the recruiter, grouped (`app.needs`): replies, people to review, messages
to approve, people handed to them, and checks (unresolved notices). Each item names its card
(`type`, `ref`, `key`) and its search, and carries the card's current data (`data`, the same as
`GET /api/cards` would return), so the Needs you screen can show it without another request.
A group lists at most `ITEMS` cards; `count` is the full number.

`search` narrows it to one search (404 when it isn't the recruiter's).

`GET /api/needs/count` answers only the total, for the sidebar's Needs you count and Today. It
counts what has no search too (a notice to reconnect Gmail), which the per-search counts on
`GET /api/searches` can't.
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from app import cards, needs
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
    search_id: str | None
    search_title: str
    data: cards.Card


class NeedGroup(BaseModel):
    key: needs.Group
    label: str
    count: int
    items: list[NeedItem]


class Needs(BaseModel):
    total: int
    groups: list[NeedGroup]


class NeedsCount(BaseModel):
    # Everything waiting, including notices that belong to no search (a Gmail reconnect).
    total: int


@router.get("/needs/count", response_model=NeedsCount)
async def count_needs(user: CurrentUser, session: Session) -> NeedsCount:
    """The number the sidebar and Today show: the same total as `GET /api/needs`, without the
    cards."""
    return NeedsCount(total=(await needs.collect(session, user)).total)


@router.get("/needs", response_model=Needs, responses=errors(404))
async def get_needs(user: CurrentUser, session: Session, search: uuid.UUID | None = None) -> Needs:
    if search is not None:
        await owned_search(session, user, search)
    found = await needs.collect(session, user, search_id=search)
    groups: list[NeedGroup] = []
    for group in needs.GROUPS:
        items = found.groups[group]
        out = []
        for i in items[:ITEMS]:
            out.append(
                NeedItem(
                    key=i.key,
                    type=i.type,
                    ref=i.ref,
                    search_id=str(i.search_id) if i.search_id else None,
                    search_title=i.search_title,
                    data=await cards.load(session, user, i.key),
                )
            )
        groups.append(NeedGroup(key=group, label=needs.LABELS[group], count=len(items), items=out))
    return Needs(total=found.total, groups=groups)
