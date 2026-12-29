from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app import db
from app.auth import mint_dev_token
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
async def unreachable_database(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Point the real engine at a closed port, then put the cached engine back afterwards.
    The cached engine is disposed before it's dropped, so its pooled connections are closed."""
    caches = (get_settings, db.get_engine, db.get_sessionmaker)
    await db.dispose_engine()
    for cache in caches:
        cache.cache_clear()
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://parley:parley@127.0.0.1:1/parley")
    yield
    await db.dispose_engine()
    for cache in caches:
        cache.cache_clear()


async def test_health_reports_503_through_the_real_session(unreachable_database: None) -> None:
    # No dependency override: this goes through get_session and the engine the app really uses,
    # so a session that raised on commit after a failed connect would show up here as a 500.
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "database": "unreachable"}


async def test_me_answers_503_not_500_when_the_database_is_unreachable(
    unreachable_database: None,
) -> None:
    # The web app reads a 5xx from /api/me as "the server is down" and a 401 as "signed out".
    # A database that's down used to surface as an unhandled 500 from provisioning.
    transport = ASGITransport(app=create_app(), raise_app_exceptions=False)
    token = mint_dev_token("avery@example.com", "Avery Chen")
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "database_unavailable"
    assert r.headers["retry-after"] == "30"
