"""File upload (plan section 6): `POST /api/files`, multipart with one `file` field.

Reads text from a PDF or a text file (`app.extract`), stores the original and the text under the
recruiter's folder (`app.providers.storage`), and returns `{key, name, pages, text}`. The key
goes in `POST /api/messages {files}`, and the message shows it as a `file` card.
"""

from pathlib import PurePath

from fastapi import APIRouter, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem
from app.extract import MAX_BYTES, Unreadable, extract
from app.log import write_log
from app.providers import storage

router = APIRouter(prefix="/api", tags=["files"], responses=UNAUTHENTICATED)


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


@router.post("/files", status_code=201, response_model=FileOut, responses=errors(422))
async def upload_file(file: UploadFile, user: CurrentUser, session: Session) -> FileOut:
    data = await file.read(MAX_BYTES + 1)
    name = _name(file.filename)
    try:
        # pypdf parses and extracts every page synchronously, which can take seconds; on the
        # event loop that would stall every other request and every streaming reply.
        found = await run_in_threadpool(extract, name, data)
    except Unreadable as e:
        raise problem(422, "unreadable_file", str(e)) from None
    stored = await run_in_threadpool(
        storage.put,
        user.id,
        name=name,
        content_type=found.content_type,
        data=data,
        pages=found.pages,
        text=found.text,
    )
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="file.uploaded",
        subject=f"file:{stored.key}",
        data={"name": name, "pages": found.pages, "size": len(data)},
    )
    return FileOut(
        key=stored.key,
        name=stored.name,
        content_type=stored.content_type,
        size=stored.size,
        pages=stored.pages,
        text=stored.text,
    )
