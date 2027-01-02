"""The `proposal` card: a change Parley suggests, such as a rubric change or a closing note.

Ref: `decision:<id>`, a `proposal` decision. Data: the search, what would change, why, the
decision's status and, for the closing note, each person it goes to with the note itself.
Actions: `accept` (the change is applied to the search and the decision resolved; accepting the
closing note writes it to those people and sends it at once) and `dismiss`. A suggestion about a
section or rule that changes before it's answered is withdrawn (`searches.withdraw_overtaken`), so
accepting it can't undo the newer value.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, outreach, searches, signals
from app.activity import record
from app.cards.base import Args, CardData, Ref, key_of, owned_decision
from app.people import excluded
from app.refusals import ActionRefused, BadArgs
from app.replies import default_subject
from app.shapes import EDITABLE, ProposalPayload, effective_rules
from app.stage import IN_CONVERSATION
from app.status import first_name
from app.tables import (
    Candidate,
    Decision,
    DecisionStatus,
    Message,
    Person,
    PersonEmail,
    Search,
    User,
)

TYPE = "proposal"


class ClosingNote(BaseModel):
    name: str
    body: str


class ProposalCard(CardData):
    type: Literal["proposal"] = "proposal"
    decision_id: str
    search_id: str | None
    search_title: str | None
    change: dict[str, JsonValue]
    why: str
    status: DecisionStatus
    accepted: bool | None
    created_at: datetime
    can_accept: bool
    can_dismiss: bool
    # The closing note's suggestion, while open: each person it would go to and the note.
    notes: list[ClosingNote]


def ref_of(decision: Decision) -> str:
    return f"decision:{decision.id}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Decision, Search | None]:
    d = await owned_decision(session, user, ref, "proposal")
    search = await session.get(Search, d.search_id) if d.search_id else None
    return d, search


async def card(
    session: AsyncSession, user: User, d: Decision, search: Search | None
) -> ProposalCard:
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
        accepted=bool(d.answer.get("accept")) if d.answer is not None else None,
        created_at=d.created_at,
        can_accept=open_,
        can_dismiss=open_,
        notes=[
            ClosingNote(name=p.name, body=closing_note(user, search, p))
            for _, p in await closing_recipients(session, user, search)
        ]
        if open_ and d.key == CLOSING_NOTE and search is not None
        else [],
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> ProposalCard:
    return await card(session, user, *await _owned(session, user, ref))


async def apply_change(session: AsyncSession, search: Search, change: Mapping[str, object]) -> None:
    """Apply a proposal's change: brief sections by name, anything else as search rules."""
    rules: dict[str, object] = {}
    for key, value in change.items():
        if key in EDITABLE:
            await searches.edit_section(session, search, key, value, by="you")
        else:
            rules[key] = value
    if rules:
        await searches.set_rules(session, search, rules, actor="you")


# The suggestion a closed search makes when people who replied are still in conversation.
CLOSING_NOTE = "closing_note"


def closing_note(user: User, search: Search, person: Person) -> str:
    me, first = first_name(user.name), first_name(person.name)
    state = "has been filled" if search.closed_reason == "filled" else "is no longer open"
    return (
        f"Hi {first}, a quick note to let you know the {search.title} role {state}, so I won't "
        f"follow up about it. Thanks for taking the time to talk.\n\n{me}"
    )


async def closing_recipients(
    session: AsyncSession, user: User, search: Search
) -> list[tuple[Candidate, Person]]:
    """Everyone who replied and is still in conversation by email, whom the exclusions don't
    rule out and who has no closing note yet. Someone who never wrote back gets none: the
    sequence stopping is all they need. A person the recruiter paused gets none either: pause
    means nothing goes, and a closed search can't be resumed."""
    replied = select(Message.id).where(
        Message.candidate_id == Candidate.id, Message.direction == "in"
    )
    rows = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(
                Candidate.search_id == search.id,
                Candidate.stage.in_(IN_CONVERSATION),
                replied.exists(),
                Candidate.paused_at.is_(None),
                Person.do_not_contact.is_(None),
                select(PersonEmail.id).where(PersonEmail.person_id == Person.id).exists(),
            )
        )
    ).all()
    account = effective_rules(user.rules, search.rules)
    out: list[tuple[Candidate, Person]] = []
    for c, p in rows:
        if excluded(account, p) is not None:
            continue
        written = await session.scalar(
            select(Message.id).where(
                Message.candidate_id == c.id, Message.key == outreach.CLOSING_KEY
            )
        )
        if written is None:
            out.append((c, p))
    return out


async def send_closing_notes(session: AsyncSession, user: User, search: Search) -> int:
    """Write the closing note to each of `closing_recipients`, approved (accepting the
    suggestion is the approval), and wake their workflows to send it. Returns how many."""
    n = 0
    for c, p in await closing_recipients(session, user, search):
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
        signals.start_candidate(session, c.id)
        n += 1
    await session.flush()
    return n


async def _locked(session: AsyncSession, user: User, ref: Ref) -> tuple[Decision, Search | None]:
    """The suggestion and its search, both held: the search first, in the order a plan change
    takes its locks (its activity row needs the search too), then the decision."""
    d, search = await _owned(session, user, ref)
    if search is not None:
        await searches.lock(session, search)
    await session.refresh(d, with_for_update=True)
    if d.status != "open":
        raise ActionRefused("This suggestion has already been answered.")
    return d, search


async def accept(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d, search = await _locked(session, user, ref)
    change = ProposalPayload.model_validate(d.payload).change
    if change and search is None:
        raise BadArgs("This suggestion isn't about a search, so there's nothing to change.")
    # Resolved before the change applies, so the change withdraws only the other suggestions
    # it overtakes.
    await decisions.resolve(session, d, {"accept": True})
    if change and search is not None:
        await apply_change(session, search, change)
    if d.key == CLOSING_NOTE and search is not None:
        await send_closing_notes(session, user, search)
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="proposal.accepted",
        search_id=d.search_id,
        data={"decision_id": str(d.id)},
    )


async def dismiss(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d, _ = await _locked(session, user, ref)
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
