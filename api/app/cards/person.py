"""The `person` card (plan section 5): one candidate, as the candidate sheet shows them.

Ref: `candidate:<id>`. Data: the profile and career, the fit and whether they're proposed, the
stage, every rubric line with its weight, verdict and evidence, how to reach them (work email
and LinkedIn), and where they came from (`origin`, the provenance plan section 10 requires).

Actions: `approve`, `skip` and `undo` (back to waiting). Each refuses with a reason when the
candidate's stage doesn't allow it, for example once they've been contacted. `resolve` (M5)
marks a handed-off person done: they stay handed to the recruiter but leave What needs you.
`log_reply {body}` (M5) records a reply the person sent on LinkedIn, which Parley can't read:
it stops the follow-ups and the reply job reads it and drafts a LinkedIn answer, as for an
email reply (`app.replies.record_linkedin_reply`).
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, outreach, replies, scoring
from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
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
    # Handed to the recruiter and still on What needs you: `resolve` takes them off.
    can_resolve: bool
    # Written to, so a reply they sent on LinkedIn can be recorded (`log_reply`).
    can_log_reply: bool


def ref_of(candidate: Candidate) -> str:
    return f"candidate:{candidate.id}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Candidate, Search]:
    if ref.kind != "candidate":
        raise CardNotFound
    return await candidates.owned(session, user, ref.id)


def card(
    candidate: Candidate,
    search: Search,
    status: EmailStatus | None = None,
    *,
    handoff_open: bool = False,
) -> PersonCard:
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
        can_resolve=open_search and stage == "handed_off" and handoff_open,
        can_log_reply=open_search and stage in replies.REPLYABLE_STAGES,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PersonCard:
    candidate, search = await _owned(session, user, ref)
    return card(
        candidate,
        search,
        await outreach.email_status(session, user.id, candidate),
        handoff_open=await replies.handoff_open(session, user.id, candidate),
    )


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


async def resolve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    candidate, search = await _owned(session, user, ref)
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    await replies.mark_handoff_done(session, user, candidate, search, actor="user")


async def log_reply(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    candidate, search = await _owned(session, user, ref)
    body = args.get("body")
    if not isinstance(body, str):
        raise BadArgs("Paste what they wrote on LinkedIn.")
    await replies.record_linkedin_reply(session, user, candidate, search, body, actor="user")


ACTIONS = {
    "approve": approve,
    "skip": skip,
    "undo": undo,
    "resolve": resolve,
    "log_reply": log_reply,
}
