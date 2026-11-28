"""The `file` card (plan section 5): an uploaded file, with its name, pages and first lines.

Ref: `file:<key>`, where the key comes from `POST /api/files`. Action: `open`, which returns the
same card with the full extracted `text` filled in (it's left out otherwise, to keep threads
light).
"""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.cards.base import Args, CardData, CardNotFound, Ref, key_of
from app.log import write_log
from app.providers import storage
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


def ref_of(key: str) -> str:
    return f"file:{key}"


def _stored(user: User, ref: Ref) -> storage.StoredFile:
    if ref.kind != "file":
        raise CardNotFound
    found = storage.get(user.id, ref.id)
    if found is None:
        raise CardNotFound
    return found


def card(stored: storage.StoredFile, *, full: bool = False) -> FileCard:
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
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> FileCard:
    return card(_stored(user, ref))


async def open_file(session: AsyncSession, user: User, ref: Ref, args: Args) -> FileCard:
    stored = _stored(user, ref)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="file.opened",
        subject=ref_of(stored.key),
    )
    return card(stored, full=True)


ACTIONS = {"open": open_file}
