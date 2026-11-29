"""The worker process: `python -m app.worker` (see `make worker`).

Every few seconds it runs each job in `JOBS`. A job names a query for its due rows and a handler
for one row. Each run claims up to `batch` due rows with `FOR UPDATE SKIP LOCKED` inside one
transaction, so two workers never take the same row, and handles each row in a savepoint, so one
failing row is rolled back and logged without losing the others.

The handler must move its row out of the due set (send it, reschedule it, mark it failed),
otherwise the next tick claims it again. A handler can also return a *follow-up*: work that runs
after the claiming transaction commits, in its own session, so a long agent run never holds the
row lock. The source job uses it: it reschedules the search inside the claim, then runs the
Sourcer as the follow-up.

Jobs (plan section 8), in the order each tick runs them:

- `write` (M4): candidates whose next message needs drafting, the intro once they're approved
  and each follow-up once the step before it has gone. Records the request, then runs the
  Writer (`app.agents.write`).
- `send` (M4): approved emails whose `due_at` has passed. Runs the send checks inside the claim
  and marks the send as started, then hands the email to Gmail as the follow-up and commits
  each answer on its own (`app.sending`), so an email Gmail took is never rolled back to
  approved and sent again.
- `source` (M3): live searches whose `next_source_at` has passed. Moves `next_source_at` to
  the next morning, then runs the Sourcer (`app.agents.source`).
- `mail` (M5): Gmail connections not read for `MAIL_POLL_SECONDS` (two minutes). Reads the new
  mail as the follow-up (`app.mail.sync`): replies are recorded and stop the follow-ups,
  bounces and complaints block the address and decline the person.
- `reply` (M5): recorded replies, by email or LinkedIn, not read yet, in turns across
  recruiters. Records the request, then reads the reply and drafts the answer
  (`app.agents.answer`); a search out of today's allowance defers its replies to tomorrow.

- `brief` (M6): recruiters whose morning summary is due (`brief_at` has passed today in
  their time zone and none was written yet). Records the request, then the Planner writes the
  summary into the Today conversation (`app.morning`).
"""

import asyncio
import contextlib
import logging
import signal
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import dispose_engine, get_sessionmaker
from app.settings import get_settings
from app.shapes import Rules
from app.tables import Candidate, Connection, Message, Search, User

log = logging.getLogger("parley.worker")

FollowUp = Callable[[], Awaitable[Any]]


@dataclass(frozen=True)
class Job:
    name: str
    # The due rows at `now`, as a select of one mapped entity (no limit, no locking).
    due: Callable[[datetime], Select[Any]]
    # Handles one claimed row in the claim's transaction; may return a follow-up to run after
    # the transaction commits.
    handle: Callable[[AsyncSession, Any], Awaitable[FollowUp | None]]
    batch: int = 20
    # The entity whose rows are locked when `due` joins others (FOR UPDATE OF ...).
    lock_of: Any = None


# --- source ----------------------------------------------------------------------------------


def due_sources(now: datetime) -> Select[Any]:
    return (
        select(Search)
        .where(Search.status == "live", Search.next_source_at <= now)
        .order_by(Search.next_source_at)
    )


async def claim_source(session: AsyncSession, search: Search) -> FollowUp:
    from app.agents.source import next_morning, source

    user = await session.get(User, search.user_id)
    tz = Rules.model_validate(user.rules if user else {}).quiet_hours.tz
    search.next_source_at = next_morning(tz)
    search_id = search.id

    async def run() -> None:
        await source(search_id)

    return run


SOURCE = Job("source", due_sources, claim_source, batch=5)


# --- write -----------------------------------------------------------------------------------


def due_writes(now: datetime) -> Select[Any]:
    from app.agents.write import due_query

    return due_query()


async def claim_write(session: AsyncSession, candidate: Candidate) -> FollowUp | None:
    from app.agents.write import claim as claim_candidate
    from app.agents.write import write
    from app.outreach import sent_count

    step = await sent_count(session, candidate.id)
    if await claim_candidate(session, candidate) is None:
        return None
    candidate_id = candidate.id

    async def run() -> None:
        await write(candidate_id, step)

    return run


WRITE = Job("write", due_writes, claim_write, batch=5, lock_of=Candidate)


# --- send ------------------------------------------------------------------------------------


def due_sends(now: datetime) -> Select[Any]:
    return (
        select(Message)
        .where(Message.status == "approved", Message.channel == "email", Message.due_at <= now)
        .order_by(Message.due_at)
    )


async def claim_send(session: AsyncSession, message: Message) -> FollowUp | None:
    from app.sending import deliver, prepare

    attempt = await prepare(session, message)
    if attempt is None:
        return None
    message_id = message.id

    async def run() -> None:
        await deliver(message_id, attempt)

    return run


SEND = Job("send", due_sends, claim_send, batch=10)


# --- mail ------------------------------------------------------------------------------------


def due_mail(now: datetime) -> Select[Any]:
    from app.mail import due_query

    return due_query(now)


async def claim_mail(session: AsyncSession, connection: Connection) -> FollowUp:
    from app.mail import sync

    connection_id = connection.id

    async def run() -> None:
        await sync(connection_id)

    return run


MAIL = Job("mail", due_mail, claim_mail, batch=10)


# --- reply -----------------------------------------------------------------------------------


def due_replies(now: datetime) -> Select[Any]:
    from app.agents.answer import due_query

    return due_query(now)


async def claim_reply(session: AsyncSession, reply: Message) -> FollowUp | None:
    from app.agents.answer import answer
    from app.agents.answer import claim as claim_one

    if await claim_one(session, reply) is None:
        return None
    reply_id = reply.id

    async def run() -> None:
        await answer(reply_id)

    return run


REPLY = Job("reply", due_replies, claim_reply, batch=5, lock_of=Message)

# --- brief -----------------------------------------------------------------------------------


def due_briefs(now: datetime) -> Select[Any]:
    from app.morning import due_query

    return due_query(now)


async def claim_brief(session: AsyncSession, user: User) -> FollowUp:
    from app.morning import claim as claim_user
    from app.morning import write

    await claim_user(session, user)
    user_id = user.id

    async def run() -> None:
        await write(user_id)

    return run


BRIEF = Job("brief", due_briefs, claim_brief, batch=5)

# Mail before replies, so a reply recorded on this tick is read on it too. The brief comes
# last, so the morning's summary counts what the other jobs just did.
JOBS: tuple[Job, ...] = (MAIL, REPLY, WRITE, SEND, SOURCE, BRIEF)


async def claim(
    session: AsyncSession, query: Select[Any], limit: int, *, of: Any = None
) -> Sequence[Any]:
    """Lock up to `limit` rows of `query` that no other transaction holds, skipping the rest.
    The locks last until the caller's transaction ends."""
    result = await session.scalars(query.limit(limit).with_for_update(skip_locked=True, of=of))
    return result.all()


async def run_job(
    job: Job,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    now: datetime | None = None,
) -> int:
    """Claim and handle one batch, then run the follow-ups the handlers returned, one at a
    time. Returns how many rows were handled successfully."""
    maker = sessionmaker or get_sessionmaker()
    started = time.perf_counter()
    rows: Sequence[Any] = ()
    handled = 0
    follow_ups: list[FollowUp] = []
    async with maker() as session, session.begin():
        rows = await claim(session, job.due(now or datetime.now(UTC)), job.batch, of=job.lock_of)
        for row in rows:
            # Read before handling: a failed savepoint expires the row.
            row_id = str(row.id)
            try:
                async with session.begin_nested():
                    follow_up = await job.handle(session, row)
            except Exception:
                log.exception(
                    "worker job %s failed on one row",
                    job.name,
                    extra={"job": job.name, "row": row_id},
                )
            else:
                handled += 1
                if follow_up is not None:
                    follow_ups.append(follow_up)
    for follow_up in follow_ups:
        try:
            await follow_up()
        except Exception:
            log.exception("worker job %s failed in a follow-up", job.name, extra={"job": job.name})
    if rows:
        log.info(
            "worker job %s handled %d of %d",
            job.name,
            handled,
            len(rows),
            extra={
                "job": job.name,
                "claimed": len(rows),
                "handled": handled,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
    return handled


async def tick(jobs: Sequence[Job] = JOBS, **kwargs: Any) -> None:
    """Run every job once. One failing job is logged and doesn't stop the others."""
    for job in jobs:
        try:
            await run_job(job, **kwargs)
        except Exception:
            log.exception("worker job %s failed", job.name, extra={"job": job.name})


async def run(stop: asyncio.Event) -> None:
    log.info("worker started with %d jobs", len(JOBS))
    while not stop.is_set():
        await tick()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=get_settings().worker_tick_seconds)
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
