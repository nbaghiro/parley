"""Alembic environment. Migrations run over the async engine built from `DATABASE_URL`."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.settings import asyncpg_url, engine_options, get_settings
from app.tables import User

config = context.config
if config.config_file_name is not None:
    # Keep the app's loggers working when migrations run inside another process (the tests).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Every model in `app.tables` shares this metadata, so importing one registers them all.
target_metadata = User.metadata


def url() -> str:
    return asyncpg_url(config.get_main_option("sqlalchemy.url") or get_settings().database_url)


def run_offline() -> None:
    context.configure(url=url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(**engine_options(url()))
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
