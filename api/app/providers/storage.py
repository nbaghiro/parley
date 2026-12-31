"""Uploaded files (`.docs/data-model.md` section 5): Cloudflare R2 in production, a local folder
in development and tests, behind one small interface.

Keys follow the owner, so deleting an account is one prefix delete:

    u/{user_id}/s/{search_id}/{id}-{name}   job descriptions, exports and chat attachments
    u/{user_id}/p/{person_id}/{id}-{name}   a person's LinkedIn profile PDF
    u/{user_id}/t/{id}-{name}               attachments in the Today conversation

Rows hold the key and the original name (`search.brief.source.file`, `person.origin.file`,
`turn.attachments`); no table lists files. Each file has a sidecar object, `{key}.json`, with
its name, type, size, page count and extracted text, so a file can be read without parsing it
again. Files are private: reads go through short-lived signed URLs.

Today files are kept 30 days. One that becomes a search's job description is copied into the
search's folder (`copy_to_search`) so it follows the search's retention instead.

`STORAGE_URL` picks the backend: a path (relative to `api/`, or absolute) for `LocalStorage`, or
`r2://{bucket}` (or `s3://`) for `R2Storage`, which needs `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` and
`R2_SECRET_ACCESS_KEY`.
"""

import json
import re
import secrets
import shutil
import time
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal, NotRequired, Protocol, TypedDict
from urllib.parse import quote

from botocore.exceptions import ClientError

from app import crypto
from app.settings import get_settings

API_DIR = Path(__file__).resolve().parents[2]
SIGNED_SECONDS = 300
_SLUG = re.compile(r"[^A-Za-z0-9._-]+")
# What a key may contain: the owner prefix, then a folder and a file id with a slugged name.
_KEY = re.compile(
    r"^u/[0-9a-f-]{36}/(?:(?:s|p)/[0-9a-f-]{36}/|t/)[0-9a-f]{32}-[A-Za-z0-9._-]{1,120}$"
)


@dataclass(frozen=True)
class Listed:
    """An object under a prefix and when it was last written."""

    key: str
    modified: datetime


class Storage(Protocol):
    """Where file bytes live. Keys are validated before they reach an implementation."""

    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes | None: ...

    def delete_prefix(self, prefix: str) -> None: ...

    def delete(self, keys: list[str]) -> None: ...

    def copy(self, source: str, target: str) -> None: ...

    def listing(self, prefix: str) -> list[Listed]: ...

    def signed_url(self, key: str, *, name: str, content_type: str, seconds: int) -> str: ...


def _gone_already(_: object, __: str, error: BaseException) -> None:
    """A file another deletion removed first is fine; one that can't be removed is an error,
    as it is in R2."""
    if not isinstance(error, FileNotFoundError):
        raise error


class LocalStorage:
    """A folder on disk. Signed URLs point at the API's `/api/files/raw/{token}` route."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / key

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def delete_prefix(self, prefix: str) -> None:
        target = self._path(prefix.rstrip("/"))
        if target.is_dir():
            shutil.rmtree(target, onexc=_gone_already)
        elif target.is_file():
            target.unlink(missing_ok=True)

    def delete(self, keys: list[str]) -> None:
        for key in keys:
            self._path(key).unlink(missing_ok=True)

    def copy(self, source: str, target: str) -> None:
        path = self._path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._path(source), path)

    def listing(self, prefix: str) -> list[Listed]:
        folder = self._path(prefix.rstrip("/"))
        if not folder.is_dir():
            return []
        return [
            Listed(
                key=path.relative_to(self.root).as_posix(),
                modified=datetime.fromtimestamp(path.stat().st_mtime, UTC),
            )
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        ]

    def signed_url(self, key: str, *, name: str, content_type: str, seconds: int) -> str:
        token = crypto.sign(json.dumps({"k": key, "e": int(time.time()) + seconds}))
        return f"{get_settings().api_url.rstrip('/')}/api/files/raw/{quote(token, safe='')}"


class StorageError(Exception):
    """The bucket refused to delete some of the files asked for."""


class ObjectKey(TypedDict):
    Key: str


class ListedObject(TypedDict):
    Key: str
    LastModified: datetime


class ListPage(TypedDict):
    Contents: NotRequired[list[ListedObject]]


class DeleteRequest(TypedDict):
    Objects: list[ObjectKey]


class DeleteError(TypedDict):
    Key: NotRequired[str]
    Code: NotRequired[str]
    Message: NotRequired[str]


class DeleteResult(TypedDict):
    Errors: NotRequired[list[DeleteError]]


class ClientErrorBody(TypedDict):
    Error: NotRequired[dict[str, str]]


class CopySource(TypedDict):
    Bucket: str
    Key: str


class Readable(Protocol):
    def read(self) -> bytes: ...


class GetResult(TypedDict):
    Body: Readable


class ListPaginator(Protocol):
    def paginate(self, *, Bucket: str, Prefix: str) -> Iterable[ListPage]: ...


class S3Client(Protocol):
    """The boto3 S3 calls R2Storage makes."""

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> object: ...

    def get_object(self, *, Bucket: str, Key: str) -> GetResult: ...

    def get_paginator(self, name: Literal["list_objects_v2"]) -> ListPaginator: ...

    def delete_objects(self, *, Bucket: str, Delete: DeleteRequest) -> DeleteResult: ...

    def copy_object(self, *, Bucket: str, Key: str, CopySource: CopySource) -> object: ...

    def generate_presigned_url(
        self, op: Literal["get_object"], *, Params: dict[str, str], ExpiresIn: int
    ) -> str: ...


class R2Storage:
    """Cloudflare R2 through its S3-compatible API (boto3)."""

    def __init__(self, bucket: str, *, client: S3Client | None = None) -> None:
        self.bucket = bucket
        if client is None:
            import boto3

            s = get_settings()
            client = boto3.client(
                "s3",
                endpoint_url=s.r2_endpoint,
                aws_access_key_id=s.r2_access_key_id,
                aws_secret_access_key=s.r2_secret_access_key,
                region_name="auto",
            )
        self.client: S3Client = client

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes | None:
        try:
            found = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as e:
            response: ClientErrorBody = e.response
            if response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                return None
            raise
        return found["Body"].read()

    def delete_prefix(self, prefix: str) -> None:
        """Delete every object under `prefix`. Raises `StorageError` once every page has been
        tried when the bucket kept any of them, so a retention sweep or an account deletion
        never leaves files behind without saying so."""
        kept: list[str] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys = [ObjectKey(Key=item["Key"]) for item in page.get("Contents", [])]
            if keys:
                done = self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
                kept += [e.get("Key", "?") for e in done.get("Errors", [])]
        if kept:
            raise StorageError(f"R2 kept {len(kept)} files under {prefix}: {', '.join(kept[:5])}")

    def delete(self, keys: list[str]) -> None:
        if not keys:
            return
        done = self.client.delete_objects(
            Bucket=self.bucket, Delete={"Objects": [ObjectKey(Key=k) for k in keys]}
        )
        kept = [e.get("Key", "?") for e in done.get("Errors", [])]
        if kept:
            raise StorageError(f"R2 kept {len(kept)} files: {', '.join(kept[:5])}")

    def copy(self, source: str, target: str) -> None:
        self.client.copy_object(
            Bucket=self.bucket, Key=target, CopySource={"Bucket": self.bucket, "Key": source}
        )

    def listing(self, prefix: str) -> list[Listed]:
        paginator = self.client.get_paginator("list_objects_v2")
        return [
            Listed(key=item["Key"], modified=item["LastModified"])
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix)
            for item in page.get("Contents", [])
        ]

    def signed_url(self, key: str, *, name: str, content_type: str, seconds: int) -> str:
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentType": content_type,
                "ResponseContentDisposition": f"inline; filename*=UTF-8''{quote(name)}",
            },
            ExpiresIn=seconds,
        )


def local_root() -> Path:
    """The local folder for development files (and the fake Gmail mailboxes), whichever
    backend holds uploads."""
    url = get_settings().storage_url
    if "://" in url:
        return API_DIR / ".storage"
    path = Path(url)
    return path if path.is_absolute() else API_DIR / path


@lru_cache
def _backend(url: str) -> Storage:
    if url.startswith(("r2://", "s3://")):
        return R2Storage(url.split("://", 1)[1].strip("/"))
    return LocalStorage(local_root())


_override: Storage | None = None


def backend() -> Storage:
    return _override or _backend(get_settings().storage_url)


def use_backend(storage: Storage | None) -> None:
    """Swap the backend (tests); None goes back to the configured one."""
    global _override
    _override = storage


def slug(name: str) -> str:
    cleaned = _SLUG.sub("-", name).strip("-.")[:120]
    return cleaned or "file"


def user_prefix(user_id: uuid.UUID) -> str:
    return f"u/{user_id}/"


def search_prefix(user_id: uuid.UUID, search_id: uuid.UUID) -> str:
    return f"u/{user_id}/s/{search_id}/"


def person_prefix(user_id: uuid.UUID, person_id: uuid.UUID) -> str:
    return f"u/{user_id}/p/{person_id}/"


def today_prefix(user_id: uuid.UUID) -> str:
    return f"u/{user_id}/t/"


def in_today(user_id: uuid.UUID, key: str) -> bool:
    return owns(user_id, key) and key.startswith(today_prefix(user_id))


def new_key(
    user_id: uuid.UUID,
    name: str,
    *,
    search_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
) -> str:
    if search_id is not None:
        folder = search_prefix(user_id, search_id)
    elif person_id is not None:
        folder = person_prefix(user_id, person_id)
    else:
        folder = today_prefix(user_id)
    return f"{folder}{secrets.token_hex(16)}-{slug(name)}"


def owns(user_id: uuid.UUID, key: str) -> bool:
    """The key is well formed and under this recruiter's prefix."""
    return bool(_KEY.match(key)) and key.startswith(user_prefix(user_id))


@dataclass(frozen=True)
class StoredFile:
    key: str
    name: str
    content_type: str
    size: int
    pages: int | None
    text: str
    created_at: str


def put(
    user_id: uuid.UUID,
    *,
    name: str,
    content_type: str,
    data: bytes,
    pages: int | None,
    text: str,
    search_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
) -> StoredFile:
    key = new_key(user_id, name, search_id=search_id, person_id=person_id)
    stored = StoredFile(
        key=key,
        name=name,
        content_type=content_type,
        size=len(data),
        pages=pages,
        text=text,
        created_at=datetime.now(UTC).isoformat(),
    )
    store = backend()
    store.put(key, data, content_type)
    store.put(f"{key}.json", json.dumps(asdict(stored)).encode(), "application/json")
    return stored


def get(user_id: uuid.UUID, key: str) -> StoredFile | None:
    """The file's details and text, when the key is this recruiter's; else None."""
    if not owns(user_id, key):
        return None
    raw = backend().get(f"{key}.json")
    if raw is None:
        return None
    return StoredFile(**json.loads(raw))


def read(user_id: uuid.UUID, key: str) -> bytes | None:
    if not owns(user_id, key):
        return None
    return backend().get(key)


def signed_url(user_id: uuid.UUID, key: str, *, seconds: int = SIGNED_SECONDS) -> str | None:
    """A short-lived URL to read the file, or None when it isn't this recruiter's."""
    found = get(user_id, key)
    if found is None:
        return None
    return backend().signed_url(
        key, name=found.name, content_type=found.content_type, seconds=seconds
    )


def key_from_token(token: str) -> str | None:
    """The key a local signed URL names, while it's still valid."""
    raw = crypto.verify(token)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        key, expires = str(data["k"]), int(data["e"])
    except (ValueError, KeyError, TypeError):
        return None
    if expires < time.time() or not _KEY.match(key):
        return None
    return key


def delete_user(user_id: uuid.UUID) -> None:
    """Remove every file a recruiter uploaded (account deletion)."""
    backend().delete_prefix(user_prefix(user_id))


def delete_person(user_id: uuid.UUID, person_id: uuid.UUID) -> None:
    backend().delete_prefix(person_prefix(user_id, person_id))


def delete_search(user_id: uuid.UUID, search_id: uuid.UUID) -> None:
    backend().delete_prefix(search_prefix(user_id, search_id))


def name_of(key: str) -> str:
    """The `{id}-{name}` part of a key, the same in whichever folder the file is."""
    return key.rsplit("/", 1)[1]


def moved_key(user_id: uuid.UUID, key: str, search_id: uuid.UUID) -> str:
    """Where a Today file goes when it becomes a search's file: the same name in the search's
    folder."""
    return search_prefix(user_id, search_id) + name_of(key)


def copy_to_search(user_id: uuid.UUID, key: str, search_id: uuid.UUID) -> str | None:
    """Copy a Today file and its details into the search's folder and return the new key, or
    None when the file isn't this recruiter's or is gone. The original stays until the
    retention sweep sees nothing points at it (`app.people.sweep_today_files`)."""
    found = get(user_id, key)
    if found is None or not in_today(user_id, key):
        return None
    target = moved_key(user_id, key, search_id)
    store = backend()
    store.copy(key, target)
    details = asdict(found) | {"key": target}
    store.put(f"{target}.json", json.dumps(details).encode(), "application/json")
    return target


def today_files(user_id: uuid.UUID) -> list[Listed]:
    """The Today conversation's files (without their details objects)."""
    return [f for f in backend().listing(today_prefix(user_id)) if not f.key.endswith(".json")]


def search_file_names(user_id: uuid.UUID) -> set[str]:
    """The `name_of` every file in the recruiter's search folders."""
    return {
        name_of(f.key)
        for f in backend().listing(f"{user_prefix(user_id)}s/")
        if not f.key.endswith(".json")
    }


def delete_files(user_id: uuid.UUID, keys: list[str]) -> None:
    """Delete these files of the recruiter's and their details."""
    mine = [k for k in keys if owns(user_id, k)]
    backend().delete([*mine, *(f"{k}.json" for k in mine)])
