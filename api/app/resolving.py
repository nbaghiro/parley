"""Answering a decision: each answer runs the card action its button runs, so Needs you, the
decisions API and chat all change the same rows the same way (`.docs/data-model.md` section 4.2).

The action resolves the decision, applies the change and writes the activity row in the
caller's transaction; the `decided` signal goes after the commit.
"""

from typing import Any, Literal, get_args

from sqlalchemy.ext.asyncio import AsyncSession

from app import cards, decisions
from app.cards.base import ActionRefused
from app.tables import Decision, User

Answer = Literal[
    "approve", "skip", "discard", "send", "take_over", "not_now", "handled", "accept", "dismiss"
]
ANSWER_WORDS: tuple[str, ...] = get_args(Answer)

# What each answer does on each kind of decision: the card action the button runs.
VERBS: dict[str, dict[str, str]] = {
    "person": {"approve": "approve", "skip": "skip"},
    "message": {"approve": "approve", "discard": "discard"},
    "reply": {"send": "send_answer", "take_over": "take_over", "not_now": "not_now"},
    "handoff": {"handled": "resolve"},
    "proposal": {"accept": "accept", "dismiss": "dismiss"},
}


def verb_for(decision: Decision, answer: str) -> str:
    """The card action for `answer`. Raises `ActionRefused` when the kind doesn't take it."""
    verb = VERBS[decision.kind].get(answer)
    if verb is None:
        allowed = " or ".join(VERBS[decision.kind])
        raise ActionRefused(f"A {decision.kind} decision takes {allowed}.")
    return verb


async def answer(
    session: AsyncSession,
    user: User,
    decision: Decision,
    word: str,
    args: dict[str, Any] | None = None,
) -> Any:
    """Answer an open decision with the card action for `word`, and return the refreshed card.
    Raises `ActionRefused` when it's already answered or the answer doesn't fit, and whatever
    the card action raises."""
    verb = verb_for(decision, word)
    if decision.status != "open":
        raise ActionRefused("This has already been answered.")
    card_type, ref = decisions.card_of(decision)
    return await cards.act(session, user, verb, f"{card_type}:{ref}", args or {})
