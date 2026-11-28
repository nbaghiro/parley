"""Messages (plan section 6): read a thread, and send the recruiter's message.

- `GET /api/messages?search={id}` is a search's conversation, `?today=1` the Today
  conversation (chat messages with no search), and `?candidate={id}` a candidate's email and
  LinkedIn history. Pages run newest to oldest by `before` (a message id); each page lists its
  messages oldest first (by `created_at`), and `before` in the answer is the cursor for the
  next older page, or null at the start of the thread.
- `POST /api/messages {search_id?, body, files?}` saves the recruiter's message and answers with
  a `text/event-stream` of Parley's reply (events in `app.agents.reply`). Without `search_id`
  the message goes to the Today conversation.
"""

import asyncio
import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, RootModel
from sqlalchemy import select, tuple_
from starlette.concurrency import run_in_threadpool

from app.agents.llm import get_llm
from app.agents.reply import reply
from app.agents.runtime import AgentLLM
from app.auth import CurrentUser
from app.cards import file as file_card
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.providers import storage
from app.routes.searches import owned_search
from app.shapes import CardRef
from app.tables import Candidate, Message, Search

router = APIRouter(prefix="/api", tags=["messages"], responses=UNAUTHENTICATED)

PAGE = 50
MAX_FILES = 5

Channel = Literal["chat", "email", "linkedin"]
Speaker = Literal["user", "planner", "sourcer", "writer", "candidate"]
MessageStatus = Literal["draft", "approved", "sent", "failed"]
Intent = Literal["interested", "question", "not_now", "decline", "opt_out"]


class MessageOut(BaseModel):
    id: str
    search_id: str | None
    candidate_id: str | None
    channel: Channel
    speaker: Speaker
    subject: str | None
    body: str
    cards: list[CardRef]
    status: MessageStatus | None
    intent: Intent | None
    due_at: datetime | None
    sent_at: datetime | None
    created_at: datetime


class MessagePage(BaseModel):
    messages: list[MessageOut]
    # Pass as `before` for the next older page; null when this page reaches the start.
    before: str | None


class NewMessage(BaseModel):
    search_id: uuid.UUID | None = None
    body: str = Field("", max_length=100_000)
    # Keys from POST /api/files.
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)


# --- stream events, documented for the web app's generated types ---------------------------


class StreamMessageData(BaseModel):
    id: str
    speaker: Speaker


class StreamMessage(BaseModel):
    event: Literal["message"]
    data: StreamMessageData


class StreamTextData(BaseModel):
    delta: str


class StreamText(BaseModel):
    event: Literal["text"]
    data: StreamTextData


class StreamStatusData(BaseModel):
    text: str


class StreamStatus(BaseModel):
    event: Literal["status"]
    data: StreamStatusData


class StreamCardData(BaseModel):
    type: str
    ref: str
    # `type:ref`, for GET /api/cards and POST /api/act.
    key: str


class StreamCard(BaseModel):
    event: Literal["card"]
    data: StreamCardData


class StreamErrorData(BaseModel):
    text: str
    # The notice card's key when the failure was recorded as one.
    notice: str | None


class StreamError(BaseModel):
    event: Literal["error"]
    data: StreamErrorData


class StreamDoneData(BaseModel):
    id: str | None


class StreamDone(BaseModel):
    event: Literal["done"]
    data: StreamDoneData


class StreamEvent(
    RootModel[
        Annotated[
            StreamMessage | StreamText | StreamStatus | StreamCard | StreamError | StreamDone,
            Field(discriminator="event"),
        ]
    ]
):
    """One server-sent event of `POST /api/messages`: `event: <event>` and `data: <json>`."""


STREAM_SCHEMAS: list[type[BaseModel]] = [StreamEvent]


def message_out(m: Message) -> MessageOut:
    return MessageOut(
        id=str(m.id),
        search_id=str(m.search_id) if m.search_id else None,
        candidate_id=str(m.candidate_id) if m.candidate_id else None,
        channel=m.channel,
        speaker=m.speaker,
        subject=m.subject,
        body=m.body,
        cards=[CardRef.model_validate(c) for c in m.cards],
        status=m.status,
        intent=m.intent,
        due_at=m.due_at,
        sent_at=m.sent_at,
        created_at=m.created_at,
    )


@router.get("/messages", response_model=MessagePage, responses=errors(404, 422))
async def list_messages(
    user: CurrentUser,
    session: Session,
    search: uuid.UUID | None = None,
    today: bool = False,
    candidate: uuid.UUID | None = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = PAGE,
) -> MessagePage:
    chosen = sum([search is not None, today, candidate is not None])
    if chosen != 1:
        raise problem(422, "bad_query", "Ask for one thread: a search, today, or a candidate.")
    query = select(Message).where(Message.user_id == user.id)
    if search is not None:
        await owned_search(session, user, search)
        query = query.where(Message.search_id == search, Message.channel == "chat")
    elif today:
        query = query.where(Message.search_id.is_(None), Message.channel == "chat")
    else:
        found = await session.scalar(
            select(Candidate.id)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.id == candidate, Search.user_id == user.id)
        )
        if found is None:
            raise not_found("That candidate")
        query = query.where(
            Message.candidate_id == candidate, Message.channel.in_(("email", "linkedin"))
        )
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
        messages=[message_out(m) for m in rows],
        before=str(rows[0].id) if more and rows else None,
    )


# Background replies, kept referenced until they finish (asyncio holds tasks weakly).
_running: set[asyncio.Task[Any]] = set()


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post(
    "/messages",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Parley's reply as server-sent events (see StreamEvent)",
            "content": {
                "text/event-stream": {"schema": {"$ref": "#/components/schemas/StreamEvent"}}
            },
        },
        **errors(404, 422),
    },
)
async def send_message(
    body: NewMessage,
    user: CurrentUser,
    session: Session,
    llm: Annotated[AgentLLM, Depends(get_llm)],
) -> StreamingResponse:
    search = await owned_search(session, user, body.search_id) if body.search_id else None
    keys = list(dict.fromkeys(body.files))
    for key in keys:
        if await run_in_threadpool(storage.get, user.id, key) is None:
            raise not_found("That file")
    text = body.body.strip()
    if not text and not keys:
        raise problem(422, "empty_message", "Write a message or attach a file.")

    message = Message(
        user_id=user.id,
        search_id=search.id if search else None,
        channel="chat",
        speaker="user",
        body=text,
        cards=[{"type": file_card.TYPE, "ref": file_card.ref_of(k)} for k in keys],
    )
    session.add(message)
    await session.flush()
    # The session commits when this function returns, before the stream starts, so the
    # reply's task (on its own session) sees the recruiter's message.

    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def emit(event: str, data: dict[str, Any]) -> None:
        queue.put_nowait(_sse(event, data))

    async def run() -> None:
        try:
            await reply(
                user_id=user.id,
                search_id=search.id if search else None,
                message_id=message.id,
                llm=llm,
                emit=emit,
            )
        finally:
            queue.put_nowait(None)

    async def stream() -> Any:
        task = asyncio.create_task(run())
        _running.add(task)
        task.add_done_callback(_running.discard)
        while (chunk := await queue.get()) is not None:
            yield chunk

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
