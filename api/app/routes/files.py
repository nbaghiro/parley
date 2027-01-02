"""Files: `POST /api/files` (multipart, one `file` field) and the local backend's signed reads.

Reads text from a PDF or a text file (`app.extract`), stores the original and the text in file
storage (`app.providers.storage`) in the recruiter's Today folder, and returns
`{key, name, pages, text}`. The key goes in `POST /api/chat {files}`, which moves a file sent in
a search's thread into that search's folder, and the turn shows it as a `file` card.

`GET /api/files/raw/{token}` serves a file for the local backend's signed URLs (R2 serves its
own); the token names the key and expires.
"""

import json
from pathlib import PurePath

from fastapi import APIRouter, Response, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.activity import record
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.extract import MAX_BYTES, Unreadable, extract
from app.providers import storage

router = APIRouter(prefix="/api", tags=["files"])


class FileOut(BaseModel):
    key: str
    name: str
    content_type: str
    size: int
    pages: int | None
    text: str


def _name(raw: str | None) -> str:
    name = PurePath((raw or "").replace("\\", "/")).name.strip()
    return name[:200] or "Untitled"


@router.post(
    "/files",
    status_code=201,
    response_model=FileOut,
    responses={**UNAUTHENTICATED, **errors(422)},
    # Refused from its Content-Length, or once that much has arrived, before it's spooled.
    # The margin is room for the multipart envelope; `extract` refuses a file over MAX_BYTES.
    max_body_size=MAX_BYTES + 64 * 1024,
)
async def upload_file(file: UploadFile, user: CurrentUser, session: Session) -> FileOut:
    data = await file.read(MAX_BYTES + 1)
    name = _name(file.filename)
    try:
        # pypdf parses every page synchronously, which can take seconds; on the event loop that
        # would stall every other request and every streaming reply.
        found = await run_in_threadpool(extract, name, data)
    except Unreadable as e:
        raise problem(422, "unreadable_file", str(e)) from None
    stored = await run_in_threadpool(
        lambda: storage.put(
            user.id,
            name=name,
            content_type=found.content_type,
            data=data,
            pages=found.pages,
            text=found.text,
        )
    )
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="file.uploaded",
        data={"name": name, "pages": found.pages, "size": len(data), "key": stored.key},
    )
    return FileOut(
        key=stored.key,
        name=stored.name,
        content_type=stored.content_type,
        size=stored.size,
        pages=stored.pages,
        text=stored.text,
    )


@router.get("/files/raw/{token}", response_class=Response, responses=errors(404))
async def raw_file(token: str) -> Response:
    key = storage.key_from_token(token)
    if key is None or not isinstance(storage.backend(), storage.LocalStorage):
        raise not_found("That file")
    data = await run_in_threadpool(storage.backend().get, key)
    raw_meta = await run_in_threadpool(storage.backend().get, f"{key}.json")
    if data is None or raw_meta is None:
        raise not_found("That file")
    meta = json.loads(raw_meta)
    return Response(
        data,
        media_type=str(meta.get("content_type") or "application/octet-stream"),
        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"},
    )
