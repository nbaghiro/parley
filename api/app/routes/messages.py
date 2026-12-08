"""Correspondence with a person: `GET /api/messages?candidate={id}` and
`GET /api/people/{person_id}/timeline`.

- `?candidate=` lists the email and LinkedIn messages with one candidate (one search), sent,
  received and waiting. Pages run newest to oldest by `before` (a message id); each page lists
  its messages oldest first, and `before` in the answer is the cursor for the next older page.
- The timeline is the person's messages across every search, through their candidates.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select, tuple_

from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.tables import Candidate, Message, Person, Search

router = APIRouter(prefix="/api", tags=["messages"], responses=UNAUTHENTICATED)

PAGE = 50

Channel = Literal["email", "linkedin"]
Direction = Literal["out", "in"]
MessageStatus = Literal["draft", "approved", "sending", "sent", "failed", "cancelled", "received"]
Intent = Literal["interested", "question", "not_now", "decline", "opt_out"]


class MessageOut(BaseModel):
    id: str
    candidate_id: str
    search_id: str
    channel: Channel
    direction: Direction
    # `step:0` is the intro, `answer:{id}` an answer to a reply; null for a reply.
    key: str | None
    author: Literal["you", "parley"] | None
    status: MessageStatus
    intent: Intent | None
    subject: str | None
    body: str
    due_at: datetime | None
    sent_at: datetime | None
    created_at: datetime


class MessagePage(BaseModel):
    messages: list[MessageOut]
    before: str | None


def message_out(m: Message, search_id: uuid.UUID) -> MessageOut:
    return MessageOut(
        id=str(m.id),
        candidate_id=str(m.candidate_id),
        search_id=str(search_id),
        channel=m.channel,
        direction=m.direction,
        key=m.key,
        author=m.author,
        status=m.status,
        intent=m.intent,
        subject=m.subject,
        body=m.body,
        due_at=m.due_at,
        sent_at=m.sent_at,
        created_at=m.created_at,
    )


@router.get("/messages", response_model=MessagePage, responses=errors(404, 422))
async def list_messages(
    user: CurrentUser,
    session: Session,
    candidate: uuid.UUID,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = PAGE,
) -> MessagePage:
    found = await session.scalar(
        select(Candidate).where(Candidate.id == candidate, Candidate.user_id == user.id)
    )
    if found is None:
        raise not_found("That candidate")
    query = select(Message).where(Message.user_id == user.id, Message.candidate_id == candidate)
    if before is not None:
        cursor = await session.scalar(
            select(Message.created_at).where(Message.id == before, Message.user_id == user.id)
        )
        if cursor is None:
            raise problem(422, "bad_cursor", "That page of the thread couldn't be found.")
        query = query.where(tuple_(Message.created_at, Message.id) < tuple_(cursor, before))
    order = (Message.created_at.desc(), Message.id.desc())
    rows = list((await session.scalars(query.order_by(*order).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return MessagePage(
        messages=[message_out(m, found.search_id) for m in rows],
        before=str(rows[0].id) if more and rows else None,
    )


class TimelineItem(BaseModel):
    search_title: str
    message: MessageOut


@router.get(
    "/people/{person_id}/timeline", response_model=list[TimelineItem], responses=errors(404)
)
async def person_timeline(
    person_id: uuid.UUID, user: CurrentUser, session: Session
) -> list[TimelineItem]:
    person = await session.scalar(
        select(Person).where(Person.id == person_id, Person.user_id == user.id)
    )
    if person is None:
        raise not_found("That person")
    rows = (
        await session.execute(
            select(Message, Candidate.search_id, Search.title)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.person_id == person.id, Message.user_id == user.id)
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    return [
        TimelineItem(search_title=title, message=message_out(m, search_id))
        for m, search_id, title in rows
    ]
