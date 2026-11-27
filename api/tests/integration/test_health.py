from collections.abc import AsyncIterator

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session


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
