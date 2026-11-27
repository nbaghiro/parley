"""The worker process: `python -m app.worker` (see `make worker`).

It ticks every few seconds and runs each job in `JOBS`. The list is empty until M1 adds the
claiming loop (`FOR UPDATE SKIP LOCKED`) and later milestones add the send, source, mail and
brief jobs from plan section 8.
"""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable

from app.db import dispose_engine

log = logging.getLogger("parley.worker")

TICK_SECONDS = 5.0

Job = Callable[[], Awaitable[None]]
JOBS: tuple[Job, ...] = ()


async def tick(jobs: tuple[Job, ...] = JOBS) -> None:
    """Run every job once. One failing job is logged and doesn't stop the others."""
    for job in jobs:
        try:
            await job()
        except Exception:
            log.exception("worker job %s failed", getattr(job, "__name__", job))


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
