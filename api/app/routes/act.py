"""Card actions (plan section 5): `POST /api/act {verb, ref, args}` runs one action and returns
the refreshed card.

`ref` is the card's key (`plan:search:0193...`). The action runs in the request's transaction
and writes its own log row, so the change and its record land together. Errors:

- 404 `not_found`: the card's row doesn't exist or belongs to another recruiter.
- 422 `bad_ref`, `unknown_action`, `bad_args`: the request is malformed.
- 409 `action_refused`: the action can't run in the card's current state (starting a plan with
  no job title, for example). The message says why and can be shown as it is.
"""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import cards
from app.auth import CurrentUser
from app.cards.base import Args, BadKey, CardData
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem

router = APIRouter(prefix="/api", tags=["cards"], responses=UNAUTHENTICATED)


class Act(BaseModel):
    verb: str = Field(min_length=1, max_length=64)
    ref: str = Field(min_length=1, max_length=300)
    args: Args = Field(default_factory=dict)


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
