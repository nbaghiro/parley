"""The `file` card: an uploaded file, with its name, pages and first lines.

Ref: `file:<key>`, where the key comes from `POST /api/files`. Action: `open`, which returns the
same card with the full extracted `text` and a short-lived signed `url` to read the original
(they're left out otherwise, to keep threads light).
"""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.cards.base import Args, CardData, Ref, key_of
from app.providers import storage
from app.refusals import CardNotFound
from app.tables import User

TYPE = "file"
PREVIEW_LINES = 4


class FileCard(CardData):
    type: Literal["file"] = "file"
    file_key: str
    name: str
    content_type: str
    size: int
    pages: int | None
    # The first few non-empty lines of the extracted text.
    lines: list[str]
    # The whole extracted text, only in the card `open` returns.
    text: str | None
    # A signed link to the original that works for a few minutes, only from `open`.
    url: str | None


def ref_of(key: str) -> str:
    return f"file:{key}"


async def _stored(user: User, ref: Ref) -> storage.StoredFile:
    if ref.kind != "file":
        raise CardNotFound
    found = await run_in_threadpool(storage.get, user.id, ref.id)
    if found is None:
        raise CardNotFound
    return found


def card(stored: storage.StoredFile, *, full: bool = False, url: str | None = None) -> FileCard:
    ref = ref_of(stored.key)
    lines = [line.strip() for line in stored.text.splitlines() if line.strip()]
    return FileCard(
        key=key_of(TYPE, ref),
        ref=ref,
        file_key=stored.key,
        name=stored.name,
        content_type=stored.content_type,
        size=stored.size,
        pages=stored.pages,
        lines=lines[:PREVIEW_LINES],
        text=stored.text if full else None,
        url=url,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> FileCard:
    return card(await _stored(user, ref))


async def open_file(session: AsyncSession, user: User, ref: Ref, args: Args) -> FileCard:
    stored = await _stored(user, ref)
    url = await run_in_threadpool(storage.signed_url, user.id, stored.key)
    return card(stored, full=True, url=url)


ACTIONS = {"open": open_file}
