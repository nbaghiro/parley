"""Decisions (`.docs/data-model.md` sections 2.8 and 4.2): Needs you, and the record of what the
recruiter decided.

A workflow that reaches a gate asks (`ask`): one row keyed by `(workflow_id, key)`, so a retried
activity can't ask twice. The recruiter acts in one transaction: the row is resolved
(`resolve`), the change applied and an activity row written; after the commit the waiting
workflow gets a `decided` signal with the decision id. When the workflow moves on without the
decision (a reply arrives while a follow-up waits), the row is `withdrawn`.

Needs you is the open rows plus the recruiter's failed connections (`needs`), hand-offs first.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import ValidationError
from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.shapes import ANSWERS, PAYLOADS, DecisionKind, NextStep, dump
from app.tables import Candidate, Connection, Decision, Json, Search

# Needs you's order: what's most urgent first.
URGENCY: dict[DecisionKind, int] = {
    "handoff": 0,
    "reply": 1,
    "message": 2,
    "person": 3,
    "proposal": 4,
    "resume": 5,
}
GATES: tuple[DecisionKind, ...] = ("message", "reply", "handoff")


class DecisionRefused(ValueError):
    """The decision can't take this answer (it's closed, or the answer doesn't fit)."""


def payload_of(kind: DecisionKind, payload: Mapping[str, object] | None) -> Json:
    return dump(PAYLOADS[kind].model_validate(payload or {}))


async def ask(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: DecisionKind,
    workflow_id: str,
    key: str,
    search_id: uuid.UUID | None = None,
    candidate_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    payload: Mapping[str, object] | None = None,
    label: str = "Waiting for you",
) -> Decision:
    """Open a decision, or find the one this workflow already opened under `key`. For a gate
    on a candidate (a message, a reply or a hand-off), the candidate's next step becomes
    "waiting for you"."""
    await session.execute(
        insert(Decision)
        .values(
            user_id=user_id,
            kind=kind,
            workflow_id=workflow_id,
            key=key,
            search_id=search_id,
            candidate_id=candidate_id,
            message_id=message_id,
            payload=payload_of(kind, payload),
        )
        .on_conflict_do_nothing(index_elements=[Decision.workflow_id, Decision.key])
    )
    row = await session.scalar(
        select(Decision).where(Decision.workflow_id == workflow_id, Decision.key == key)
    )
    assert row is not None
    if kind in GATES and candidate_id is not None and row.status == "open":
        candidate = await session.get(Candidate, candidate_id)
        if candidate is not None:
            candidate.next_step = NextStep(
                kind="wait_you",
                label=label,
                decision_id=str(row.id),
                message_id=str(message_id) if message_id else None,
            )
    await session.flush()
    return row


ANSWERED = "This has already been answered."


def settled(session: AsyncSession) -> set[uuid.UUID]:
    """The decisions this session resolved or withdrew, so an answer can tell its own work
    from someone else's (`app.resolving.answer`)."""
    found: set[uuid.UUID] = session.info.setdefault("settled_decisions", set())
    return found


async def resolve(
    session: AsyncSession,
    decision: Decision,
    answer: Mapping[str, object],
    *,
    signal: bool = True,
) -> None:
    """Record the answer, holding the row. Raises `DecisionRefused` when the decision was
    already resolved or withdrawn (another tab or the workflow got there first) and for an
    answer that doesn't fit the kind."""
    await session.refresh(decision, with_for_update=True)
    if decision.status != "open":
        raise DecisionRefused(ANSWERED)
    try:
        shape = ANSWERS[decision.kind].model_validate(answer)
    except ValidationError as e:
        raise DecisionRefused(f"That answer doesn't fit a {decision.kind} decision.") from e
    decision.status = "resolved"
    decision.answer = dump(shape)
    decision.resolved_at = datetime.now(UTC)
    await session.flush()
    settled(session).add(decision.id)
    if signal:
        signals.queue(session, decision.workflow_id, "decided", {"decision_id": str(decision.id)})


async def withdraw(session: AsyncSession, decision: Decision) -> bool:
    """Withdraw an open decision, holding the row so an answer given meanwhile stands.
    Returns False when it was already closed."""
    await session.refresh(decision, with_for_update=True)
    if decision.status != "open":
        return False
    decision.status = "withdrawn"
    decision.resolved_at = datetime.now(UTC)
    await session.flush()
    settled(session).add(decision.id)
    return True


async def open_for(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: DecisionKind | None = None,
    search_id: uuid.UUID | None = None,
    candidate_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
) -> list[Decision]:
    query = select(Decision).where(Decision.user_id == user_id, Decision.status == "open")
    if kind is not None:
        query = query.where(Decision.kind == kind)
    if search_id is not None:
        query = query.where(Decision.search_id == search_id)
    if candidate_id is not None:
        query = query.where(Decision.candidate_id == candidate_id)
    if message_id is not None:
        query = query.where(Decision.message_id == message_id)
    return list((await session.scalars(query.order_by(Decision.created_at))).all())


async def open_one(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: DecisionKind,
    candidate_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
) -> Decision | None:
    found = await open_for(
        session, user_id=user_id, kind=kind, candidate_id=candidate_id, message_id=message_id
    )
    return found[-1] if found else None


async def withdraw_for(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    candidate_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    kinds: tuple[DecisionKind, ...] = ("person", "message", "reply", "handoff"),
) -> int:
    rows = [
        d
        for d in await open_for(
            session, user_id=user_id, candidate_id=candidate_id, message_id=message_id
        )
        if d.kind in kinds
    ]
    for d in rows:
        await withdraw(session, d)
    return len(rows)


Group = Literal["handoffs", "replies", "drafts", "people", "proposals", "connections"]
GROUPS: tuple[Group, ...] = ("handoffs", "replies", "drafts", "people", "proposals", "connections")
GROUP_OF: dict[DecisionKind, Group] = {
    "handoff": "handoffs",
    "reply": "replies",
    "message": "drafts",
    "person": "people",
    "proposal": "proposals",
    "resume": "proposals",
}
LABELS: dict[Group, str] = {
    "handoffs": "Handed to you",
    "replies": "Replies",
    "drafts": "Messages to approve",
    "people": "People to review",
    "proposals": "Suggestions",
    "connections": "Connections",
}


@dataclass(frozen=True)
class Item:
    group: Group
    # The card that shows it: its type and ref.
    type: str
    ref: str
    decision_id: uuid.UUID | None
    search_id: uuid.UUID | None
    search_title: str
    at: datetime

    @property
    def key(self) -> str:
        return f"{self.type}:{self.ref}"


@dataclass
class Needs:
    groups: dict[Group, list[Item]] = field(default_factory=lambda: {g: [] for g in GROUPS})

    @property
    def total(self) -> int:
        return sum(len(items) for items in self.groups.values())

    def items(self) -> list[Item]:
        return [i for g in GROUPS for i in self.groups[g]]


def card_of(d: Decision) -> tuple[str, str]:
    """The card a decision shows as: its type and ref."""
    if d.kind == "person" or d.kind == "handoff":
        return "person", f"candidate:{d.candidate_id}"
    if d.kind == "message":
        return "draft", f"message:{d.message_id}"
    if d.kind == "reply":
        reply_id = d.payload.get("reply_id")
        return "reply", f"message:{reply_id or d.message_id}"
    if d.kind == "resume":
        return "resume", f"decision:{d.id}"
    return "proposal", f"decision:{d.id}"


async def needs(
    session: AsyncSession, user_id: uuid.UUID, *, search_id: uuid.UUID | None = None
) -> Needs:
    """Every open decision (on searches that aren't closed, except proposals, such as the
    closing note a closed search asks about), and the failed connections."""
    out = Needs()
    query = (
        select(Decision, Search.title)
        .outerjoin(Search, Search.id == Decision.search_id)
        .where(
            Decision.user_id == user_id,
            Decision.status == "open",
            (Search.id.is_(None)) | (Search.status != "closed") | (Decision.kind == "proposal"),
        )
    )
    if search_id is not None:
        query = query.where(Decision.search_id == search_id)
    rank = case(URGENCY, value=Decision.kind, else_=9)
    rows = (await session.execute(query.order_by(rank, Decision.created_at.desc()))).all()
    for d, title in rows:
        card_type, ref = card_of(d)
        out.groups[GROUP_OF[d.kind]].append(
            Item(GROUP_OF[d.kind], card_type, ref, d.id, d.search_id, title or "", d.created_at)
        )
    if search_id is None:
        failed = (
            await session.scalars(
                select(Connection).where(
                    Connection.user_id == user_id, Connection.status == "failed"
                )
            )
        ).all()
        for c in failed:
            out.groups["connections"].append(
                Item(
                    "connections",
                    "connection",
                    f"connection:{c.provider}",
                    None,
                    None,
                    "",
                    c.checked_at or c.created_at,
                )
            )
    return out


async def counts_by_search(session: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, int]:
    counts: dict[uuid.UUID, int] = {}
    for item in (await needs(session, user_id)).items():
        if item.search_id is not None:
            counts[item.search_id] = counts.get(item.search_id, 0) + 1
    return counts
