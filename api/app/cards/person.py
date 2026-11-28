"""The `person` card (plan section 5): one candidate, as the candidate sheet shows them.

Ref: `candidate:<id>`. Data: the profile and career, the fit and whether they're proposed, the
stage, every rubric line with its weight, verdict and evidence, how to reach them (work email
and LinkedIn), and where they came from (`origin`, the provenance plan section 10 requires).

Actions: `approve`, `skip` and `undo` (back to waiting). Each refuses with a reason when the
candidate's stage doesn't allow it, for example once they've been contacted.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, outreach, scoring
from app.cards.base import Args, CardData, CardNotFound, Ref, key_of
from app.cards.people import Reach, SearchStatus, Stage, reach_of
from app.outreach import EmailStatus
from app.shapes import Brief, Origin, Profile
from app.tables import Candidate, Search, User

TYPE = "person"


class VerdictLine(BaseModel):
    line: str
    weight: int
    # Null when this rubric line hasn't been scored for the person.
    result: Literal["met", "partial", "missed"] | None
    evidence: str


class PersonCard(CardData):
    type: Literal["person"] = "person"
    candidate_id: str
    search_id: str
    search_title: str
    search_status: SearchStatus
    name: str
    profile: Profile
    fit: int | None
    line: int
    proposed: bool
    reason: str
    stage: Stage
    verdicts: list[VerdictLine]
    reach: Reach
    origin: Origin
    created_at: datetime
    # Which decisions the stage allows right now.
    can_approve: bool
    can_skip: bool
    can_undo: bool


def ref_of(candidate: Candidate) -> str:
    return f"candidate:{candidate.id}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Candidate, Search]:
    if ref.kind != "candidate":
        raise CardNotFound
    return await candidates.owned(session, user, ref.id)


def card(candidate: Candidate, search: Search, status: EmailStatus | None = None) -> PersonCard:
    brief = Brief.model_validate(search.brief)
    verdicts = scoring.verdicts_of(candidate.verdicts)
    scored = scoring.score(candidate.stage, candidate.verdicts, brief)
    ref = ref_of(candidate)
    open_search = search.status != "closed"
    stage = candidate.stage
    return PersonCard(
        key=key_of(TYPE, ref),
        ref=ref,
        candidate_id=str(candidate.id),
        search_id=str(search.id),
        search_title=search.title,
        search_status=search.status,
        name=candidate.name,
        profile=Profile.model_validate(candidate.profile),
        fit=scored.fit,
        line=brief.line.value,
        proposed=scored.proposed,
        reason=scored.reason,
        stage=stage,
        verdicts=[
            VerdictLine(line=x.line, weight=x.weight, result=x.result, evidence=x.evidence)
            for x in scoring.lines(verdicts, brief.rubric.value)
        ],
        reach=reach_of(candidate, status),
        origin=Origin.model_validate(candidate.origin),
        created_at=candidate.created_at,
        can_approve=open_search and stage in candidates.FROM["approve"],
        can_skip=open_search and stage in candidates.FROM["skip"],
        can_undo=open_search and stage in candidates.FROM["undo"],
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PersonCard:
    candidate, search = await _owned(session, user, ref)
    return card(candidate, search, await outreach.email_status(session, user.id, candidate))


async def _decide(
    session: AsyncSession, user: User, ref: Ref, decision: candidates.Decision
) -> None:
    candidate, search = await _owned(session, user, ref)
    why = {
        "approve": "Approved from their profile",
        "skip": "Skipped from their profile",
        "undo": "Moved back from their profile",
    }[decision]
    await candidates.decide(session, search, [candidate], decision, actor="user", why=why)


async def approve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "approve")


async def skip(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "skip")


async def undo(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "undo")


ACTIONS = {"approve": approve, "skip": skip, "undo": undo}
