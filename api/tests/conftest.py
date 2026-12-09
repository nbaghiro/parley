"""Shared fixtures.

The suite runs against a real Postgres on the compose server (`TEST_DATABASE_URL`). Each run
gets a database of its own next to the one named there (`parley_run{pid}_test` for
`parley_test`), built from the migrations at the start and dropped at the end, so two runs at
once (parallel sessions, `make check` while another pytest runs) never share tables. Databases
left by runs that died are dropped by the next run. The app under test is pointed at it by
setting `DATABASE_URL` before anything imports the settings. Provider and LLM keys are blanked
so a developer's `.env` can never make a test call a live service, the LLM and providers are
switched to their fakes, and the development issuer is on, so tests sign in with locally minted
tokens and nothing calls Neon Auth. The sign-in routes run against the in-memory stand-in
(`app.identity.StandIn`) or a faked Neon server.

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
# Local testing settings in .env must not reach the suite.
os.environ["SEND_REDIRECT"] = ""
os.environ["INVITE_ONLY"] = "false"
# Uploaded files go to a throwaway folder, never the developer's api/.storage.
os.environ["STORAGE_URL"] = tempfile.mkdtemp(prefix="parley-test-storage-")
os.environ.update(
    dict.fromkeys(
        [
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "FINDYMAIL_API_KEY",
            "MILLIONVERIFIER_API_KEY",
            "PDL_API_KEY",
        ],
        "",
    )
)
# Nor reach the Neon branch's own tables, or inherit the origins and proxy header it trusts.
os.environ.update(
    dict.fromkeys(["NEON_AUTH_DATABASE_URL", "TRUSTED_ORIGINS", "CLIENT_IP_HEADER"], "")
)

from app.settings import Settings

BASE_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or Settings().test_database_url
RUN_PREFIX = "parley_run"


def run_database_url(base: str, pid: int) -> str:
    """This run's own database, on the same server as `base`."""
    from sqlalchemy import make_url

    url = make_url(base).set(database=f"{RUN_PREFIX}{pid}_test")
    return url.render_as_string(hide_password=False)


TEST_DATABASE_URL = run_database_url(BASE_TEST_DATABASE_URL, os.getpid())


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


check_test_database(
    BASE_TEST_DATABASE_URL, os.environ.get("DATABASE_URL") or Settings().database_url
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app import auth, identity, limits, signals  # noqa: E402
from app.agents.fake import FakeLLM  # noqa: E402
from app.agents.llm import get_llm  # noqa: E402
from app.db import Base, get_sessionmaker  # noqa: E402
from app.e2e import ensure_database, rebuild_schema  # noqa: E402
from app.main import create_app  # noqa: E402
from app.shapes import Rules, dump  # noqa: E402
from app.signals import RecordingClient  # noqa: E402
from app.tables import User  # noqa: E402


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
    from sqlalchemy import make_url
    from sqlalchemy.ext.asyncio import create_async_engine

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
    from app.db import dispose_engine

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
def fresh_mailboxes() -> Iterator[None]:
    """Every test starts with empty fake Gmail mailboxes (they live in the storage folder)."""
    import shutil

    from app.providers import storage

    shutil.rmtree(storage.local_root() / "fake-gmail", ignore_errors=True)
    yield


@pytest.fixture(autouse=True)
def sent() -> Iterator[RecordingClient]:
    """The signals to workflows each test sends, kept by a fresh recording client."""
    client = RecordingClient()
    signals.use_client(client)
    yield client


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
                rules=dump(Rules()),
            )
            s.add(user)
            await s.commit()
            await s.refresh(user)
            return user

    return make
