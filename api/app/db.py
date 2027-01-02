"""Database engine, sessions and the declarative base.

The engine is created on first use rather than at import, so tests and scripts can point
`DATABASE_URL` somewhere else before anything connects.
"""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app import signals
from app.settings import engine_options, get_settings

# Stable constraint names, so Alembic autogenerate produces predictable migrations.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(**engine_options(get_settings().database_url), pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, committed on success, rolled back on error.

    It is declared with `scope="function"` (see `Session` below), so the commit runs as soon as
    the route returns and its response is serialised, before the first byte goes out. With the
    default request scope FastAPI runs the exit code only after the response has been sent: a
    client could act on a 200 before the write was visible, and a commit that failed would be
    reported as a success. A failed commit now surfaces as a 500 instead.
    """
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            signals.discard(session)
            raise
        await signals.deliver(session)


# Route parameter type: `session: Session` gets one session per request, shared by the route and
# its dependencies, committed before the response starts (see `get_session`).
Session = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def dispose_engine() -> None:
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
