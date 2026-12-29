"""The migrations against the models and against real rows (`make test-migrations`, tier 4 of
`.docs/testing-plan.md`, section 3.5).

The rest of the suite only runs the migrations once, from an empty database to head, so three
things could break unnoticed:

- the models and the migrations could disagree (a column added to `app/tables.py` without a
  revision), which `alembic check` catches;
- a downgrade could be wrong or missing, which a round trip (head, base, head again, with the
  schema compared each time) catches;
- a migration could work on empty tables and fail on real ones (a NOT NULL column with no
  default, a check constraint some rows break, a delete that misses), which only running it
  over data catches.

For the last, each earlier revision gets a database of its own, migrated up to that revision,
then filled with the demo accounts (`app.demo`, every stage a recruiter passes through) copied
from a database seeded at head: each table takes the columns it had at that revision. Rows only
an older schema could hold, such as the People Data Labs connections revision 0002 removes, are
added by `AT_REVISION`. Then the database is upgraded to head, and the test checks the schema
matches the models, every row is still there (less what a migration meant to remove), and the
app's models can read all of it.

When a new migration needs rows the head schema can't express, or a column the copy can't fill,
add them to `AT_REVISION` under the revision before it.

These tests are marked `migrations` and left out of `make test-api` (`addopts` in
pyproject.toml), because each one builds and drops databases of its own.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData, func, inspect, make_url, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app import demo
from app.db import Base
from app.e2e import API_DIR, ensure_database
from tests import TEST_DATABASE_URL

pytestmark = pytest.mark.migrations

PREFIX = f"parley_migrations{os.getpid()}_"


def config(url: str) -> Config:
    found = Config(str(API_DIR / "alembic.ini"))
    found.set_main_option("sqlalchemy.url", url)
    return found


def revisions() -> list[str]:
    """Every revision, oldest first."""
    script = ScriptDirectory.from_config(config(TEST_DATABASE_URL))
    return [r.revision for r in reversed(list(script.walk_revisions()))]


HEAD = revisions()[-1]
EARLIER = revisions()[:-1]


async def alembic(url: str, action: str, *args: str) -> None:
    """Run an alembic command. env.py calls asyncio.run, so it runs outside this event loop."""
    await asyncio.to_thread(getattr(command, action), config(url), *args)


Fresh = Callable[[str], Awaitable[str]]


@pytest.fixture
async def fresh() -> AsyncIterator[Fresh]:
    """Make an empty database for this test (`parley_migrations{pid}_{label}_test`), dropped
    when the test ends."""
    made: list[str] = []

    async def make(label: str) -> str:
        url = make_url(TEST_DATABASE_URL).set(database=f"{PREFIX}{label}_test")
        rendered = url.render_as_string(hide_password=False)
        await drop(rendered)
        await ensure_database(rendered)
        made.append(rendered)
        return rendered

    yield make
    for url in made:
        await drop(url)


async def drop(url: str) -> None:
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'drop database if exists "{target.database}" with (force)'))
    finally:
        await admin.dispose()


def _describe(conn: Connection) -> dict[str, dict[str, object]]:
    found = inspect(conn)
    described: dict[str, dict[str, object]] = {}
    for table in sorted(found.get_table_names()):
        described[table] = {
            # By name: a downgrade that adds a column back can't put it where it was.
            "columns": sorted(
                (c["name"], str(c["type"]), c["nullable"], str(c.get("default")))
                for c in found.get_columns(table)
            ),
            "primary": found.get_pk_constraint(table)["constrained_columns"],
            "foreign": sorted(
                (str(f["name"]), tuple(f["constrained_columns"]), f["referred_table"])
                for f in found.get_foreign_keys(table)
            ),
            "unique": sorted(
                (str(u["name"]), tuple(u["column_names"]))
                for u in found.get_unique_constraints(table)
            ),
            "checks": sorted(
                (str(c["name"]), str(c["sqltext"])) for c in found.get_check_constraints(table)
            ),
            "indexes": sorted(
                (str(i["name"]), tuple(str(c) for c in i["column_names"]), bool(i["unique"]))
                for i in found.get_indexes(table)
            ),
        }
    return described


async def describe(url: str) -> dict[str, dict[str, object]]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(_describe)
    finally:
        await engine.dispose()


async def counts(url: str) -> dict[str, int]:
    """Rows in each of the models' tables that the database has."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            present = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
            return {
                t.name: int(await conn.scalar(select(func.count()).select_from(t)) or 0)
                for t in Base.metadata.sorted_tables
                if t.name in present
            }
    finally:
        await engine.dispose()


async def test_the_models_match_the_migrations(fresh: Fresh) -> None:
    url = await fresh("check")
    await alembic(url, "upgrade", "head")
    # Raises AutogenerateDiffsDetected, listing the differences, when they disagree.
    await alembic(url, "check")


async def test_every_migration_downgrades_and_upgrades_again(fresh: Fresh) -> None:
    url = await fresh("roundtrip")
    await alembic(url, "upgrade", "head")
    at_head = await describe(url)

    # One step at a time, so a downgrade that leaves something behind fails at its revision.
    for revision in reversed(revisions()):
        at_revision = await describe(url)
        await alembic(url, "downgrade", "-1")
        await alembic(url, "upgrade", "+1")
        assert await describe(url) == at_revision, f"{revision} doesn't round-trip"
        await alembic(url, "downgrade", "-1")

    left = set(await describe(url)) - {"alembic_version"}
    assert left == set(), f"the downgrade to base left {sorted(left)}"

    await alembic(url, "upgrade", "head")
    assert await describe(url) == at_head
    await alembic(url, "check")


async def _people_search_connections(conn: AsyncConnection) -> None:
    # Before 0002 recruiters connected People Data Labs and Apollo themselves; 0002 removes
    # those connections. Each demo recruiter with a Gmail connection gets both.
    users = (
        await conn.execute(text("select distinct user_id from connection where provider = 'gmail'"))
    ).scalars()
    for user_id in list(users):
        for provider in ("pdl", "apollo"):
            await conn.execute(
                text(
                    "insert into connection (user_id, provider, handle, secret) "
                    "values (:user_id, :provider, :handle, :secret)"
                ),
                {"user_id": user_id, "provider": provider, "handle": "key", "secret": b"sealed"},
            )


async def _count_people_search_connections(url: str) -> int:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            return int(
                await conn.scalar(
                    text("select count(*) from connection where provider in ('pdl', 'apollo')")
                )
                or 0
            )
    finally:
        await engine.dispose()


AT_REVISION: dict[str, Callable[[AsyncConnection], Awaitable[None]]] = {
    "0001": _people_search_connections,
}


async def _single_addresses(source_url: str, target_url: str) -> None:
    """Before 0006 a person held one address on the row itself (`person.email`, its status and
    checked time), which 0006 moves to `person_email`. Each person gets their address back from
    the seeded database. The demo seed gives nobody more than one."""
    source = create_async_engine(source_url)
    target = create_async_engine(target_url)
    try:
        async with source.connect() as src, target.begin() as dst:
            rows = (
                (
                    await src.execute(
                        text("select person_id, email, status, checked_at from person_email")
                    )
                )
                .mappings()
                .all()
            )
            assert len({r["person_id"] for r in rows}) == len(rows)
            for row in rows:
                await dst.execute(
                    text(
                        "update person set email = :email, email_status = :status, "
                        "email_checked_at = :checked_at where id = :person_id"
                    ),
                    dict(row),
                )
    finally:
        await source.dispose()
        await target.dispose()


async def copy_rows(source_url: str, target_url: str) -> None:
    """Copy every row from `source_url` (at head) into `target_url` (at an earlier revision),
    each table taking the columns both schemas have."""
    source = create_async_engine(source_url)
    target = create_async_engine(target_url)
    try:
        async with source.connect() as src, target.begin() as dst:
            theirs = MetaData()
            await dst.run_sync(theirs.reflect)
            for table in theirs.sorted_tables:
                if table.name == "alembic_version":
                    continue
                head_table = Base.metadata.tables.get(table.name)
                if head_table is None:
                    continue
                shared = [c.name for c in table.columns if c.name in head_table.columns]
                missing = [
                    c.name
                    for c in table.columns
                    if c.name not in head_table.columns
                    and not c.nullable
                    and c.server_default is None
                ]
                assert not missing, (
                    f"{table.name}.{', '.join(missing)} must be filled at this revision: add the "
                    "rows to AT_REVISION in tests/migrations/test_migrations.py"
                )
                # Read through the reflected columns, so `jsonb` comes back as plain JSON rather
                # than as the app's shapes, and goes into the older schema as it is.
                found = (await src.execute(select(*(table.c[name] for name in shared)))).mappings()
                batch = [dict(row) for row in found]
                if batch:
                    await dst.execute(table.insert(), batch)
    finally:
        await source.dispose()
        await target.dispose()


async def read_everything(url: str) -> None:
    """Load every row through the app's models, as the app would after the deploy."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            for mapper in Base.registry.mappers:
                await conn.execute(select(mapper.class_))
    finally:
        await engine.dispose()


@pytest.mark.parametrize("revision", EARLIER)
async def test_upgrading_a_database_with_data_from(revision: str, fresh: Fresh, db: str) -> None:
    # `db` is this run's database, at head and empty; the demo accounts go there first.
    await demo.seed()
    seeded = await counts(db)
    assert seeded["user"] == len(demo.ACCOUNTS)
    assert seeded["message"] > 0

    url = await fresh(f"from{revision}")
    await alembic(url, "upgrade", revision)
    await copy_rows(db, url)
    if revisions().index(revision) < revisions().index("0006"):
        await _single_addresses(db, url)
    extra = AT_REVISION.get(revision)
    added = 0
    if extra is not None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await extra(conn)
        finally:
            await engine.dispose()
        added = await _count_people_search_connections(url)
    before = await counts(url)
    assert before == {
        **{t: n for t, n in seeded.items() if t in before},
        "connection": seeded["connection"] + added,
    }

    await alembic(url, "upgrade", "head")
    await alembic(url, "check")
    assert await counts(url) == seeded
    # Each address came through with its kind and verification, and every email already sent
    # knows where it went.
    assert await _addresses(url) == await _addresses(db)
    await read_everything(url)


ADDRESSES = text(
    "select person_id, email, kind, status, checked_at from person_email order by person_id"
)
SENT_TO = text(
    "select id, address from message where channel = 'email' and direction = 'out' "
    "and status in ('sending', 'sent') order by id"
)


async def _addresses(url: str) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            held = [tuple(r) for r in (await conn.execute(ADDRESSES)).all()]
            sent = [tuple(r) for r in (await conn.execute(SENT_TO)).all()]
            assert all(address for _, address in sent)
            return held, sent
    finally:
        await engine.dispose()
