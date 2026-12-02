"""Decisions: what Parley asked the recruiter, open and answered.

- `GET /api/decisions?status=open` lists the open decisions in Needs you's order (hand-offs
  first, then replies, messages, people and suggestions, newest first within each). Decisions
  about a closed search drop out, except suggestions such as the closing note.
- `GET /api/decisions?status=resolved` lists the answered ones, most recently answered first,
  for "Recent decisions" in Ground rules. `before` (a decision id) pages back.
- Both take `search` and `kind` filters.
- `GET /api/decisions/{id}` answers one decision with its card's current data.
- `POST /api/decisions/{id}/resolve {answer, args?}` answers one, the same as its card's button
  (`app.resolving`). `args` carries an edit made with the answer, such as `{body}` when sending
  an answer.
- `POST /api/decisions/resolve {decision_ids, answer}` answers several at once, all or none: if
  one can't take the answer, nothing changes and the message names who it was.

Each answer resolves the row, applies the change and writes the activity row in one
transaction; the waiting workflow gets its `decided` signal after the commit.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app import cards, decisions, resolving
from app.auth import CurrentUser
from app.cards.base import ActionRefused, BadArgs, CardNotFound, key_of
from app.db import Session
from app.decisions import DecisionRefused
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.routes.searches import owned_search
from app.shapes import DecisionKind
from app.tables import Candidate, Decision, Person, Search, User

router = APIRouter(prefix="/api", tags=["decisions"], responses=UNAUTHENTICATED)

PAGE = 50
MAX_BATCH = 100

DecisionStatus = Literal["open", "resolved", "withdrawn"]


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
    payload: dict[str, Any]
    answer: dict[str, Any] | None
    # The card that shows it, for GET /api/cards and POST /api/act.
    card_key: str
    # What it is, or what was decided, in the recruiter's words.
    text: str
    # The answers it takes (`approve`, `skip`, ...), empty once it's answered.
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
    args: dict[str, Any] = Field(default_factory=dict)


class ResolveMany(BaseModel):
    decision_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BATCH)
    answer: resolving.Answer


class Resolved(BaseModel):
    resolved: int
    decisions: list[DecisionOut]


Row = tuple[Decision, str | None, Person | None]


def _open_text(d: Decision, name: str) -> str:
    payload = d.payload or {}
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
    return str(payload.get("why") or "A suggestion for this search")


def _resolved_text(d: Decision, name: str) -> str:
    got = d.answer or {}
    if d.kind == "person":
        return f"Approved {name}" if got.get("approve") else f"Skipped {name}"
    if d.kind == "message":
        return (
            f"Approved the message to {name}"
            if got.get("approve")
            else f"Discarded the message to {name}"
        )
    if d.kind == "reply":
        if got.get("take_over"):
            return f"Took over the conversation with {name}"
        if got.get("send"):
            return f"Sent the answer to {name}"
        return f"Closed {name}'s reply without an answer"
    if d.kind == "handoff":
        return f"Marked {name}'s hand-off handled"
    why = str((d.payload or {}).get("why") or "")
    verb = "Accepted" if got.get("accept") else "Dismissed"
    return f"{verb} a suggestion" + (f": {why}" if why else "")


def decision_out(d: Decision, title: str | None, person: Person | None) -> DecisionOut:
    name = person.name if person else ""
    if d.status == "open":
        text = _open_text(d, name)
    elif d.status == "resolved":
        text = _resolved_text(d, name)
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
        payload=d.payload or {},
        answer=d.answer,
        card_key=key_of(card_type, ref),
        text=text,
        answers=list(resolving.VERBS[d.kind]) if d.status == "open" else [],
        created_at=d.created_at,
        resolved_at=d.resolved_at,
    )


def _with_names(user: User) -> Any:
    return (
        select(Decision, Search.title, Person)
        .outerjoin(Search, Search.id == Decision.search_id)
        .outerjoin(Candidate, Candidate.id == Decision.candidate_id)
        .outerjoin(Person, Person.id == Candidate.person_id)
        .where(Decision.user_id == user.id)
    )


async def _owned(session: AsyncSession, user: User, decision_id: uuid.UUID) -> Row:
    found = (await session.execute(_with_names(user).where(Decision.id == decision_id))).first()
    if found is None:
        raise not_found("That decision")
    return found[0], found[1], found[2]


def _refused(e: Exception) -> Exception:
    if isinstance(e, CardNotFound):
        return not_found("That decision")
    if isinstance(e, BadArgs):
        return problem(422, "bad_args", str(e))
    return problem(409, "action_refused", str(e))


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
    if status == "open":
        if before is not None:
            raise problem(422, "bad_cursor", "Open decisions come in one page.")
        query = query.where(
            (Search.id.is_(None)) | (Search.status != "closed") | (Decision.kind == "proposal")
        )
        rank = case(decisions.URGENCY, value=Decision.kind, else_=9)
        rows = (
            await session.execute(query.order_by(rank, Decision.created_at.desc()).limit(limit + 1))
        ).all()
    else:
        if before is not None:
            cursor = await session.scalar(
                select(Decision.resolved_at).where(
                    Decision.id == before, Decision.user_id == user.id
                )
            )
            if cursor is None:
                raise problem(422, "bad_cursor", "That page of decisions couldn't be found.")
            query = query.where(tuple_(Decision.resolved_at, Decision.id) < tuple_(cursor, before))
        order = (Decision.resolved_at.desc(), Decision.id.desc())
        rows = (await session.execute(query.order_by(*order).limit(limit + 1))).all()
    more = len(rows) > limit
    page = [decision_out(d, title, p) for d, title, p in rows[:limit]]
    return DecisionPage(
        decisions=page,
        before=page[-1].id if more and status == "resolved" and page else None,
    )


@router.get("/decisions/{decision_id}", response_model=DecisionDetail, responses=errors(404))
async def get_decision(
    decision_id: uuid.UUID, user: CurrentUser, session: Session
) -> DecisionDetail:
    d, title, person = await _owned(session, user, decision_id)
    out = decision_out(d, title, person)
    return DecisionDetail(**out.model_dump(), card=await cards.load(session, user, out.card_key))


@router.post(
    "/decisions/{decision_id}/resolve",
    response_model=DecisionDetail,
    responses=errors(404, 409, 422),
)
async def resolve_decision(
    decision_id: uuid.UUID, body: Resolve, user: CurrentUser, session: Session
) -> DecisionDetail:
    d, title, person = await _owned(session, user, decision_id)
    try:
        card = await resolving.answer(session, user, d, body.answer, body.args)
    except (ActionRefused, BadArgs, CardNotFound, DecisionRefused) as e:
        raise _refused(e) from None
    await session.refresh(d)
    return DecisionDetail(**decision_out(d, title, person).model_dump(), card=card)


@router.post("/decisions/resolve", response_model=Resolved, responses=errors(404, 409, 422))
async def resolve_many(body: ResolveMany, user: CurrentUser, session: Session) -> Resolved:
    ids = list(dict.fromkeys(body.decision_ids))
    found = (await session.execute(_with_names(user).where(Decision.id.in_(ids)))).all()
    by_id = {d.id: (d, title, p) for d, title, p in found}
    if len(by_id) != len(ids):
        raise not_found("One of those decisions")
    out: list[DecisionOut] = []
    for decision_id in ids:
        d, title, person = by_id[decision_id]
        try:
            await resolving.answer(session, user, d, body.answer, {})
        except (ActionRefused, BadArgs, CardNotFound, DecisionRefused) as e:
            who = person.name if person else (title or "A suggestion")
            raise problem(409, "action_refused", f"{who}: {e} Nothing was changed.") from None
        await session.refresh(d)
        out.append(decision_out(d, title, person))
    return Resolved(resolved=len(out), decisions=out)
