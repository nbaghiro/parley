"""`set_stage`: the only way a candidate's stage changes (plan section 4.3).

It checks the move is allowed, updates the row and writes a `stage.changed` log row in the same
transaction, so the activity history and the candidate can't disagree.

The moves follow the outreach loop:

- `new` is proposed or waiting; the recruiter approves or skips it, and can undo either.
- `approved` becomes `contacted` when the first message is sent.
- `contacted` becomes `replied` when the candidate answers, and a reply is classified as
  `interested`. Any of these can be handed to the recruiter (`handed_off`).
- `declined` is reachable from every stage, because an opt-out, a bounce or a "no thanks" can
  arrive at any point. It is final: a declined candidate is not contacted again.
"""

import uuid
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.log import subject, write_log
from app.tables import STAGES, Candidate, Search

Stage = Literal[
    "new",
    "approved",
    "skipped",
    "contacted",
    "replied",
    "interested",
    "declined",
    "handed_off",
]

MOVES: dict[str, frozenset[str]] = {
    "new": frozenset({"approved", "skipped", "declined"}),
    "approved": frozenset({"new", "skipped", "contacted", "declined"}),
    "skipped": frozenset({"new", "approved", "declined"}),
    "contacted": frozenset({"replied", "interested", "handed_off", "declined"}),
    "replied": frozenset({"contacted", "interested", "handed_off", "declined"}),
    "interested": frozenset({"handed_off", "declined"}),
    "handed_off": frozenset({"declined"}),
    "declined": frozenset(),
}
assert set(MOVES) == set(STAGES)


class StageError(ValueError):
    """The move isn't allowed from the candidate's current stage."""


async def set_stage(
    session: AsyncSession,
    candidate: Candidate,
    new: Stage,
    *,
    actor: str,
    why: str,
    run_id: uuid.UUID | None = None,
) -> bool:
    """Move `candidate` to `new`. Returns False (and writes nothing) when it's already there.

    Raises `StageError` for a move `MOVES` doesn't allow.
    """
    old = candidate.stage
    if old == new:
        return False
    if new not in MOVES[old]:
        raise StageError(f"A candidate can't move from {old} to {new}.")

    search = await session.get(Search, candidate.search_id)
    if search is None:  # the foreign key makes this unreachable short of a concurrent delete
        raise StageError("This candidate's search no longer exists.")

    candidate.stage = new
    await write_log(
        session,
        user_id=search.user_id,
        actor=actor,
        verb="stage.changed",
        subject=subject("candidate", candidate.id),
        data={
            "from": old,
            "to": new,
            "why": why,
            "search_id": str(candidate.search_id),
            "name": candidate.name,
        },
        run_id=run_id,
    )
    return True
