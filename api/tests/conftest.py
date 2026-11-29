"""Shared fixtures.

The suite runs against a real Postgres: the `parley_test` database on the compose server
(`TEST_DATABASE_URL`), which is created on first use and rebuilt from the migrations at the start
of every run. The app under test is pointed at it by setting `DATABASE_URL` before anything
imports the settings. Provider and LLM keys are blanked so a developer's `.env` can never make a
test call a live service, the LLM and providers are switched to their fakes, and the development
issuer is on, so tests sign in with locally minted tokens and nothing calls Neon Auth.

Tests that touch the database use the `db` fixture (directly or through `client` or `session`),
which empties every table first.
"""

import os
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

os.environ["ENVIRONMENT"] = "test"
os.environ["AUTH_DEV_ISSUER"] = "true"
os.environ["LLM"] = "fake"
os.environ["FAKE_PROVIDERS"] = "true"
# Uploaded files go to a throwaway folder, never the developer's api/.storage.
os.environ["STORAGE_URL"] = tempfile.mkdtemp(prefix="parley-test-storage-")
os.environ.update(
    dict.fromkeys(
        [
            "ANTHROPIC_API_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "FINDYMAIL_API_KEY",
            "MILLIONVERIFIER_API_KEY",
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

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app import auth  # noqa: E402
from app.agents.fake import FakeLLM  # noqa: E402
from app.agents.llm import get_llm  # noqa: E402
from app.db import Base, get_sessionmaker  # noqa: E402
from app.e2e import ensure_database, rebuild_schema  # noqa: E402
from app.main import create_app  # noqa: E402
from app.shapes import Rules, dump  # noqa: E402
from app.tables import User  # noqa: E402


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
def fresh_mailboxes() -> Iterator[None]:
    """Every test starts with empty fake Gmail mailboxes (they live in the storage folder)."""
    import shutil

    from app.providers import storage

    shutil.rmtree(storage.root() / "fake-gmail", ignore_errors=True)
    yield


@pytest.fixture(autouse=True)
def fresh_jwks() -> Iterator[None]:
    """No test sees a Neon key set another test cached."""
    auth.reset_jwks()
    yield
    auth.reset_jwks()


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def llm(app: FastAPI) -> FakeLLM:
    """The FakeLLM every request of this test talks to (the scripted Planner unless a test
    swaps in a script with `use_llm`)."""
    fake = FakeLLM()
    app.dependency_overrides[get_llm] = lambda: fake
    return fake


UseLLM = Callable[[FakeLLM], FakeLLM]


@pytest.fixture
def use_llm(app: FastAPI) -> UseLLM:
    def use(fake: FakeLLM) -> FakeLLM:
        app.dependency_overrides[get_llm] = lambda: fake
        return fake

    return use


@pytest.fixture
async def client(app: FastAPI, db: str) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db: str) -> MakeUser:
    """Create a recruiter directly in the database, linked to the development issuer's `sub`
    for their address (sign in as them with `tests.helpers.sign_in`)."""

    async def make(email: str = "avery@example.com", name: str = "Avery Chen") -> User:
        async with get_sessionmaker()() as s:
            user = User(
                auth_id=auth.dev_sub(email),
                email=email,
                name=name,
                rules=dump(Rules()),
            )
            s.add(user)
            await s.commit()
            await s.refresh(user)
            return user

    return make
