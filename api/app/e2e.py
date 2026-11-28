"""Prepare the end-to-end database: `python -m app.e2e` (run by `make e2e`).

Creates `parley_e2e_test` if it doesn't exist, drops everything in it, runs the migrations and
seeds the demo accounts, so every Playwright run starts from the same rows. It reads
`DATABASE_URL` like the app does and refuses any database whose name doesn't end in `_e2e_test`,
because it drops the schema.

`ensure_database` and `rebuild_schema` are shared with the backend tests' fixtures.
"""

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from app import demo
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


def main() -> None:
    accounts = asyncio.run(prepare())
    print(f"e2e database ready with {len(accounts)} demo accounts")


if __name__ == "__main__":
    main()
