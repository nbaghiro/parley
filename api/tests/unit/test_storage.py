"""File storage: keys that follow the owner, the local backend, and R2 through a stand-in S3
client."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

import pytest
from botocore.exceptions import ClientError

from app.providers import storage
from app.providers.storage import (
    CopySource,
    DeleteRequest,
    DeleteResult,
    GetResult,
    ListedObject,
    ListPage,
    LocalStorage,
    R2Storage,
)


class Body:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self) -> bytes:
        return self.data


class Pages:
    def __init__(self, objects: dict[str, bytes], modified: dict[str, datetime]) -> None:
        self.objects = objects
        self.modified = modified

    def paginate(self, *, Bucket: str, Prefix: str) -> list[ListPage]:
        return [
            {
                "Contents": [
                    ListedObject(Key=k, LastModified=self.modified[k])
                    for k in self.objects
                    if k.startswith(Prefix)
                ]
            }
        ]


class FakeS3:
    """The few S3 calls R2Storage makes, kept in a dict. Keys in `kept` are refused on delete
    the way S3 reports it: in `Errors`, while the call itself succeeds."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.presigned: list[dict[str, str | int]] = []
        self.kept: set[str] = set()
        self.modified: dict[str, datetime] = {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        self.objects[Key] = Body
        self.modified[Key] = datetime.now(UTC)

    def copy_object(self, *, Bucket: str, Key: str, CopySource: CopySource) -> None:
        self.put_object(
            Bucket=Bucket, Key=Key, Body=self.objects[CopySource["Key"]], ContentType=""
        )

    def get_object(self, *, Bucket: str, Key: str) -> GetResult:
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": Body(self.objects[Key])}

    def get_paginator(self, name: Literal["list_objects_v2"]) -> Pages:
        return Pages(self.objects, self.modified)

    def delete_objects(self, *, Bucket: str, Delete: DeleteRequest) -> DeleteResult:
        keys = [item["Key"] for item in Delete["Objects"]]
        for key in keys:
            if key not in self.kept:
                self.objects.pop(key, None)
        return {"Errors": [{"Key": k, "Code": "AccessDenied"} for k in keys if k in self.kept]}

    def generate_presigned_url(
        self, op: Literal["get_object"], *, Params: dict[str, str], ExpiresIn: int
    ) -> str:
        self.presigned.append({"op": op, **Params, "expires": ExpiresIn})
        return f"https://r2.example/{Params['Key']}?sig=x"


@pytest.fixture
def r2() -> Iterator[FakeS3]:
    fake = FakeS3()
    storage.use_backend(R2Storage("parley-files", client=fake))
    yield fake
    storage.use_backend(None)


def test_keys_follow_the_owner() -> None:
    user, search, person = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    k = storage.new_key(user, "Staff ML Engineer.pdf", search_id=search)
    assert k.startswith(f"u/{user}/s/{search}/")
    assert k.endswith("-Staff-ML-Engineer.pdf")
    assert storage.new_key(user, "cv.pdf", person_id=person).startswith(f"u/{user}/p/{person}/")
    assert storage.new_key(user, "notes:1.txt").startswith(f"u/{user}/t/")
    assert storage.owns(user, k)
    assert not storage.owns(uuid.uuid4(), k)
    assert not storage.owns(user, f"u/{user}/t/../../etc/passwd")
    assert ":" not in storage.new_key(user, "a:b:c.txt")


def test_files_on_r2(r2: FakeS3) -> None:
    user, search = uuid.uuid4(), uuid.uuid4()
    stored = storage.put(
        user,
        name="jd.pdf",
        content_type="application/pdf",
        data=b"%PDF",
        pages=1,
        text="Job",
        search_id=search,
    )
    assert set(r2.objects) == {stored.key, f"{stored.key}.json"}
    found = storage.get(user, stored.key)
    assert found is not None
    assert found.text == "Job"
    assert found.name == "jd.pdf"
    assert storage.read(user, stored.key) == b"%PDF"
    assert storage.get(uuid.uuid4(), stored.key) is None
    url = storage.signed_url(user, stored.key)
    assert url == f"https://r2.example/{stored.key}?sig=x"
    assert r2.presigned[0]["expires"] == storage.SIGNED_SECONDS
    assert r2.presigned[0]["ResponseContentType"] == "application/pdf"
    other = storage.put(
        user, name="t.txt", content_type="text/plain", data=b"x", pages=None, text="x"
    )
    storage.delete_search(user, search)
    assert set(r2.objects) == {other.key, f"{other.key}.json"}
    storage.delete_user(user)
    assert r2.objects == {}
    assert storage.get(user, other.key) is None


def test_a_file_r2_wouldnt_delete_raises_after_the_rest_are_gone(r2: FakeS3) -> None:
    user = uuid.uuid4()
    kept = storage.put(
        user, name="a.txt", content_type="text/plain", data=b"a", pages=None, text="a"
    )
    other = storage.put(
        user, name="b.txt", content_type="text/plain", data=b"b", pages=None, text="b"
    )
    r2.kept = {kept.key}
    with pytest.raises(storage.StorageError, match=kept.key):
        storage.delete_user(user)
    assert set(r2.objects) == {kept.key}
    assert storage.get(user, other.key) is None


def test_local_signed_urls_expire(tmp_path: Path) -> None:
    storage.use_backend(LocalStorage(tmp_path))
    try:
        user = uuid.uuid4()
        stored = storage.put(
            user, name="a.txt", content_type="text/plain", data=b"A", pages=None, text="A"
        )
        url = storage.signed_url(user, stored.key)
        assert url is not None
        token = url.rsplit("/", 1)[1]

        assert storage.key_from_token(unquote(token)) == stored.key
        expired = storage.backend().signed_url(
            stored.key, name="a.txt", content_type="text/plain", seconds=-1
        )
        assert storage.key_from_token(unquote(expired.rsplit("/", 1)[1])) is None
        assert storage.key_from_token("forged") is None
        storage.delete_person(user, uuid.uuid4())
        assert storage.get(user, stored.key) is not None
    finally:
        storage.use_backend(None)


def _moves_a_today_file_into_a_search() -> tuple[storage.StoredFile, str]:
    user, search = uuid.uuid4(), uuid.uuid4()
    jd = storage.put(
        user, name="jd.txt", content_type="text/plain", data=b"Role", pages=None, text="Role"
    )
    other = storage.put(
        user, name="b.txt", content_type="text/plain", data=b"b", pages=None, text="b"
    )
    assert storage.in_today(user, jd.key)
    moved = storage.copy_to_search(user, jd.key, search)
    assert moved == storage.moved_key(user, jd.key, search)
    assert moved.startswith(storage.search_prefix(user, search))
    found = storage.get(user, moved)
    assert found is not None
    assert (found.key, found.name, found.text) == (moved, "jd.txt", "Role")
    assert storage.read(user, moved) == b"Role"
    assert storage.copy_to_search(user, moved, search) is None
    assert storage.copy_to_search(uuid.uuid4(), jd.key, search) is None
    assert sorted(f.key for f in storage.today_files(user)) == sorted([jd.key, other.key])
    assert storage.search_file_names(user) == {storage.name_of(jd.key)}
    storage.delete_files(user, [jd.key])
    assert storage.get(user, jd.key) is None
    assert storage.read(user, jd.key) is None
    assert [f.key for f in storage.today_files(user)] == [other.key]
    return other, moved


def test_a_today_file_moves_into_a_search_on_r2(r2: FakeS3) -> None:
    other, moved = _moves_a_today_file_into_a_search()
    assert set(r2.objects) == {other.key, f"{other.key}.json", moved, f"{moved}.json"}


def test_a_today_file_moves_into_a_search_locally(tmp_path: Path) -> None:
    storage.use_backend(LocalStorage(tmp_path))
    try:
        other, moved = _moves_a_today_file_into_a_search()
        assert (tmp_path / moved).is_file()
        assert (tmp_path / other.key).is_file()
    finally:
        storage.use_backend(None)
