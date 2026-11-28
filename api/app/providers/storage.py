"""Uploaded files (plan section 9): a local folder in development, a bucket later.

Each file lives under its owner's folder, `<root>/<user id>/<key>/`, as the original bytes
(`original`) and a `meta.json` with its name, type, size, page count and extracted text. The key
is a random 32-character hex id. Looking a file up always goes through the owner's folder, so a
key from another recruiter finds nothing, and a key that isn't 32 hex characters is refused
before it touches the filesystem.

`STORAGE_URL` is a path (relative to `api/`, or absolute). An `s3://` bucket is planned for
production but not built yet (file storage is still an open decision, plan section 15).
"""

import json
import re
import secrets
import shutil
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.settings import get_settings

API_DIR = Path(__file__).resolve().parents[2]
KEY = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True)
class StoredFile:
    key: str
    name: str
    content_type: str
    size: int
    pages: int | None
    text: str
    created_at: str


class StorageNotConfigured(RuntimeError):
    pass


def root() -> Path:
    url = get_settings().storage_url
    if "://" in url:
        raise StorageNotConfigured(f"Storage at {url} isn't supported yet; use a local path.")
    path = Path(url)
    return path if path.is_absolute() else API_DIR / path


def valid_key(key: str) -> bool:
    return bool(KEY.match(key))


def _folder(user_id: uuid.UUID, key: str) -> Path:
    return root() / str(user_id) / key


def put(
    user_id: uuid.UUID,
    *,
    name: str,
    content_type: str,
    data: bytes,
    pages: int | None,
    text: str,
) -> StoredFile:
    key = secrets.token_hex(16)
    folder = _folder(user_id, key)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "original").write_bytes(data)
    stored = StoredFile(
        key=key,
        name=name,
        content_type=content_type,
        size=len(data),
        pages=pages,
        text=text,
        created_at=datetime.now(UTC).isoformat(),
    )
    (folder / "meta.json").write_text(json.dumps(asdict(stored)), encoding="utf-8")
    return stored


def get(user_id: uuid.UUID, key: str) -> StoredFile | None:
    if not valid_key(key):
        return None
    meta = _folder(user_id, key) / "meta.json"
    if not meta.is_file():
        return None
    return StoredFile(**json.loads(meta.read_text(encoding="utf-8")))


def delete_user(user_id: uuid.UUID) -> None:
    """Remove every file a recruiter uploaded (account deletion, plan section 10)."""
    shutil.rmtree(root() / str(user_id), ignore_errors=True)
