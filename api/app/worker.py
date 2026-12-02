"""The worker process: `python -m app.worker` (see `make worker`).

It hosts every workflow and activity on the Temporal task queue (`app.temporal.build_worker`):
the search, candidate, mailbox and day workflows decide what runs next, and their activities do
the database writes, Gmail, people providers and model calls (`.docs/agent-runtime.md`).

As it starts it installs the Temporal client as the signal client, so what an activity changes
reaches the workflows waiting on it, and it sets every recruiter's daily schedule. Then, as it
starts and hourly, it starts any workflow that should be running and isn't (`app.reconcile`),
which recovers a start the API dropped while Temporal was unreachable.
"""

import asyncio
import logging
import signal

from app import reconcile, signals, temporal
from app.db import dispose_engine
from app.settings import get_settings

log = logging.getLogger("parley.worker")


async def run(stop: asyncio.Event) -> None:
    settings = get_settings()
    client = await temporal.connect(settings)
    queue = settings.temporal_task_queue
    times = temporal.timing(settings)
    signals.use_client(temporal.TemporalClient(client, settings=settings, times=times))
    scheduled = await temporal.sync_schedules(client, queue, times)
    log.info(
        "worker started on %s (%s), %d daily schedules set",
        queue,
        settings.temporal_address,
        scheduled,
    )
    async with temporal.build_worker(client, queue):
        if settings.reconcile_workflows:
            await reconcile.keep_reconciling(stop)
        else:
            await stop.wait()
    await dispose_engine()
    log.info("worker stopped")


def main() -> None:
    from app.observability import configure_errors, configure_logging

    settings = get_settings()
    configure_logging("worker", settings)
    # The worker is what sends, so it refuses the same unsafe settings the API does.
    settings.refuse_unsafe("worker")
    configure_errors("worker", settings)

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run(stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
