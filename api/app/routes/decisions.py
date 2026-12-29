"""Decisions: what Parley asked the recruiter, open and answered.

- `GET /api/decisions?status=open` lists the open decisions in Needs you's order (hand-offs
  first, then replies, messages, people and suggestions, newest first within each). Decisions
  about a closed search drop out, except suggestions such as the closing note.
- `GET /api/decisions?status=resolved` lists the answered ones, most recently answered first,
  for "Recent decisions" in Ground rules.
- On both, `before` (a decision id) pages on, and the answer's `before` is the cursor to pass
  next, or null at the end.
- Both take `search` and `kind` filters.
- `GET /api/decisions/{id}` answers one decision with its card's current data.
- `POST /api/decisions/{id}/resolve {answer, args?}` answers one, the same as its card's button
  (`app.resolving`). `args` carries an edit made with the answer, such as `{body}` when sending
  an answer.
- `POST /api/decisions/resolve {decision_ids, answer}` answers several at once, all or none: if
  one can't take the answer, nothing changes and the message names who it was.

Each answer resolves the row, applies the change and writes the activity row in one
transaction; the waiting workflow gets its `decided` signal after the commit. Two answers to
the same decision at once (two tabs) take turns: the second is refused with 409, as is a batch
that includes a decision another answer has just closed.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, and_, case, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app import cards, decisions, resolving
from app.auth import CurrentUser
from app.cards.base import key_of
from app.db import Session
from app.decisions import DecisionRefused
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.routes.searches import owned_search
from app.shapes import Channel, DecisionKind, ResumePayload
from app.tables import Candidate, Decision, DecisionStatus, Json, Message, Person, Search, User

router = APIRouter(prefix="/api", tags=["decisions"], responses=UNAUTHENTICATED)

PAGE = 50
MAX_BATCH = 100


class DecisionOut(BaseModel):
    id: str
    kind: DecisionKind
    status: DecisionStatus
    search_id: str | None
    search_title: str
    candidate_id: str | None
    person_id: str | None
    # The person it's about, or empty for a suggestion.
    person_name: str
    message_id: str | None
    payload: Json
    answer: Json | None
    # The card that shows it, for GET /api/cards and POST /api/act.
    card_key: str
    # What it is, or what was decided, in the recruiter's words.
    text: str
    # The answers it takes (`approve`, `skip`, ...), empty once it's answered. A LinkedIn note
    # takes `mark_sent` rather than `approve`, since the recruiter sends it.
    answers: list[str]
    created_at: datetime
    resolved_at: datetime | None


class DecisionDetail(DecisionOut):
    card: cards.Card


class DecisionPage(BaseModel):
    decisions: list[DecisionOut]
    before: str | None


class Resolve(BaseModel):
    answer: resolving.Answer
    args: Json = Field(default_factory=dict)


class ResolveMany(BaseModel):
    decision_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BATCH)
    answer: resolving.Answer


class Resolved(BaseModel):
    resolved: int
    decisions: list[DecisionOut]


Row = tuple[Decision, str | None, Person | None, Channel | None]


def _people(d: Decision) -> str:
    n = len(ResumePayload.model_validate(d.payload).candidate_ids)
    return "1 person" if n == 1 else f"{n} people"


def _open_text(d: Decision, name: str) -> str:
    payload = d.payload
    if d.kind == "person":
        return f"Approve or skip {name}"
    if d.kind == "message":
        guard = str(payload.get("guard") or "")
        return f"Approve the message to {name}" + (f": {guard}" if guard else "")
    if d.kind == "reply":
        summary = str(payload.get("summary") or "")
        return f"{name} replied" + (f": {summary}" if summary else "")
    if d.kind == "handoff":
        why = str(payload.get("why") or "")
        return f"{name} is ready for you" + (f": {why}" if why else "")
    if d.kind == "resume":
        return f"Pick up {_people(d)} an exclusion had stopped"
    return str(payload.get("why") or "A suggestion for this search")


def _resolved_text(d: Decision, name: str, channel: Channel | None) -> str:
    got = d.answer or {}
    if d.kind == "person":
        return f"Approved {name}" if got.get("approve") else f"Skipped {name}"
    if d.kind == "message":
        if not got.get("approve"):
            return f"Discarded the message to {name}"
        if channel == "linkedin":
            return f"Marked the LinkedIn note to {name} sent"
        return f"Approved the message to {name}"
    if d.kind == "reply":
        if got.get("take_over"):
            return f"Took over the conversation with {name}"
        if got.get("send"):
            return f"Sent the answer to {name}"
        return f"Closed {name}'s reply without an answer"
    if d.kind == "handoff":
        return f"Marked {name}'s hand-off handled"
    if d.kind == "resume":
        return f"Picked up {_people(d)} again" if got.get("resume") else f"Left {_people(d)} out"
    why = str(d.payload.get("why") or "")
    verb = "Accepted" if got.get("accept") else "Dismissed"
    return f"{verb} a suggestion" + (f": {why}" if why else "")


def decision_out(
    d: Decision, title: str | None, person: Person | None, channel: Channel | None
) -> DecisionOut:
    name = person.name if person else ""
    if d.status == "open":
        text = _open_text(d, name)
    elif d.status == "resolved":
        text = _resolved_text(d, name, channel)
    else:
        text = "Parley moved on without this"
    card_type, ref = decisions.card_of(d)
    return DecisionOut(
        id=str(d.id),
        kind=d.kind,
        status=d.status,
        search_id=str(d.search_id) if d.search_id else None,
        search_title=title or "",
        candidate_id=str(d.candidate_id) if d.candidate_id else None,
        person_id=str(person.id) if person else None,
        person_name=name,
        message_id=str(d.message_id) if d.message_id else None,
        payload=d.payload,
        answer=d.answer,
        card_key=key_of(card_type, ref),
        text=text,
        answers=resolving.answers_for(d.kind, channel) if d.status == "open" else [],
        created_at=d.created_at,
        resolved_at=d.resolved_at,
    )


def _with_names(user: User) -> Select[Decision, str | None, Person | None, Channel | None]:
    return (
        select(Decision, Search.title, Person, Message.channel)
        .outerjoin(Search, Search.id == Decision.search_id)
        .outerjoin(Candidate, Candidate.id == Decision.candidate_id)
        .outerjoin(Person, Person.id == Candidate.person_id)
        .outerjoin(Message, Message.id == Decision.message_id)
        .where(Decision.user_id == user.id)
    )


async def _owned(session: AsyncSession, user: User, decision_id: uuid.UUID) -> Row:
    found = (await session.execute(_with_names(user).where(Decision.id == decision_id))).first()
    if found is None:
        raise not_found("That decision")
    return found[0], found[1], found[2], found[3]


@router.get("/decisions", response_model=DecisionPage, responses=errors(404, 422))
async def list_decisions(
    user: CurrentUser,
    session: Session,
    status: Literal["open", "resolved"] = "open",
    search: uuid.UUID | None = None,
    kind: DecisionKind | None = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> DecisionPage:
    query = _with_names(user).where(Decision.status == status)
    if search is not None:
        await owned_search(session, user, search)
        query = query.where(Decision.search_id == search)
    if kind is not None:
        query = query.where(Decision.kind == kind)
    cursor = None
    if before is not None:
        cursor = await session.get(Decision, before)
        if cursor is None or cursor.user_id != user.id:
            raise problem(422, "bad_cursor", "That page of decisions couldn't be found.")
    if status == "open":
        query = query.where(
            (Search.id.is_(None)) | (Search.status != "closed") | (Decision.kind == "proposal")
        )
        rank = case(decisions.URGENCY, value=Decision.kind, else_=9)
        if cursor is not None:
            at = decisions.URGENCY.get(cursor.kind, 9)
            newer = tuple_(Decision.created_at, Decision.id) < tuple_(cursor.created_at, cursor.id)
            query = query.where(or_(rank > at, and_(rank == at, newer)))
        query = query.order_by(rank, Decision.created_at.desc(), Decision.id.desc())
    else:
        if cursor is not None:
            if cursor.resolved_at is None:
                raise problem(422, "bad_cursor", "That page of decisions couldn't be found.")
            query = query.where(
                tuple_(Decision.resolved_at, Decision.id) < tuple_(cursor.resolved_at, cursor.id)
            )
        query = query.order_by(Decision.resolved_at.desc(), Decision.id.desc())
    rows = (await session.execute(query.limit(limit + 1))).all()
    page = [decision_out(*row) for row in rows[:limit]]
    return DecisionPage(decisions=page, before=page[-1].id if len(rows) > limit else None)


@router.get("/decisions/{decision_id}", response_model=DecisionDetail, responses=errors(404))
async def get_decision(
    decision_id: uuid.UUID, user: CurrentUser, session: Session
) -> DecisionDetail:
    row = await _owned(session, user, decision_id)
    out = decision_out(*row)
    return DecisionDetail(**out.model_dump(), card=await cards.load(session, user, out.card_key))


@router.post(
    "/decisions/{decision_id}/resolve",
    response_model=DecisionDetail,
    responses=errors(404, 409, 422),
)
async def resolve_decision(
    decision_id: uuid.UUID, body: Resolve, user: CurrentUser, session: Session
) -> DecisionDetail:
    d, title, person, channel = await _owned(session, user, decision_id)
    try:
        card = await resolving.answer(session, user, d, body.answer, body.args)
    except CardNotFound:
        raise not_found("That decision") from None
    await session.refresh(d)
    return DecisionDetail(**decision_out(d, title, person, channel).model_dump(), card=card)


@router.post("/decisions/resolve", response_model=Resolved, responses=errors(404, 409, 422))
async def resolve_many(body: ResolveMany, user: CurrentUser, session: Session) -> Resolved:
    ids = list(dict.fromkeys(body.decision_ids))
    found = (await session.execute(_with_names(user).where(Decision.id.in_(ids)))).all()
    by_id = {row[0].id: (row[0], row[1], row[2], row[3]) for row in found}
    if len(by_id) != len(ids):
        raise not_found("One of those decisions")
    await resolving.hold(session, [by_id[i][0] for i in ids])
    out: list[DecisionOut] = []
    for decision_id in ids:
        d, title, person, channel = by_id[decision_id]
        try:
            await resolving.answer(session, user, d, body.answer, {})
        except (ActionRefused, BadArgs, CardNotFound, DecisionRefused) as e:
            who = person.name if person else (title or "A suggestion")
            raise problem(409, "action_refused", f"{who}: {e} Nothing was changed.") from None
        await session.refresh(d)
        out.append(decision_out(d, title, person, channel))
    return Resolved(resolved=len(out), decisions=out)
