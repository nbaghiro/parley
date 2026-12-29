"""Prepare the end-to-end database: `python -m app.e2e` (run by `make e2e`).

Creates `parley_e2e_test` if it doesn't exist, drops everything in it, runs the migrations and
seeds the demo accounts, so every Playwright run starts from the same rows. It reads
`DATABASE_URL` like the app does and refuses any database whose name doesn't end in `_e2e_test`,
because it drops the schema.

It also clears Temporal's `e2e` namespace: workflows still running from an earlier run, and the
daily schedules of recruiters that no longer exist, would otherwise wake against the new rows.

`ensure_database` and `rebuild_schema` are shared with the backend tests' fixtures.
"""

import asyncio
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from temporalio.service import RPCError

from app import demo, temporal
from app.db import dispose_engine
from app.settings import get_settings

API_DIR = Path(__file__).resolve().parents[1]
E2E_SUFFIX = "_e2e_test"


async def ensure_database(url: str) -> None:
    """Create the database named in `url` if it doesn't exist yet."""
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            exists = await conn.scalar(
                text("select 1 from pg_database where datname = :name"),
                {"name": target.database},
            )
            if not exists:
                await conn.execute(text(f'create database "{target.database}"'))
    finally:
        await admin.dispose()


async def rebuild_schema(url: str) -> None:
    """Drop everything and run the migrations, so each run starts from what production gets."""
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("drop schema public cascade"))
            await conn.execute(text("create schema public"))
    finally:
        await engine.dispose()
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    # env.py calls asyncio.run, so it has to run outside this event loop.
    await asyncio.to_thread(command.upgrade, config, "head")


async def prepare() -> list[demo.Account]:
    url = get_settings().database_url
    name = make_url(url).database or ""
    if not name.endswith(E2E_SUFFIX):
        raise SystemExit(f"DATABASE_URL must name a database ending in {E2E_SUFFIX}, not {name!r}.")
    await ensure_database(url)
    await rebuild_schema(url)
    try:
        return await demo.seed()
    finally:
        await dispose_engine()


E2E_NAMESPACE = "e2e"


async def reset_temporal() -> int:
    """Terminate every running workflow and delete every schedule in the e2e namespace."""
    settings = get_settings()
    if settings.temporal_namespace != E2E_NAMESPACE:
        raise SystemExit(f"TEMPORAL_NAMESPACE must be {E2E_NAMESPACE!r} to reset it.")
    client = await temporal.connect(settings)
    async for schedule in await client.list_schedules():
        await client.get_schedule_handle(schedule.id).delete()
    stopped = 0
    async for run in client.list_workflows('ExecutionStatus="Running"'):
        handle = client.get_workflow_handle(run.id, run_id=run.run_id)
        try:
            await handle.terminate(reason="a new e2e run")
            stopped += 1
        except RPCError:
            continue  # it finished between listing and terminating
    return stopped


def main() -> None:
    accounts = asyncio.run(prepare())
    stopped = asyncio.run(reset_temporal())
    if stopped:
        sys.stdout.write(f"stopped {stopped} workflows left from an earlier run\n")
    sys.stdout.write(f"e2e database ready with {len(accounts)} demo accounts\n")


if __name__ == "__main__":
    main()
