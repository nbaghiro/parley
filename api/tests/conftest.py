"""Shared fixtures.

The suite runs against a real Postgres: the `parley_test` database on the compose server
(`TEST_DATABASE_URL`), which is created on first use. The app under test is pointed at it by
setting `DATABASE_URL` before anything imports the settings. Provider and LLM keys are blanked
so a developer's `.env` can never make a test call a live service.
"""

import os
from collections.abc import AsyncIterator

os.environ["ENVIRONMENT"] = "test"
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
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import make_url, text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.main import create_app  # noqa: E402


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


@pytest.fixture(scope="session")
async def database() -> str:
    await ensure_database(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
async def client(app: FastAPI, database: str) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
