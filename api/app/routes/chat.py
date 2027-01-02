"""The conversation with Parley: `GET /api/turns` and `POST /api/chat`.

- `GET /api/turns?search={id}` is a search's thread, `?today=1` the Today conversation. Pages
  run newest to oldest by `before` (a turn id); each page lists its turns oldest first, and
  `before` in the answer is the cursor for the next older page, or null at the start. Summary
  turns, which fold old turns for the model, are never listed.
- `POST /api/chat {search_id?, body, files?}` saves the recruiter's turn and answers with a
  `text/event-stream` of Parley's turn (events in `app.agents.reply`). Without `search_id` the
  turn goes to the Today conversation. One thread runs one turn at a time: a second message
  waits for the turn before it to finish. A file sent in a search's thread moves into the
  search's folder first.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, RootModel
from sqlalchemy import select, tuple_
from starlette.concurrency import run_in_threadpool

from app import people, turns
from app.agents.llm import get_llm
from app.agents.reply import reply
from app.agents.runtime import AgentLLM
from app.auth import CurrentUser
from app.cards import file as file_card
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.providers import storage
from app.routes.searches import owned_search
from app.shapes import Attachment, By, CardRef
from app.tables import Turn

router = APIRouter(prefix="/api", tags=["chat"], responses=UNAUTHENTICATED)

PAGE = 50
MAX_FILES = 5


class TurnOut(BaseModel):
    id: str
    search_id: str | None
    speaker: By
    # 'update' is something Parley posted on its own, outside a reply to the recruiter.
    kind: Literal["message", "update"]
    body: str
    cards: list[CardRef]
    attachments: list[Attachment]
    created_at: datetime


class TurnPage(BaseModel):
    turns: list[TurnOut]
    # Pass as `before` for the next older page; null when this page reaches the start.
    before: str | None


class NewTurn(BaseModel):
    search_id: uuid.UUID | None = None
    body: str = Field("", max_length=100_000)
    # Keys from POST /api/files.
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)


class StreamMessageData(BaseModel):
    id: str
    speaker: By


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
    """One server-sent event of `POST /api/chat`: `event: <event>` and `data: <json>`."""


STREAM_SCHEMAS: list[type[BaseModel]] = [StreamEvent]


def turn_out(t: Turn) -> TurnOut:
    return TurnOut(
        id=str(t.id),
        search_id=str(t.search_id) if t.search_id else None,
        speaker=t.speaker,
        kind="update" if t.kind == "update" else "message",
        body=t.body,
        cards=t.cards,
        attachments=t.attachments,
        created_at=t.created_at,
    )


@router.get("/turns", response_model=TurnPage, responses=errors(404, 422))
async def list_turns(
    user: CurrentUser,
    session: Session,
    search: uuid.UUID | None = None,
    today: bool = False,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = PAGE,
) -> TurnPage:
    if (search is not None) == today:
        raise problem(422, "bad_query", "Ask for one thread: a search, or today.")
    if search is not None:
        await owned_search(session, user, search)
    query = select(Turn).where(*turns.in_thread(user.id, search), turns.visible())
    if before is not None:
        cursor = await session.scalar(
            select(Turn.created_at).where(Turn.id == before, Turn.user_id == user.id)
        )
        if cursor is None:
            raise problem(422, "bad_cursor", "That page of the thread couldn't be found.")
        query = query.where(tuple_(Turn.created_at, Turn.id) < tuple_(cursor, before))
    order = (Turn.created_at.desc(), Turn.id.desc())
    rows = list((await session.scalars(query.order_by(*order).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return TurnPage(
        turns=[turn_out(t) for t in rows], before=str(rows[0].id) if more and rows else None
    )


# Background replies, kept referenced until they finish (asyncio holds tasks weakly).
_running: set[asyncio.Task[None]] = set()


def _sse(event: str, data: Mapping[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post(
    "/chat",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Parley's turn as server-sent events (see StreamEvent)",
            "content": {
                "text/event-stream": {"schema": {"$ref": "#/components/schemas/StreamEvent"}}
            },
        },
        **errors(404, 422),
    },
)
async def chat(
    body: NewTurn,
    user: CurrentUser,
    session: Session,
    llm: Annotated[AgentLLM, Depends(get_llm)],
) -> StreamingResponse:
    search = await owned_search(session, user, body.search_id) if body.search_id else None
    keys = list(dict.fromkeys(body.files))
    attachments: list[Attachment] = []
    for i, key in enumerate(keys):
        stored = await run_in_threadpool(storage.get, user.id, key)
        if stored is None:
            raise not_found("That file")
        if search is not None and storage.in_today(user.id, key):
            # Uploaded to the Today folder: sent in a search's thread, it's the search's file
            # and follows the search's retention (`.docs/data-model.md` section 5).
            moved = await people.move_today_file(session, user.id, key, search.id)
            if moved is not None:
                keys[i] = moved
                stored = replace(stored, key=moved)
        attachments.append(
            Attachment(
                key=stored.key, name=stored.name, type=stored.content_type, pages=stored.pages
            )
        )
    words = body.body.strip()
    if not words and not keys:
        raise problem(422, "empty_message", "Write a message or attach a file.")
    turn = await turns.say(
        session,
        user_id=user.id,
        search_id=search.id if search else None,
        speaker="you",
        body=words,
        cards=[CardRef(type=file_card.TYPE, ref=file_card.ref_of(k)) for k in keys],
        attachments=attachments,
    )
    # The reply runs on its own session and must see the recruiter's turn, and it starts now
    # rather than when the client first reads, so a client gone before reading still gets one.
    await session.commit()

    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def emit(event: str, data: Mapping[str, object]) -> None:
        queue.put_nowait(_sse(event, data))

    async def run() -> None:
        try:
            await reply(
                user_id=user.id,
                search_id=search.id if search else None,
                turn_id=turn.id,
                llm=llm,
                emit=emit,
            )
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def stream() -> AsyncIterator[str]:
        while (chunk := await queue.get()) is not None:
            yield chunk

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
