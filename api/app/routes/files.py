"""Files: `POST /api/files` (multipart, one `file` field, optional `search_id`) and the local
backend's signed reads.

Reads text from a PDF or a text file (`app.extract`), stores the original and the text in file
storage (`app.providers.storage`) under the recruiter's prefix (the search's folder when
`search_id` is given, the Today folder otherwise), and returns `{key, name, pages, text}`. The
key goes in `POST /api/chat {files}`, and the turn shows it as a `file` card.

`GET /api/files/url?key=` answers a short-lived signed URL to read the original.
`GET /api/files/raw/{token}` serves a file for the local backend's signed URLs (R2 serves its
own); the token names the key and expires.
"""

import json
import uuid
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Form, Query, Response, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app import searches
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


class FileUrl(BaseModel):
    url: str


def _name(raw: str | None) -> str:
    name = PurePath((raw or "").replace("\\", "/")).name.strip()
    return name[:200] or "Untitled"


@router.post(
    "/files",
    status_code=201,
    response_model=FileOut,
    responses={**UNAUTHENTICATED, **errors(404, 422)},
)
async def upload_file(
    file: UploadFile,
    user: CurrentUser,
    session: Session,
    search_id: Annotated[uuid.UUID | None, Form()] = None,
) -> FileOut:
    if search_id is not None and await searches.owned(session, user, search_id) is None:
        raise not_found("That search")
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
            search_id=search_id,
        )
    )
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="file.uploaded",
        search_id=search_id,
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


@router.get("/files/url", response_model=FileUrl, responses={**UNAUTHENTICATED, **errors(404)})
async def file_url(user: CurrentUser, key: Annotated[str, Query(max_length=600)]) -> FileUrl:
    url = await run_in_threadpool(storage.signed_url, user.id, key)
    if url is None:
        raise not_found("That file")
    return FileUrl(url=url)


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
