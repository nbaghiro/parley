"""Correspondence with a person: `GET /api/people/{person_id}/timeline` lists their email and
LinkedIn messages across every search, through their candidates."""

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found
from app.shapes import By, Channel, Intent
from app.tables import Candidate, Direction, Message, MessageStatus, Person, Search

router = APIRouter(prefix="/api", tags=["messages"], responses=UNAUTHENTICATED)


class MessageOut(BaseModel):
    id: str
    candidate_id: str
    search_id: str
    channel: Channel
    direction: Direction
    # `step:0` is the intro, `answer:{id}` an answer to a reply; null for a reply.
    key: str | None
    author: By | None
    status: MessageStatus
    intent: Intent | None
    subject: str | None
    body: str
    due_at: datetime | None
    sent_at: datetime | None
    created_at: datetime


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
