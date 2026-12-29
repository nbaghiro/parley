"""The request session commits before the response starts (`app.db.get_session`).

httpx's `ASGITransport` waits for the whole app to finish before it returns, so an ordinary
client test can't tell a commit that ran before the response from one that ran after it. These
tests wrap the app in a small ASGI layer that records each `send` event next to each commit, and
check the order directly.
"""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Message, Receive, Scope, Send

from app.auth import mint_dev_token
from app.tables import User
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every commit and every ASGI event the app sends, in order."""
    seen: list[str] = []
    commit = AsyncSession.commit

    async def recording_commit(self: AsyncSession) -> None:
        await commit(self)
        seen.append("commit")

    monkeypatch.setattr(AsyncSession, "commit", recording_commit)
    return seen


@pytest.fixture
async def watched(app: FastAPI, db: str, events: list[str]) -> AsyncIterator[AsyncClient]:
    async def recorder(scope: Scope, receive: Receive, send: Send) -> None:
        async def recording_send(message: Message) -> None:
            if scope["type"] == "http":
                events.append(message["type"])
            await send(message)

        await app(scope, receive, recording_send)

    transport = ASGITransport(app=recorder, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def commits_before_response(events: list[str]) -> bool:
    return "commit" in events and events.index("commit") < events.index("http.response.start")


async def test_settings_change_commits_before_the_response(
    watched: AsyncClient, make_user: MakeUser, events: list[str]
) -> None:
    sign_in(watched, await make_user())
    rules = (await watched.get("/api/settings")).json()
    events.clear()

    r = await watched.put("/api/settings", json={**rules, "daily_limit": 33})
    assert r.status_code == 200, r.text
    assert commits_before_response(events), events


async def test_first_sign_in_commits_the_new_user_before_the_response(
    watched: AsyncClient, events: list[str], session: AsyncSession
) -> None:
    watched.headers["Authorization"] = f"Bearer {mint_dev_token('new@example.com', 'New')}"
    r = await watched.get("/api/me")
    assert r.status_code == 200, r.text
    assert commits_before_response(events), events
    assert await session.scalar(select(User).where(User.email == "new@example.com"))


async def test_a_failed_commit_is_an_error_not_a_success(
    watched: AsyncClient,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    session: AsyncSession,
) -> None:
    user = await make_user()
    sign_in(watched, user)
    rules = (await watched.get("/api/settings")).json()

    async def failing_commit(self: AsyncSession) -> None:
        raise RuntimeError("connection lost")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    r = await watched.put("/api/settings", json={**rules, "daily_limit": 33})
    assert r.status_code == 500

    stored = await session.scalar(select(User.rules).where(User.id == user.id))
    assert stored is not None
    assert stored.daily_limit == rules["daily_limit"]
