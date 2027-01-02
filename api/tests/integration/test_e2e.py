"""`python -m app.e2e` prepares the Playwright database, and refuses any other database."""

import uuid
from collections.abc import AsyncIterator

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import make_url, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app import demo, e2e
from app.db import dispose_engine, get_engine, get_sessionmaker
from app.settings import get_settings
from app.tables import User


@pytest.fixture
async def e2e_database(database: str) -> AsyncIterator[str]:
    url = make_url(database).set(database=f"parley_{uuid.uuid4().hex[:8]}_e2e_test")
    yield url.render_as_string(hide_password=False)
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text(f'drop database if exists "{url.database}" with (force)'))
    await admin.dispose()


async def test_refuses_a_database_not_named_for_e2e(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("parley", "parley_test"):
        url = f"postgresql+asyncpg://p:p@localhost:8032/{name}"
        monkeypatch.setattr(get_settings(), "database_url", url)
        with pytest.raises(SystemExit, match="_e2e_test"):
            await e2e.prepare()


async def fresh_engine() -> None:
    """Drop the app's cached engine, so the next query connects to the `database_url` set now."""
    await dispose_engine()
    get_sessionmaker.cache_clear()
    get_engine.cache_clear()


async def test_creates_migrates_and_seeds(
    e2e_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "database_url", e2e_database)
    await fresh_engine()
    try:
        await e2e.prepare()
        await e2e.prepare()  # a second run rebuilds rather than failing
    finally:
        await fresh_engine()
    engine = create_async_engine(e2e_database)
    async with engine.connect() as c:
        emails = set(await c.scalars(select(User.email)))
        version = await c.scalar(text("select version_num from alembic_version"))
    await engine.dispose()
    assert {a.email for a in demo.ACCOUNTS} <= emails
    head = ScriptDirectory.from_config(Config(str(e2e.API_DIR / "alembic.ini"))).get_current_head()
    assert version == head
