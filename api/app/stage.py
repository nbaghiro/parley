"""`set_stage`: the only way a candidate's stage changes (`.docs/data-model.md` section 4.1).

It checks the move is allowed, updates the row and writes a `candidate.<stage>` activity row in
the same transaction, so the activity history and the candidate can't disagree.

- `new` is waiting for a decision; the recruiter approves or skips it, and can undo either.
- `approved` becomes `contacted` when the first message is sent.
- `contacted` becomes `replied` when the person answers, and a reply read as interest moves them
  to `interested`. Any of these can be handed to the recruiter (`handed_off`).
- `declined` is reachable from every stage, because an opt-out, a bounce or a "no thanks" can
  arrive at any point. It is final.

Pause is never a stage: it's `candidate.paused_at`, `search.status = 'paused'` or
`user.paused_at`.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import record
from app.tables import Actor, Candidate, Stage

MOVES: dict[Stage, frozenset[Stage]] = {
    "new": frozenset({"approved", "skipped", "declined"}),
    "approved": frozenset({"new", "skipped", "contacted", "declined"}),
    "skipped": frozenset({"new", "approved", "declined"}),
    "contacted": frozenset({"replied", "interested", "handed_off", "declined"}),
    "replied": frozenset({"contacted", "interested", "handed_off", "declined"}),
    "interested": frozenset({"handed_off", "declined"}),
    "handed_off": frozenset({"declined"}),
    "declined": frozenset(),
}

# Approved and not yet finished: Parley is writing to them or waiting on them.
IN_OUTREACH: tuple[Stage, ...] = ("approved", "contacted", "replied", "interested")
IN_CONVERSATION: tuple[Stage, ...] = ("contacted", "replied", "interested")
# Everyone Parley has written to who hasn't declined: the People card's "contacted" filter.
CONTACTED: tuple[Stage, ...] = (*IN_CONVERSATION, "handed_off")


class StageError(ValueError):
    """The move isn't allowed from the candidate's current stage."""


async def set_stage(
    session: AsyncSession,
    candidate: Candidate,
    new: Stage,
    *,
    actor: Actor,
    why: str,
    name: str = "",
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
    candidate.stage = new
    await record(
        session,
        user_id=candidate.user_id,
        actor=actor,
        verb=f"candidate.{new}",
        search_id=candidate.search_id,
        candidate_id=candidate.id,
        data={"from": old, "why": why, **({"name": name} if name else {})},
        run_id=run_id,
    )
    return True
