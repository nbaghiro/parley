"""The claiming loop: due rows are locked with SKIP LOCKED, so two workers never share one."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.db import get_sessionmaker
from app.tables import Search
from tests.conftest import MakeUser


def due_searches(now: datetime) -> Any:
    return (
        select(Search)
        .where(Search.status == "live", Search.next_source_at <= now)
        .order_by(Search.next_source_at)
    )


async def seed(session: AsyncSession, make_user: MakeUser, count: int) -> list[Search]:
    user = await make_user()
    past = datetime.now(UTC) - timedelta(minutes=5)
    rows = [
        Search(user_id=user.id, title=f"S{i}", status="live", next_source_at=past)
        for i in range(count)
    ]
    rows.append(
        Search(
            user_id=user.id, title="later", status="live", next_source_at=past + timedelta(days=1)
        )
    )
    rows.append(Search(user_id=user.id, title="draft", status="draft", next_source_at=past))
    session.add_all(rows)
    await session.commit()
    return rows


async def test_two_claimers_get_disjoint_rows(session: AsyncSession, make_user: MakeUser) -> None:
    await seed(session, make_user, 4)
    maker = get_sessionmaker()
    now = datetime.now(UTC)
    async with maker() as first, first.begin(), maker() as second, second.begin():
        a = await worker.claim(first, due_searches(now), 3)
        b = await worker.claim(second, due_searches(now), 3)
    assert len(a) == 3
    assert len(b) == 1
    assert not {r.id for r in a} & {r.id for r in b}
    assert {r.title for r in [*a, *b]} == {"S0", "S1", "S2", "S3"}


async def test_run_job_handles_each_row_and_isolates_failures(
    session: AsyncSession, make_user: MakeUser
) -> None:
    await seed(session, make_user, 3)

    async def handle(s: AsyncSession, row: Search) -> None:
        row.next_source_at = datetime.now(UTC) + timedelta(days=1)
        if row.title == "S1":
            raise RuntimeError("provider down")

    job = worker.Job(name="source", due=due_searches, handle=handle)
    assert await worker.run_job(job) == 2

    remaining = await worker.run_job(worker.Job(name="count", due=due_searches, handle=_noop))
    assert remaining == 1  # S1 was rolled back to its savepoint, so it's still due


async def _noop(s: AsyncSession, row: Any) -> None:
    pass


async def test_concurrent_runs_never_handle_a_row_twice(
    session: AsyncSession, make_user: MakeUser
) -> None:
    await seed(session, make_user, 10)
    seen: list[str] = []

    async def handle(s: AsyncSession, row: Search) -> None:
        seen.append(row.title)
        await asyncio.sleep(0.01)
        row.next_source_at = None

    job = worker.Job(name="source", due=due_searches, handle=handle, batch=4)
    await asyncio.gather(*(worker.run_job(job) for _ in range(4)))
    assert sorted(seen) == sorted(f"S{i}" for i in range(10))
