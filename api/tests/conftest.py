"""Shared fixtures.

The suite runs against a real Postgres: the `parley_test` database on the compose server
(`TEST_DATABASE_URL`), which is created on first use and rebuilt from the migrations at the start
of every run. The app under test is pointed at it by setting `DATABASE_URL` before anything
imports the settings. Provider and LLM keys are blanked so a developer's `.env` can never make a
test call a live service, and account mail goes to an in-memory mailer.

Tests that touch the database use the `db` fixture (directly or through `client` or `session`),
which empties every table first.
"""

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

os.environ["ENVIRONMENT"] = "test"
os.environ["AUTH_THROTTLES"] = "false"
os.environ.update(
    dict.fromkeys(
        [
            "ANTHROPIC_API_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "FINDYMAIL_API_KEY",
            "MILLIONVERIFIER_API_KEY",
            "RESEND_API_KEY",
        ],
        "",
    )
)

from app.settings import Settings

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or Settings().test_database_url


def check_test_database(url: str, app_url: str) -> None:
    """Refuse to run against anything but a throwaway database: the suite drops the schema."""
    from sqlalchemy import make_url

    test, app = make_url(url), make_url(app_url)
    if not (test.database or "").endswith("_test"):
        raise SystemExit(
            f"TEST_DATABASE_URL must name a database ending in _test, not {test.database!r}."
        )
    if test.set(password=None) == app.set(password=None):
        raise SystemExit("TEST_DATABASE_URL points at the same database as DATABASE_URL.")


check_test_database(TEST_DATABASE_URL, os.environ.get("DATABASE_URL") or Settings().database_url)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import asyncio  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import make_url, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app import crypto, mail, throttle  # noqa: E402
from app.db import Base, get_sessionmaker  # noqa: E402
from app.main import create_app  # noqa: E402
from app.shapes import Rules, dump  # noqa: E402
from app.tables import User  # noqa: E402
from tests.helpers import PASSWORD  # noqa: E402

API_DIR = Path(__file__).resolve().parents[1]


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


@pytest.fixture(scope="session")
async def database() -> str:
    await ensure_database(TEST_DATABASE_URL)
    await rebuild_schema(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture
async def db(database: str) -> str:
    """An empty database. Tables are truncated before the test rather than after, so a failing
    test leaves its rows behind to inspect."""
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with get_sessionmaker()() as s:
        await s.execute(text(f"truncate {tables} cascade"))
        await s.commit()
    return database


@pytest.fixture
async def session(db: str) -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as s:
        yield s


@pytest.fixture(autouse=True)
def outbox() -> Iterator[mail.MemoryMailer]:
    """Every account email the test sends, in order."""
    mailer = mail.MemoryMailer()
    mail.use_mailer(mailer)
    throttle.reset()
    yield mailer
    mail.use_mailer(None)


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
async def client(app: FastAPI, db: str) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db: str) -> MakeUser:
    """Create a recruiter directly in the database (verified unless told otherwise)."""

    async def make(
        email: str = "avery@example.com",
        name: str = "Avery Chen",
        password: str = PASSWORD,
        verified: bool = True,
    ) -> User:
        async with get_sessionmaker()() as s:
            user = User(
                email=email,
                name=name,
                password_hash=crypto.hash_password(password),
                verified_at=datetime.now(UTC) if verified else None,
                rules=dump(Rules()),
            )
            s.add(user)
            await s.commit()
            await s.refresh(user)
            return user

    return make
