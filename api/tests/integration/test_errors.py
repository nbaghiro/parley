"""Which failures answer 503 "the database is down" and which are ordinary 500s, and that each
leaves a log line."""

import logging
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app import db
from app.auth import mint_dev_token
from app.main import create_app
from app.settings import get_settings


@pytest.fixture
async def database_at(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[pytest.MonkeyPatch]:
    """Lets a test point the real engine somewhere else; the cached engine is put back after."""
    caches = (get_settings, db.get_engine, db.get_sessionmaker)
    await db.dispose_engine()
    for cache in caches:
        cache.cache_clear()
    yield monkeypatch
    await db.dispose_engine()
    for cache in caches:
        cache.cache_clear()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://parley:parley@127.0.0.1:1/parley",
        "postgresql+asyncpg://parley:parley@db.parley.invalid:5432/parley",
    ],
    ids=["refused", "unresolvable"],
)
async def test_a_database_outage_answers_503_and_logs_a_warning(
    database_at: pytest.MonkeyPatch, url: str, caplog: pytest.LogCaptureFixture
) -> None:
    database_at.setenv("DATABASE_URL", url)
    transport = ASGITransport(app=create_app(), raise_app_exceptions=False)
    token = mint_dev_token("avery@example.com", "Avery Chen")
    with caplog.at_level(logging.WARNING, logger="parley.errors"):
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "database_unavailable"
    warnings = [x for x in caplog.records if x.name == "parley.errors"]
    assert [x.levelno for x in warnings] == [logging.WARNING]
    assert "unreachable on GET /api/me" in warnings[0].getMessage()


async def test_a_database_that_doesnt_answer_in_time_is_a_503(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A host that drops packets: asyncpg's connect gives up with a bare TimeoutError (or, on a
    # machine with no route, an OSError), which is a database outage like a refused port.
    app = create_app()
    silent = create_async_engine(
        "postgresql+asyncpg://parley:parley@10.255.255.1:5432/parley",
        connect_args={"timeout": 0.5},
    )

    @app.get("/api/slow")
    async def slow() -> None:
        async with silent.connect() as conn:
            await conn.execute(text("select 1"))

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.get("/api/slow")
    finally:
        await silent.dispose()
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "database_unavailable"
    assert [x.levelno for x in caplog.records if x.name == "parley.errors"] == [logging.WARNING]


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(13, "Permission denied", "/srv/storage/cv.pdf"),
        OSError(28, "No space left on device"),
        TimeoutError("the model took too long"),
    ],
    ids=["permission", "disk-full", "timeout"],
)
async def test_any_other_os_error_is_a_logged_500(
    error: OSError, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app()

    @app.get("/api/broken")
    async def broken() -> None:
        raise error

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/broken")
    assert r.status_code == 500
    assert r.json()["detail"]["code"] == "internal_error"
    logged = [x for x in caplog.records if x.name == "parley.errors"]
    assert [x.levelno for x in logged] == [logging.ERROR]
    assert logged[0].exc_info is not None
    assert logged[0].exc_info[1] is error
