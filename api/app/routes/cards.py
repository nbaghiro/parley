"""Cards (`.docs/product.md`, Cards): reading them and running their actions.

A card's key is `type:ref`, for example `plan:search:0193...` (see `app.cards.base`).

- `GET /api/cards?ref=<key>&ref=<key>` returns the current data for each, in the order asked. One
  that can't be shown, because its row is gone or isn't yours or because its type isn't built
  yet, comes back as an `unavailable` card rather than failing the whole request.
- `POST /api/act {verb, ref, args}` runs one action and returns the refreshed card. The action
  runs in the request's transaction and writes its own log row, so the change and its record
  land together. Errors: 404 `not_found` when the card's row doesn't exist or belongs to another
  recruiter; 422 `bad_ref`, `unknown_action` or `bad_args` for a malformed request; 409
  `action_refused` when the action can't run in the card's current state (starting a plan with
  no job title, for example), with a message that can be shown as it is.
"""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app import cards
from app.auth import CurrentUser
from app.cards.base import Args, BadKey, CardData
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem

router = APIRouter(prefix="/api", tags=["cards"], responses=UNAUTHENTICATED)

MAX_REFS = 50


class Act(BaseModel):
    verb: str = Field(min_length=1, max_length=64)
    ref: str = Field(min_length=1, max_length=300)
    args: Args = Field(default_factory=dict)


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


@router.post("/act", response_model=cards.Card, responses=errors(404, 409, 422))
async def act(body: Act, user: CurrentUser, session: Session) -> CardData:
    try:
        return await cards.act(session, user, body.verb, body.ref, body.args)
    except BadKey as e:
        raise problem(422, "bad_ref", str(e)) from None
    except cards.UnknownAction:
        raise problem(
            422, "unknown_action", f"This card has no action called {body.verb}."
        ) from None
