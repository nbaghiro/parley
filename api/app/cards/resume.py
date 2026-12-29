"""The `resume` card: the people a lifted exclusion had stopped, offered back in one card.

Ref: `decision:<id>`, a `resume` decision (`app.people.ask_to_resume`). Data: the people it
lists, each with their search and stage, and the decision's status. While it's open, the list
leaves out anyone who can't be picked up any more (on the never-contact list, ruled out again,
their search closed, or already moving again).

Actions:

- `resume`: everyone still listed is picked up where they stopped, under their search's rules
  as they are now. Someone approved or contacted has their sequence started again, so the next
  step is drafted and goes through the autonomy gate. Someone who had replied gets their reply
  back in Needs you as a fresh `reply` decision, so the recruiter chooses what to answer and
  nothing goes without them (the answer the exclusion cancelled stays cancelled). Someone who
  was waiting for review is proposed again: asked about, or approved under Autopilot when the
  pipeline has room, now or when a place frees up.
- `dismiss`: they stay as they are. The recruiter can still approve them one by one.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions, signals
from app.activity import record
from app.cards.base import Args, CardData, Ref, key_of, ref_uuid
from app.people import held_back, withdrawn_reply
from app.refusals import ActionRefused, CardNotFound
from app.shapes import ResumePayload
from app.tables import Candidate, Decision, DecisionStatus, Person, Search, Stage, User

TYPE = "resume"


class ResumePerson(BaseModel):
    candidate_id: str
    name: str
    company: str
    search_id: str
    search_title: str
    stage: Stage


class ResumeCard(CardData):
    type: Literal["resume"] = "resume"
    decision_id: str
    people: list[ResumePerson]
    status: DecisionStatus
    # Null while it's open; then whether the recruiter chose Resume.
    resumed: bool | None
    created_at: datetime
    can_resume: bool
    can_dismiss: bool


def ref_of(decision: Decision) -> str:
    return f"decision:{decision.id}"


def _listed(d: Decision) -> list[uuid.UUID]:
    return [uuid.UUID(i) for i in ResumePayload.model_validate(d.payload).candidate_ids]


async def _owned(session: AsyncSession, user: User, ref: Ref) -> Decision:
    d = await session.scalar(
        select(Decision).where(
            Decision.id == ref_uuid(ref, "decision"),
            Decision.user_id == user.id,
            Decision.kind == "resume",
        )
    )
    if d is None:
        raise CardNotFound
    return d


async def _people(
    session: AsyncSession, user: User, d: Decision
) -> list[tuple[Candidate, Person, Search]]:
    ids = _listed(d)
    if d.status == "open":
        return await held_back(session, user, ids=ids)
    rows = (
        await session.execute(
            select(Candidate, Person, Search)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.id.in_(ids), Candidate.user_id == user.id)
            .order_by(Candidate.created_at, Candidate.id)
        )
    ).all()
    return [(c, p, s) for c, p, s in rows]


async def load(session: AsyncSession, user: User, ref: Ref) -> ResumeCard:
    d = await _owned(session, user, ref)
    people = await _people(session, user, d)
    open_ = d.status == "open"
    key_ref = ref_of(d)
    return ResumeCard(
        key=key_of(TYPE, key_ref),
        ref=key_ref,
        decision_id=str(d.id),
        people=[
            ResumePerson(
                candidate_id=str(c.id),
                name=p.name,
                company=p.profile.company,
                search_id=str(s.id),
                search_title=s.title,
                stage=c.stage,
            )
            for c, p, s in people
        ],
        status=d.status,
        resumed=bool(d.answer.get("resume")) if d.answer is not None else None,
        created_at=d.created_at,
        can_resume=open_ and bool(people),
        can_dismiss=open_,
    )


async def _locked(session: AsyncSession, user: User, ref: Ref) -> Decision:
    """The decision and everyone it lists, held: the people first, as every action on a
    person takes them, then the decision."""
    d = await _owned(session, user, ref)
    await candidates.lock(session, sorted(_listed(d)))
    await session.refresh(d, with_for_update=True)
    if d.status != "open":
        raise ActionRefused(decisions.ANSWERED)
    return d


async def resume(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d = await _locked(session, user, ref)
    people = await held_back(session, user, ids=_listed(d))
    if not people:
        raise ActionRefused("Nobody on this card can be picked up any more.")
    await decisions.resolve(session, d, {"resume": True}, signal=False)
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    for c, p, s in people:
        await record(
            session,
            user_id=user.id,
            actor="you",
            verb="candidate.restarted",
            search_id=s.id,
            candidate_id=c.id,
            data={"name": p.name},
        )
        if c.stage == "new":
            await candidates.propose(session, user, s, c, p, again=True)
            continue
        reply = await withdrawn_reply(session, c)
        if reply is not None:
            await decisions.ask(
                session,
                user_id=user.id,
                kind="reply",
                workflow_id=signals.candidate_workflow(c.id),
                key=f"reply:{reply.payload['reply_id']}:resumed:{stamp}",
                search_id=s.id,
                candidate_id=c.id,
                payload=reply.payload,
            )
        signals.start_candidate(session, c.id)
    for search_id in sorted({s.id for _, _, s in people}):
        signals.queue(session, signals.search_workflow(search_id), "pipeline_changed")


async def dismiss(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    d = await _locked(session, user, ref)
    await decisions.resolve(session, d, {"resume": False}, signal=False)


ACTIONS = {"resume": resume, "dismiss": dismiss}
