"""File storage: keys that follow the owner, the local backend, and R2 through a stand-in S3
client."""

import uuid
from pathlib import Path
from typing import Any

import pytest

from app.providers import storage
from app.providers.storage import LocalStorage, R2Storage


class FakeS3:
    """The few S3 calls R2Storage makes, kept in a dict."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.presigned: list[dict[str, Any]] = []

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        self.objects[Key] = Body

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            error = Exception("missing")
            error.response = {"Error": {"Code": "NoSuchKey"}}  # type: ignore[attr-defined]
            raise error

        class Body:
            def __init__(self, data: bytes) -> None:
                self.data = data

            def read(self) -> bytes:
                return self.data

        return {"Body": Body(self.objects[Key])}

    def get_paginator(self, name: str) -> Any:
        objects = self.objects

        class Pages:
            def paginate(self, *, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
                return [{"Contents": [{"Key": k} for k in objects if k.startswith(Prefix)]}]

        return Pages()

    def delete_objects(self, *, Bucket: str, Delete: dict[str, Any]) -> None:
        for item in Delete["Objects"]:
            self.objects.pop(item["Key"], None)

    def generate_presigned_url(self, op: str, *, Params: dict[str, Any], ExpiresIn: int) -> str:
        self.presigned.append({"op": op, **Params, "expires": ExpiresIn})
        return f"https://r2.example/{Params['Key']}?sig=x"


@pytest.fixture
def r2() -> Any:
    fake = FakeS3()
    storage.use_backend(R2Storage("parley-files", client=fake))
    yield fake
    storage.use_backend(None)


def test_keys_follow_the_owner() -> None:
    user, search, person = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    k = storage.new_key(user, "Staff ML Engineer.pdf", search_id=search)
    assert k.startswith(f"u/{user}/s/{search}/") and k.endswith("-Staff-ML-Engineer.pdf")
    assert storage.new_key(user, "cv.pdf", person_id=person).startswith(f"u/{user}/p/{person}/")
    assert storage.new_key(user, "notes:1.txt").startswith(f"u/{user}/t/")
    assert storage.owns(user, k) and not storage.owns(uuid.uuid4(), k)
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
    assert found is not None and found.text == "Job" and found.name == "jd.pdf"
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
        from urllib.parse import unquote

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
