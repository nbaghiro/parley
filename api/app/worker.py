"""The worker process: `python -m app.worker` (see `make worker`).

Every few seconds it runs each job in `JOBS`. A job names a query for its due rows and a handler
for one row. Each run claims up to `batch` due rows with `FOR UPDATE SKIP LOCKED` inside one
transaction, so two workers never take the same row, and handles each row in a savepoint, so one
failing row is rolled back and logged without losing the others.

The handler must move its row out of the due set (send it, reschedule it, mark it failed),
otherwise the next tick claims it again.

`JOBS` is empty in M1. The send, source, mail and brief jobs from plan section 8 join it in M3
to M6.
"""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import dispose_engine, get_sessionmaker

log = logging.getLogger("parley.worker")

TICK_SECONDS = 5.0


@dataclass(frozen=True)
class Job:
    name: str
    # The due rows at `now`, as a select of one mapped entity (no limit, no locking).
    due: Callable[[datetime], Select[Any]]
    handle: Callable[[AsyncSession, Any], Awaitable[None]]
    batch: int = 20


JOBS: tuple[Job, ...] = ()


async def claim(session: AsyncSession, query: Select[Any], limit: int) -> Sequence[Any]:
    """Lock up to `limit` rows of `query` that no other transaction holds, skipping the rest.
    The locks last until the caller's transaction ends."""
    result = await session.scalars(query.limit(limit).with_for_update(skip_locked=True))
    return result.all()


async def run_job(
    job: Job,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    now: datetime | None = None,
) -> int:
    """Claim and handle one batch. Returns how many rows were handled successfully."""
    maker = sessionmaker or get_sessionmaker()
    handled = 0
    async with maker() as session, session.begin():
        rows = await claim(session, job.due(now or datetime.now(UTC)), job.batch)
        for row in rows:
            try:
                async with session.begin_nested():
                    await job.handle(session, row)
            except Exception:
                log.exception("worker job %s failed on one row", job.name)
            else:
                handled += 1
    return handled


async def tick(jobs: Sequence[Job] = JOBS, **kwargs: Any) -> None:
    """Run every job once. One failing job is logged and doesn't stop the others."""
    for job in jobs:
        try:
            await run_job(job, **kwargs)
        except Exception:
            log.exception("worker job %s failed", job.name)


async def run(stop: asyncio.Event) -> None:
    log.info("worker started with %d jobs", len(JOBS))
    while not stop.is_set():
        await tick()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)
    await dispose_engine()
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run(stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
