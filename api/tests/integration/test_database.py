"""The schema in plan section 4.1 relies on Postgres 18 (`uuidv7()`) and `citext`."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

API_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
async def conn(database: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(database)
    async with engine.connect() as c:
        yield c
    await engine.dispose()


async def test_server_is_postgres_18_or_later(conn: AsyncConnection) -> None:
    version = await conn.scalar(text("show server_version_num"))
    assert int(str(version)) >= 180000


async def test_uuidv7_is_built_in(conn: AsyncConnection) -> None:
    value = await conn.scalar(text("select uuidv7()"))
    assert isinstance(value, uuid.UUID)
    assert value.version == 7


async def test_citext_is_available(conn: AsyncConnection) -> None:
    available = await conn.scalar(
        text("select 1 from pg_available_extensions where name = 'citext'")
    )
    assert available == 1


async def test_alembic_upgrades_to_head(database: str) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database)
    # env.py calls asyncio.run, so it has to run outside the test's event loop.
    await asyncio.to_thread(command.upgrade, config, "head")
