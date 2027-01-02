"""Shared fixtures.

The environment, and this run's own database, are set up in `tests/__init__.py` before anything
imports the app. The database is built from the migrations at the start and dropped at the end,
so two pytest runs at once (two sessions, or `make test-workflows` beside `make test-api`)
never share tables. Databases left by runs that died are dropped by the next run. The sign-in
routes run against the in-memory stand-in (`app.identity.StandIn`) or a faked Neon server.

Tests that touch the database use the `db` fixture (directly or through `client` or `session`),
which empties every table first.
"""

import os
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app import auth, identity, limits, signals
from app.agents.fake import FakeLLM
from app.agents.llm import get_llm
from app.db import Base, dispose_engine, get_sessionmaker
from app.e2e import ensure_database, rebuild_schema
from app.main import create_app
from app.providers import fake_stripe, storage
from app.providers.fake_outreach import FakeGmail
from app.providers.gmail import GoogleGmail
from app.shapes import Rules
from app.signals import RecordingClient
from app.tables import User
from tests import RUN_PREFIX, TEST_DATABASE_URL


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def _drop_databases(url: str) -> None:
    """Drop this run's database at the end, and any left by runs whose process is gone."""
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            names = await conn.scalars(
                text("select datname from pg_database where datname like :p"),
                {"p": f"{RUN_PREFIX}%_test"},
            )
            for name in list(names):
                pid = name.removeprefix(RUN_PREFIX).removesuffix("_test")
                if name != target.database and (not pid.isdigit() or _alive(int(pid))):
                    continue
                await conn.execute(text(f'drop database if exists "{name}" with (force)'))
    finally:
        await admin.dispose()


@pytest.fixture(scope="session")
async def database() -> AsyncIterator[str]:
    await ensure_database(TEST_DATABASE_URL)
    await rebuild_schema(TEST_DATABASE_URL)
    yield TEST_DATABASE_URL
    await dispose_engine()
    await _drop_databases(TEST_DATABASE_URL)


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
def fresh_mailboxes() -> None:
    """Every test starts with empty fake Gmail mailboxes (they live in the storage folder), no
    record of what the fake sent or revoked, and no cached Google access token."""
    shutil.rmtree(storage.local_root() / "fake-gmail", ignore_errors=True)
    FakeGmail.forget()
    GoogleGmail.forget_tokens()


@pytest.fixture(autouse=True)
def fresh_stripe() -> None:
    """Every test starts with a fake Stripe that has no customers or subscriptions."""
    fake_stripe.reset()


@pytest.fixture(autouse=True)
def no_workflows() -> None:
    """Signals go nowhere unless a test asks for `sent` to read them, or for `flow`
    (`tests/workflows/conftest.py`) to run them on Temporal."""
    signals.use_client(RecordingClient())


@pytest.fixture
def sent() -> RecordingClient:
    """The signals the test sends, kept in order. For a test whose point is what was or wasn't
    signalled; a test of what a workflow then does uses `flow`."""
    client = RecordingClient()
    signals.use_client(client)
    return client


@pytest.fixture(autouse=True)
def fresh_jwks() -> Iterator[None]:
    """No test sees a Neon key set, a session, a stand-in account or a rate-limit count
    another test left behind."""

    def forget() -> None:
        auth.reset_jwks()
        auth.reset_sessions()
        identity.use_identity(None)
        limits.reset()

    forget()
    yield
    forget()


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
                rules=Rules(),
            )
            s.add(user)
            await s.commit()
            await s.refresh(user)
            return user

    return make
