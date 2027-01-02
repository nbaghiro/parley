"""`POST /api/files` and the `file` card."""

import asyncio
import threading
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.extract import MAX_BYTES, Extracted, extract
from app.providers import storage
from app.tables import Activity
from tests.conftest import MakeUser
from tests.helpers import pdf_bytes, sign_in

FIXTURES = Path(__file__).parents[1] / "fixtures"


async def upload(
    client: AsyncClient, name: str, data: bytes, kind: str = "application/pdf"
) -> Response:
    return await client.post("/api/files", files={"file": (name, data, kind)})


async def test_a_pdf_is_read_and_stored(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    data = pdf_bytes([["Staff Designer", "Toronto"], ["Second page"]])
    r = await upload(client, "C:\\Users\\me\\jd.pdf", data)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "jd.pdf"
    assert body["pages"] == 2
    assert body["content_type"] == "application/pdf"
    assert body["size"] == len(data)
    assert body["text"] == "Staff Designer\nToronto\n\nSecond page"
    assert body["key"].startswith(f"u/{user.id}/t/")
    assert body["key"].endswith("-jd.pdf")
    assert storage.owns(user.id, body["key"])
    stored = storage.get(user.id, body["key"])
    assert stored is not None
    assert stored.text == body["text"]
    logged = await session.scalar(select(Activity).where(Activity.verb == "file.uploaded"))
    assert logged is not None
    assert logged.data["key"] == body["key"]

    key = f"file:file:{body['key']}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["type"] == "file"
    assert card["name"] == "jd.pdf"
    assert card["lines"] == ["Staff Designer", "Toronto", "Second page"]
    assert card["text"] is None
    assert card["url"] is None
    r = await client.post("/api/act", json={"verb": "open", "ref": key})
    assert r.status_code == 200
    assert r.json()["text"] == body["text"]
    # The original is read through a short-lived signed link.
    url = r.json()["url"]
    assert url.startswith("http://localhost:8031/api/files/raw/")
    raw = await client.get(url.removeprefix("http://localhost:8031"))
    assert raw.status_code == 200
    assert raw.content == data
    assert raw.headers["content-type"] == "application/pdf"
    assert (await client.get("/api/files/raw/forged")).status_code == 404


async def test_text_files_and_the_fixture(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    r = await upload(client, "jd.md", "\ufeff# Role\r\n\r\n\r\nDetails\n".encode(), "text/markdown")
    assert r.status_code == 201
    assert r.json()["text"] == "# Role\n\nDetails"
    assert r.json()["content_type"] == "text/markdown"
    r = await upload(client, "job-description.pdf", (FIXTURES / "job-description.pdf").read_bytes())
    assert r.status_code == 201
    assert r.json()["text"].startswith("Senior Backend Engineer, Payments")


async def test_unreadable_files_say_why(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    cases = [
        ("empty.pdf", b""),
        ("scan.pdf", pdf_bytes([[]])),
        ("broken.pdf", b"%PDF-1.4 nonsense"),
        ("bomb.pdf", pdf_bytes([["x"]], inflate_to=200_000_000)),
        ("photo.png", b"\x89PNG\r\n\x1a\n...."),
        ("big.txt", b"a" * (MAX_BYTES + 1)),
        ("binary.txt", b"abc\x00def"),
    ]
    for name, data in cases:
        r = await upload(client, name, data)
        assert r.status_code == 422, name
        assert r.json()["detail"]["code"] == "unreadable_file"
        assert r.json()["detail"]["message"].endswith("."), name


async def test_files_are_private(client: AsyncClient, make_user: MakeUser) -> None:
    a = await make_user(email="a@example.com")
    sign_in(client, a)
    key = (await upload(client, "a.txt", b"A's job description", "text/plain")).json()["key"]
    sign_in(client, await make_user(email="b@example.com"))
    [card] = (await client.get("/api/cards", params={"ref": f"file:file:{key}"})).json()
    assert card["type"] == "unavailable"
    r = await client.post("/api/act", json={"verb": "open", "ref": f"file:file:{key}"})
    assert r.status_code == 404
    r = await client.post("/api/chat", json={"body": "hi", "files": [key]})
    assert r.status_code == 404


async def test_extraction_runs_off_the_event_loop(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slow extraction (a long PDF) runs in a worker thread, so other requests on the same
    process keep being answered while it works."""
    sign_in(client, await make_user())
    started, answered = threading.Event(), threading.Event()

    def slow(name: str, data: bytes) -> Extracted:
        # On the event loop this would hold every other request back, so the wait would run
        # out before the other request is answered and the order below would flip.
        started.set()
        answered.wait(5)
        return extract(name, data)

    monkeypatch.setattr("app.routes.files.extract", slow)
    finished: list[str] = []

    async def upload_slowly() -> None:
        r = await upload(client, "jd.pdf", pdf_bytes([["Staff Designer"]]))
        assert r.status_code == 201, r.text
        finished.append("upload")

    async def meanwhile() -> None:
        assert await asyncio.to_thread(started.wait, 5)
        r = await client.get("/api/searches")
        assert r.status_code == 200
        finished.append("searches")
        answered.set()

    await asyncio.gather(upload_slowly(), meanwhile())
    assert finished == ["searches", "upload"]


async def test_csv_exports_are_kept_whole(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    rows = "First Name,Last Name,Notes\n" + "".join(
        f'Person,{i},"line one\n\nline three"\n' for i in range(400)
    )
    r = await upload(client, "export.csv", ("﻿" + rows).encode(), "text/csv")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["content_type"] == "text/csv"
    assert body["pages"] is None
    # Not cleaned like prose: the blank line inside a quoted cell survives, and so does every row.
    assert body["text"].startswith("First Name,Last Name")
    assert "\n\nline three" in body["text"]
    assert body["text"].count("Person,") == 400


async def test_an_upload_over_the_limit_is_refused_before_it_is_read(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    chunk = b"a" * (1024 * 1024)
    sent: list[int] = []

    async def body() -> AsyncIterator[bytes]:
        yield (
            b'--edge\r\nContent-Disposition: form-data; name="file"; filename="big.txt"\r\n'
            b"Content-Type: text/plain\r\n\r\n"
        )
        for _ in range(30):
            sent.append(len(chunk))
            yield chunk

    multipart = {"content-type": "multipart/form-data; boundary=edge"}
    r = await client.post(
        "/api/files", content=body(), headers={**multipart, "content-length": str(30 * len(chunk))}
    )
    assert r.status_code == 413
    assert sent == []
    r = await client.post("/api/files", content=body(), headers=multipart)
    assert r.status_code == 413
    assert sum(sent) <= MAX_BYTES + 2 * len(chunk)
    assert await session.scalar(select(Activity).where(Activity.verb == "file.uploaded")) is None
