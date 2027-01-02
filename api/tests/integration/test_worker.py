"""The worker waits for the migrations before it polls (`app.worker.wait_for_schema`), against
this run's database, which the migrations built."""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.db import get_sessionmaker
from app.worker import ALEMBIC_INI, wait_for_schema

SCRIPT = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
HEAD = str(SCRIPT.get_current_head())
EARLIER = str(SCRIPT.get_revision(HEAD).down_revision)
SHORT = {"wait": timedelta(seconds=0.3), "poll": timedelta(seconds=0.05)}


async def record(revision: str) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(text("update alembic_version set version_num = :v"), {"v": revision})
        await session.commit()


@pytest.fixture
async def revision(database: str) -> AsyncIterator[None]:
    """Lets a test move `alembic_version`, and puts it back at head afterwards."""
    try:
        yield
    finally:
        await record(HEAD)


async def test_the_worker_starts_at_once_on_a_migrated_database(revision: None) -> None:
    assert await wait_for_schema(asyncio.Event(), **SHORT) is True


async def test_the_worker_waits_for_a_pending_migration(revision: None) -> None:
    await record(EARLIER)

    async def migrate_soon() -> None:
        await asyncio.sleep(0.2)
        await record(HEAD)

    migrating = asyncio.create_task(migrate_soon())
    patient = {"wait": timedelta(seconds=10), "poll": timedelta(seconds=0.05)}
    assert await wait_for_schema(asyncio.Event(), **patient) is True
    await migrating


async def test_the_worker_exits_when_the_migration_never_lands(
    revision: None, caplog: pytest.LogCaptureFixture
) -> None:
    await record(EARLIER)
    with pytest.raises(SystemExit) as exited:
        await wait_for_schema(asyncio.Event(), **SHORT)
    assert exited.value.code == 1
    assert any(
        r.levelno == logging.ERROR and f"still at {EARLIER}" in r.getMessage()
        for r in caplog.records
    )


async def test_a_database_ahead_of_the_code_stops_the_worker(
    revision: None, caplog: pytest.LogCaptureFixture
) -> None:
    await record("9999")
    with pytest.raises(SystemExit):
        await wait_for_schema(asyncio.Event(), **SHORT)
    assert any(
        r.levelno == logging.ERROR and "doesn't know" in r.getMessage() for r in caplog.records
    )


async def test_a_stop_while_waiting_ends_the_wait(revision: None) -> None:
    await record(EARLIER)
    stop = asyncio.Event()
    stop.set()
    assert await wait_for_schema(stop, **SHORT) is False
