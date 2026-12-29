"""Cards (plan section 5): `GET /api/cards?ref=<key>&ref=<key>` returns the current data for each.

A key is `type:ref`, for example `plan:search:0193...` (see `app.cards.base`). Cards come back in
the order asked. One that can't be shown, because its row is gone or isn't yours or because its
type isn't built yet, comes back as an `unavailable` card rather than failing the whole request.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app import cards
from app.auth import CurrentUser
from app.cards.base import BadKey, CardData
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem

router = APIRouter(prefix="/api", tags=["cards"], responses=UNAUTHENTICATED)

MAX_REFS = 50


@router.get("/cards", response_model=list[cards.Card], responses=errors(422))
async def get_cards(
    user: CurrentUser,
    session: Session,
    ref: Annotated[list[str], Query(min_length=1, max_length=MAX_REFS)],
) -> list[CardData]:
    try:
        return await cards.load_many(session, user, ref)
    except BadKey as e:
        raise problem(422, "bad_ref", str(e)) from None
