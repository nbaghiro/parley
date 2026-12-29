"""Answering a decision: each answer runs the card action its button runs, so Needs you, the
decisions API and chat all change the same rows the same way (`.docs/data-model.md` section 4.2).

The action resolves the decision, applies the change and writes the activity row in the
caller's transaction; the `decided` signal goes after the commit.
"""

import uuid
from collections.abc import Sequence
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, cards, decisions
from app.cards.base import Args, CardData
from app.refusals import ActionRefused
from app.shapes import Channel, DecisionKind, ResumePayload
from app.tables import Decision, Message, Search, User

Answer = Literal[
    "approve",
    "skip",
    "discard",
    "mark_sent",
    "send",
    "take_over",
    "not_now",
    "handled",
    "accept",
    "dismiss",
    "resume",
]

# What each answer does on each kind of decision: the card action the button runs.
VERBS: dict[DecisionKind, dict[str, str]] = {
    "person": {"approve": "approve", "skip": "skip"},
    "message": {"approve": "approve", "mark_sent": "mark_sent", "discard": "discard"},
    "reply": {"send": "send_answer", "take_over": "take_over", "not_now": "not_now"},
    "handoff": {"handled": "resolve"},
    "proposal": {"accept": "accept", "dismiss": "dismiss"},
    "resume": {"resume": "resume", "dismiss": "dismiss"},
}


def answers_for(kind: DecisionKind, channel: Channel | None) -> list[str]:
    """The answers a decision takes. Parley sends an email once it's approved; a LinkedIn note
    is sent by the recruiter, who then marks it sent."""
    if kind == "message":
        return ["mark_sent", "discard"] if channel == "linkedin" else ["approve", "discard"]
    return list(VERBS[kind])


async def channel_of(session: AsyncSession, decision: Decision) -> Channel | None:
    if decision.message_id is None:
        return None
    return await session.scalar(select(Message.channel).where(Message.id == decision.message_id))


def verb_for(decision: Decision, answer: str, channel: Channel | None = None) -> str:
    """The card action for `answer`. Raises `ActionRefused` when the decision doesn't take it."""
    allowed = answers_for(decision.kind, channel)
    if answer not in allowed:
        raise ActionRefused(f"A {decision.kind} decision takes {' or '.join(allowed)}.")
    return VERBS[decision.kind][answer]


async def hold(session: AsyncSession, batch: Sequence[Decision]) -> None:
    """Before answering several decisions in one transaction, hold every row their actions
    take, in one order: the people (for a `resume` decision, everyone it lists), then the
    messages and replies, then the searches, then the decisions, each by id. Two batches over
    the same decisions then queue rather than deadlock, and the decisions are read afresh, so
    one the other batch answered shows as answered."""
    people = sorted(
        {d.candidate_id for d in batch if d.candidate_id is not None}
        | {
            uuid.UUID(i)
            for d in batch
            if d.kind == "resume"
            for i in ResumePayload.model_validate(d.payload).candidate_ids
        }
    )
    await candidates.lock(session, people)
    messages = sorted(
        {d.message_id for d in batch if d.kind == "message" and d.message_id is not None}
        | {uuid.UUID(str(d.payload["reply_id"])) for d in batch if d.kind == "reply"}
    )
    if messages:
        await session.execute(
            select(Message.id)
            .where(Message.id.in_(messages))
            .order_by(Message.id)
            .with_for_update()
        )
    held = sorted({d.search_id for d in batch if d.kind == "proposal" and d.search_id})
    if held:
        await session.execute(
            select(Search.id).where(Search.id.in_(held)).order_by(Search.id).with_for_update()
        )
    rows = await session.scalars(
        select(Decision)
        .where(Decision.id.in_([d.id for d in batch]))
        .order_by(Decision.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    rows.all()


async def answer(
    session: AsyncSession,
    user: User,
    decision: Decision,
    word: str,
    args: Args | None = None,
    *,
    run_id: uuid.UUID | None = None,
) -> CardData:
    """Answer an open decision with the card action for `word`, and return the refreshed card.
    Raises `ActionRefused` when it's already answered or the answer doesn't fit, and whatever
    the card action raises.

    The action takes its own row's lock first and then resolves the decision. When another
    answer got there first the action may still find a move to make (skipping someone the
    other tab just approved), so an action that didn't settle this decision itself is refused
    once the decision turns out to be closed, and the caller rolls the transaction back."""
    verb = verb_for(decision, word, await channel_of(session, decision))
    if decision.status != "open":
        raise ActionRefused(decisions.ANSWERED)
    card_type, ref = decisions.card_of(decision)
    mine = decisions.settled(session)
    mine.discard(decision.id)
    card = await cards.act(session, user, verb, f"{card_type}:{ref}", args or {}, run_id=run_id)
    if decision.id not in mine:
        await session.refresh(decision)
        if decision.status != "open":
            raise ActionRefused(decisions.ANSWERED)
    return card
