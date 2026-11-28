"""`python -m app.e2e` prepares the Playwright database, and refuses any other database."""

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, make_url, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app import demo, e2e
from app.settings import Settings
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
        settings = Settings(database_url=f"postgresql+asyncpg://p:p@localhost:8032/{name}")
        monkeypatch.setattr(e2e, "get_settings", lambda s=settings: s)
        with pytest.raises(SystemExit, match="_e2e_test"):
            await e2e.prepare()


async def test_creates_migrates_and_seeds(
    e2e_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(database_url=e2e_database)
    monkeypatch.setattr(e2e, "get_settings", lambda: settings)
    seeded: list[str] = []

    async def fake_seed() -> list[object]:
        # The real seed writes through the app's engine (the test database); here it's enough
        # to see that prepare got as far as seeding, after the schema was built.
        seeded.append("yes")
        return []

    monkeypatch.setattr(demo, "seed", fake_seed)
    await e2e.prepare()
    await e2e.prepare()  # a second run rebuilds rather than failing
    assert seeded == ["yes", "yes"]
    engine = create_async_engine(e2e_database)
    async with engine.connect() as c:
        assert await c.scalar(select(func.count()).select_from(User)) == 0
        version = await c.scalar(text("select version_num from alembic_version"))
    await engine.dispose()
    assert version == "0002"
