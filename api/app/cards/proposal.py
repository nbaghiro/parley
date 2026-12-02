"""The `proposal` card: a change Parley suggests, such as a rubric change or a closing note.

Ref: `decision:<id>`, a `proposal` decision. Data: the search, what would change, why, and the
decision's status. Actions: `accept` (the change is applied to the search and the decision
resolved; accepting the closing note writes it to everyone still in conversation and sends it)
and `dismiss`.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, outreach, searches, signals
from app.activity import record
from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.replies import default_subject
from app.shapes import ProposalPayload
from app.tables import Candidate, Decision, Message, Person, Search, User

TYPE = "proposal"


class ProposalCard(CardData):
    type: Literal["proposal"] = "proposal"
    decision_id: str
    search_id: str | None
    search_title: str | None
    change: dict[str, Any]
    why: str
    status: Literal["open", "resolved", "withdrawn"]
    accepted: bool | None
    created_at: datetime
    can_accept: bool
    can_dismiss: bool


def ref_of(decision: Decision) -> str:
    return f"decision:{decision.id}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Decision, Search | None]:
    if ref.kind != "decision":
        raise CardNotFound
    try:
        decision_id = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    d = await session.scalar(
        select(Decision).where(
            Decision.id == decision_id, Decision.user_id == user.id, Decision.kind == "proposal"
        )
    )
    if d is None:
        raise CardNotFound
    search = await session.get(Search, d.search_id) if d.search_id else None
    return d, search


def card(d: Decision, search: Search | None) -> ProposalCard:
    payload = ProposalPayload.model_validate(d.payload)
    # A closed search's plan can't change, but a proposal that changes nothing (the closing
    # note) can still be answered.
    open_ = d.status == "open" and (
        search is None or search.status != "closed" or not payload.change
    )
    ref = ref_of(d)
    return ProposalCard(
        key=key_of(TYPE, ref),
        ref=ref,
        decision_id=str(d.id),
        search_id=str(search.id) if search else None,
        search_title=search.title if search else None,
        change=payload.change,
        why=payload.why,
        status=d.status,
        accepted=bool((d.answer or {}).get("accept")) if d.answer is not None else None,
        created_at=d.created_at,
        can_accept=open_,
        can_dismiss=open_,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> ProposalCard:
    return card(*await _owned(session, user, ref))


async def apply_change(session: AsyncSession, search: Search, change: dict[str, Any]) -> None:
    """Apply a proposal's change: brief sections by name, anything else as search rules."""
    rules: dict[str, Any] = {}
    for key, value in change.items():
        if key in searches.EDITABLE:
            await searches.edit_section(session, search, key, value, by="you")
        else:
            rules[key] = value
    if rules:
        await searches.set_rules(session, search, rules, actor="you")


# The suggestion a closed search makes when people are still in conversation.
CLOSING_NOTE = "closing_note"
IN_CONVERSATION = ("contacted", "replied", "interested")


def closing_note(user: User, search: Search, person: Person) -> str:
    me = user.name.split()[0] if user.name.split() else user.name
    first = person.name.split()[0] if person.name.split() else person.name
    state = "has been filled" if search.closed_reason == "filled" else "is no longer open"
    return (
        f"Hi {first}, a quick note to let you know the {search.title} role {state}, so I won't "
        f"follow up about it. Thanks for taking the time to talk.\n\n{me}"
    )


async def send_closing_notes(session: AsyncSession, user: User, search: Search) -> int:
    """Write the closing note to everyone still in conversation by email, approved (accepting
    the suggestion is the approval), and wake their workflows to send it. Returns how many."""
    rows = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(
                Candidate.search_id == search.id,
                Candidate.stage.in_(IN_CONVERSATION),
                Person.do_not_contact.is_(None),
                Person.email.is_not(None),
            )
        )
    ).all()
    n = 0
    for c, p in rows:
        written = await session.scalar(
            select(Message.id).where(
                Message.candidate_id == c.id, Message.key == outreach.CLOSING_KEY
            )
        )
        if written is not None:
            continue
        first = await session.scalar(
            select(Message.subject)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                Message.channel == "email",
                Message.status == "sent",
            )
            .order_by(Message.sent_at)
            .limit(1)
        )
        session.add(
            Message(
                user_id=user.id,
                candidate_id=c.id,
                channel="email",
                direction="out",
                key=outreach.CLOSING_KEY,
                author="parley",
                status="approved",
                subject=default_subject(first) or None,
                body=closing_note(user, search, p),
                due_at=datetime.now(UTC),
            )
        )
        signals.start(
            session,
            "CandidateWorkflow",
            signals.candidate_workflow(c.id),
            {"candidate_id": str(c.id)},
        )
        n += 1
    await session.flush()
    return n


async def accept(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d, search = await _owned(session, user, ref)
    if d.status != "open":
        raise ActionRefused("This suggestion has already been answered.")
    change = ProposalPayload.model_validate(d.payload).change
    if change:
        if search is None:
            raise BadArgs("This suggestion isn't about a search, so there's nothing to change.")
        await apply_change(session, search, change)
    if d.key == CLOSING_NOTE and search is not None:
        await send_closing_notes(session, user, search)
    await decisions.resolve(session, d, {"accept": True})
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="proposal.accepted",
        search_id=d.search_id,
        data={"decision_id": str(d.id)},
    )


async def dismiss(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d, _ = await _owned(session, user, ref)
    if d.status != "open":
        return
    await decisions.resolve(session, d, {"accept": False})
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="proposal.dismissed",
        search_id=d.search_id,
        data={"decision_id": str(d.id)},
    )


ACTIONS = {"accept": accept, "dismiss": dismiss}
