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


TABLES = {"user", "connection", "search", "candidate", "message", "log", "block"}


async def public_tables(url: str) -> set[str]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as c:
            rows = await c.scalars(
                text("select tablename from pg_tables where schemaname = 'public'")
            )
            return set(rows) - {"alembic_version"}
    finally:
        await engine.dispose()


@pytest.fixture
async def scratch_database(database: str) -> AsyncIterator[str]:
    """A fresh, empty database next to parley_test, dropped afterwards."""
    from sqlalchemy import make_url

    from app.e2e import ensure_database

    url = make_url(database).set(database=f"parley_migrations_{uuid.uuid4().hex[:8]}_test")
    rendered = url.render_as_string(hide_password=False)
    await ensure_database(rendered)
    yield rendered
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text(f'drop database if exists "{url.database}" with (force)'))
    await admin.dispose()


async def test_migrations_apply_to_an_empty_database_and_reverse(scratch_database: str) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", scratch_database)
    # env.py calls asyncio.run, so each step has to run outside the test's event loop.
    await asyncio.to_thread(command.upgrade, config, "head")
    assert await public_tables(scratch_database) == TABLES
    await asyncio.to_thread(command.downgrade, config, "base")
    assert await public_tables(scratch_database) == set()
    await asyncio.to_thread(command.upgrade, config, "head")
    assert await public_tables(scratch_database) == TABLES


async def test_the_neon_auth_migration_keeps_existing_users(scratch_database: str) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", scratch_database)
    await asyncio.to_thread(command.upgrade, config, "0001")
    engine = create_async_engine(scratch_database)
    async with engine.begin() as c:
        await c.execute(
            text(
                """insert into "user" (email, name, password_hash)
                   values ('avery@example.com', 'Avery', 'scrypt$00$00')"""
            )
        )
    await asyncio.to_thread(command.upgrade, config, "head")
    async with engine.connect() as c:
        row = (await c.execute(text('select id, auth_id from "user"'))).one()
        columns = set(
            await c.scalars(
                text("select column_name from information_schema.columns where table_name='user'")
            )
        )
    await engine.dispose()
    assert row.auth_id == f"legacy:{row.id}"
    assert {"password_hash", "verified_at", "session_epoch"}.isdisjoint(columns)
