from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app import db
from app.db import get_session
from app.main import create_app
from app.settings import get_settings


async def test_health_reports_ok_with_the_database_up(client: AsyncClient) -> None:
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


async def test_health_reports_503_when_the_database_is_unreachable(
    app: FastAPI, client: AsyncClient
) -> None:
    dead = create_async_engine(
        "postgresql+asyncpg://parley:parley@127.0.0.1:1/parley",
        connect_args={"timeout": 2},
    )

    async def unreachable() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(dead) as session:
            yield session

    app.dependency_overrides[get_session] = unreachable
    try:
        r = await client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
        await dead.dispose()
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "database": "unreachable"}


@pytest.fixture
def unreachable_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the real engine at a closed port, then put the cached engine back afterwards."""
    caches = (get_settings, db.get_engine, db.get_sessionmaker)
    for cache in caches:
        cache.cache_clear()
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://parley:parley@127.0.0.1:1/parley")
    yield
    for cache in caches:
        cache.cache_clear()


async def test_health_reports_503_through_the_real_session(unreachable_database: None) -> None:
    # No dependency override: this goes through get_session and the engine the app really uses,
    # so a session that raised on commit after a failed connect would show up here as a 500.
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/health")
    await db.dispose_engine()
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "database": "unreachable"}
