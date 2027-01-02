"""The worker process: `python -m app.worker` (see `make worker`).

It hosts every workflow and activity on the Temporal task queue (`app.temporal.build_worker`):
the search, candidate, mailbox and day workflows decide what runs next, and their activities do
the database writes, Gmail, people providers and model calls (`.docs/agent-runtime.md`).

Before anything else it waits until the database is at the migrations' head (`wait_for_schema`):
on Render the API's pre-deploy step runs `alembic upgrade head`, and the worker, built from the
same image, can start first. After `SCHEMA_WAIT` it exits non-zero, and Render starts it again.
A database at a revision this code doesn't know (a rollback after a migration) is logged as an
error and the worker exits non-zero at once (`.docs/deploy.md`, Recovery).

Then it installs the Temporal client as the signal client, so what an activity changes reaches
the workflows waiting on it, and starts polling. Then, as it starts and hourly (sooner under
TIME_SCALE), it starts any workflow that should be running and isn't, wakes any a lost signal
left behind (`app.reconcile`), sets every recruiter's daily schedule and removes those of
deleted accounts (`app.temporal.sync_schedules`). With `RECONCILE_WORKFLOWS` off it only sets
the schedules, once.
"""

import asyncio
import contextlib
import logging
import signal
from datetime import timedelta
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import text

from app import reconcile, signals, temporal
from app.db import dispose_engine, get_sessionmaker
from app.observability import configure_errors, configure_logging
from app.settings import get_settings

log = logging.getLogger("parley.worker")

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
SCHEMA_WAIT = timedelta(minutes=10)
SCHEMA_POLL = timedelta(seconds=5)


async def database_revision() -> str | None:
    """The revision `alembic_version` records, or None before the first migration."""
    async with get_sessionmaker()() as session:
        if await session.scalar(text("select to_regclass('alembic_version')")) is None:
            return None
        found: str | None = await session.scalar(text("select version_num from alembic_version"))
        return found


async def wait_for_schema(
    stop: asyncio.Event, *, wait: timedelta = SCHEMA_WAIT, poll: timedelta = SCHEMA_POLL
) -> bool:
    """Wait until the database is at this code's head revision. False when `stop` is set first;
    `SystemExit` when `wait` runs out, or at once when the database is at a revision this code
    doesn't know: older code could write rows the newer schema's code misreads."""
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    head = script.get_current_head()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait.total_seconds()
    waiting = False
    while not stop.is_set():
        at = await database_revision()
        if at == head:
            if waiting:
                log.info("the database is at %s, starting", head)
            return True
        if at is not None:
            try:
                script.get_revision(at)
            except CommandError:
                log.error(
                    "the database is at %s, which this code doesn't know (its head is %s);"
                    " stopping. Deploy code at least as new as the database, or roll forward",
                    at,
                    head,
                )
                raise SystemExit(1) from None
        if loop.time() >= deadline:
            log.error(
                "the database is still at %s, not %s, after %.0f seconds; stopping."
                " Run `alembic upgrade head`",
                at,
                head,
                wait.total_seconds(),
            )
            raise SystemExit(1)
        if not waiting:
            log.info("waiting for the migrations: the database is at %s, this code at %s", at, head)
            waiting = True
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), poll.total_seconds())
    return False


async def run(stop: asyncio.Event) -> None:
    settings = get_settings()
    if not await wait_for_schema(stop):
        await dispose_engine()
        return
    client = await temporal.connect(settings)
    queue = settings.temporal_task_queue
    times = temporal.timing(settings)
    signals.use_client(temporal.TemporalClient(client, settings=settings, times=times))
    async with temporal.build_worker(client, queue):
        log.info("worker started on %s (%s)", queue, settings.temporal_address)

        async def sync() -> int:
            return await temporal.sync_schedules(client, queue, times)

        if settings.reconcile_workflows:
            await reconcile.keep_reconciling(stop, reconcile.every(times), sync=sync)
        else:
            log.info("%d daily schedules set", await sync())
            await stop.wait()
    await dispose_engine()
    log.info("worker stopped")


def main() -> None:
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
