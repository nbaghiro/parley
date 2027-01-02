"""Reaching Temporal: the client, the workflow client the API and activities signal through, the
daily schedules, and the worker (`.docs/agent-runtime.md` sections 1 and 2).

- `connect(settings)` returns a client for `TEMPORAL_ADDRESS` and `TEMPORAL_NAMESPACE`, with TLS
  and API-key auth when `TEMPORAL_API_KEY` is set (Temporal Cloud). It uses the Pydantic data
  converter, so workflow inputs are the models in `app.workflows.shared`.
- `TemporalClient` is the `app.signals.WorkflowClient` behind every signal: it starts workflows
  (a start for an id that's already running finds that run), signals them, and sets schedules.
  A `reply_received` for a candidate whose workflow has finished starts it again with the
  signal, so a late reply is still read. Calls that fail because Temporal is briefly unreachable
  are retried a few times; after that the failure is logged, and the workflows' periodic
  re-reads of Postgres pick the change up.
- `Bounded` wraps the API's client. The API sends inside the request, after the commit, so it
  waits at most `REQUEST_DEADLINE` in total for everything the request queued; what hasn't gone
  by then carries on in the background, retries included, and the response doesn't wait for it.
  Each workflow's signals go one at a time in the order they were queued, across requests too.
  A send still going `BACKGROUND_DEADLINE` after it was queued is logged and dropped, and
  recovered the same way as a refused call. `drain(...)` waits for the rest when the API stops.
- `day_schedule(...)` and `set_day_schedule(...)` keep one schedule per recruiter, id
  `user:{id}:day`, that starts `DayWorkflow` at `brief_at` in their time zone.
  `sync_schedules(...)` sets them all and removes those whose recruiter is gone; the worker
  runs it as it starts and hourly.
- `build_worker(client, task_queue)` hosts every workflow and activity. Asked to stop, it stops
  polling and gives running activities `SHUTDOWN_GRACE` to finish, just under the 300 seconds
  Render waits for the worker (`render.yaml`), so a deploy doesn't cut a round or a send short.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import timedelta

from sqlalchemy import select
from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleCalendarSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleRange,
    ScheduleSpec,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import Worker

from app.db import get_sessionmaker
from app.observability import current_user_id
from app.settings import Settings, get_settings
from app.signals import Args, Signal, WorkflowClient, day_workflow
from app.tables import User
from app.workflows.shared import (
    CandidateInput,
    DayInput,
    MailboxInput,
    SearchInput,
    Timing,
)

log = logging.getLogger("parley.temporal")

# Signals that start a finished workflow again, carrying the signal.
RESTARTS = frozenset({"reply_received"})
CANDIDATE_PREFIX = "candidate:"
RETRYABLE = frozenset(
    {RPCStatusCode.UNAVAILABLE, RPCStatusCode.DEADLINE_EXCEEDED, RPCStatusCode.RESOURCE_EXHAUSTED}
)
ATTEMPTS = 3
# How long a request waits, in total, for the starts and signals it queued.
REQUEST_DEADLINE = timedelta(seconds=2)
# How long one start or signal may take, retries included, counted from when it was queued
# (so the wait behind earlier signals to its workflow and for a free slot counts too), before
# it's logged and dropped.
BACKGROUND_DEADLINE = timedelta(seconds=60)
# How many starts and signals the API sends at once, and how many of those for one recruiter.
PARALLEL_SENDS = 16
USER_SENDS = 8
# How many workflows' signals may wait in the background before new ones are dropped.
MAX_PENDING = 2000
# How long the API, asked to stop, waits for the sends still going.
SHUTDOWN_DRAIN = timedelta(seconds=10)
DAY_SCHEDULE = re.compile(
    r"user:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}):day"
)
ORPHAN_BATCH = 1000
SHUTDOWN_GRACE = timedelta(seconds=290)


def timing(settings: Settings | None = None) -> Timing:
    s = settings or get_settings()
    return Timing(
        scale=s.time_scale,
        grace_seconds=s.send_grace_seconds,
        mail_poll_seconds=s.mail_poll_seconds,
        source_every_hours=s.source_every_hours,
    )


async def connect(settings: Settings | None = None, *, lazy: bool = False) -> Client:
    s = settings or get_settings()
    return await Client.connect(
        s.temporal_address,
        namespace=s.temporal_namespace,
        api_key=s.temporal_api_key or None,
        tls=bool(s.temporal_api_key),
        data_converter=pydantic_data_converter,
        lazy=lazy,
    )


def workflow_input(
    workflow_type: str, args: Args, t: Timing
) -> SearchInput | CandidateInput | MailboxInput | DayInput:
    """The input a workflow starts with, from the ids the domain code queued."""
    if workflow_type == "SearchWorkflow":
        return SearchInput(search_id=str(args["search_id"]), timing=t)
    if workflow_type == "CandidateWorkflow":
        return CandidateInput(candidate_id=str(args["candidate_id"]), timing=t)
    if workflow_type == "MailboxWorkflow":
        return MailboxInput(connection_id=str(args["connection_id"]), timing=t)
    if workflow_type == "DayWorkflow":
        return DayInput(user_id=str(args["user_id"]), timing=t)
    raise ValueError(f"Unknown workflow type {workflow_type!r}")


def day_schedule(
    user_id: uuid.UUID | str, brief_at: str, tz: str, task_queue: str, t: Timing
) -> Schedule:
    hour, minute = (int(part) for part in brief_at.split(":", 1))
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "DayWorkflow",
            DayInput(user_id=str(user_id), timing=t),
            id=day_workflow(uuid.UUID(str(user_id))),
            task_queue=task_queue,
        ),
        spec=ScheduleSpec(
            calendars=[
                ScheduleCalendarSpec(hour=[ScheduleRange(hour)], minute=[ScheduleRange(minute)])
            ],
            time_zone_name=tz,
        ),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def set_day_schedule(
    client: Client, user_id: uuid.UUID | str, brief_at: str, tz: str, task_queue: str, t: Timing
) -> None:
    """Create the recruiter's daily schedule, or move it to a new time."""
    schedule = day_schedule(user_id, brief_at, tz, task_queue, t)
    schedule_id = day_workflow(uuid.UUID(str(user_id)))
    try:
        await client.create_schedule(schedule_id, schedule)
    except ScheduleAlreadyRunningError:

        def update(_: ScheduleUpdateInput) -> ScheduleUpdate:
            return ScheduleUpdate(schedule=schedule)

        await client.get_schedule_handle(schedule_id).update(update)


class Bounded:
    """The API's workflow client: a request waits at most `deadline` in total for its sends,
    and the rest go on in the background (`app.signals.deliver` hands over the whole batch).
    Each workflow's signals are sent in order, one at a time, including those queued by later
    requests while earlier ones are still going. That order holds within this API process,
    which is why the API runs as one (`.docs/deploy.md`). A failed send is logged and the next
    one still goes.

    `background` counts from when a signal was queued, so time spent behind earlier signals
    to the same workflow, or waiting for a free slot, counts too. A signal older than that is
    logged and dropped unsent. At most `PARALLEL_SENDS` go at once, and at most `USER_SENDS`
    of those for one recruiter, so one account's bulk action leaves slots for everyone else.
    Past `MAX_PENDING` workflows waiting, a new one is logged and dropped."""

    def __init__(
        self,
        inner: WorkflowClient,
        deadline: timedelta = REQUEST_DEADLINE,
        background: timedelta = BACKGROUND_DEADLINE,
    ) -> None:
        self.inner = inner
        self.deadline = deadline
        self.background = background
        # Every unfinished task, with the signals it hasn't sent yet, so none is garbage
        # collected mid-flight and `drain` can say what it gave up on. And the last task
        # queued for each workflow, which the next one for that workflow waits on.
        self.pending: dict[asyncio.Task[None], list[Signal]] = {}
        self._last: dict[str, asyncio.Task[None]] = {}
        self._parallel = asyncio.Semaphore(PARALLEL_SENDS)
        # Each recruiter's own limit, and how many of their tasks use it, so it's removed
        # once they have none.
        self._per_user: dict[str, tuple[asyncio.Semaphore, int]] = {}
        self._batches = 0
        self._closed = False

    async def send(self, signal: Signal) -> None:
        await self.send_all([signal])

    async def send_all(self, batch: Sequence[Signal]) -> None:
        by_workflow: dict[str, list[Signal]] = {}
        for signal in batch:
            by_workflow.setdefault(signal.workflow_id, []).append(signal)
        if not by_workflow:
            return
        # The recruiter whose request this is; a batch sent outside a signed-in request is
        # limited on its own.
        self._batches += 1
        owner = current_user_id() or f"batch:{self._batches}"
        queued_at = asyncio.get_running_loop().time()
        tasks = [
            task
            for workflow_id, queued in by_workflow.items()
            if (task := self._queue(workflow_id, queued, owner, queued_at)) is not None
        ]
        if not tasks:
            return
        _, going = await asyncio.wait(tasks, timeout=self.deadline.total_seconds())
        if going:
            log.warning(
                "signals to %d workflows still going after %ss, carrying on in the background",
                len(going),
                self.deadline.total_seconds(),
            )

    def _queue(
        self, workflow_id: str, queued: list[Signal], owner: str, queued_at: float
    ) -> asyncio.Task[None] | None:
        if self._closed or len(self.pending) >= MAX_PENDING:
            why = "the API is stopping" if self._closed else f"{MAX_PENDING} workflows are waiting"
            for signal in queued:
                log.error("signal %s to %s dropped unsent: %s", signal.name, workflow_id, why)
            return None
        task = asyncio.create_task(
            self._send_in_turn(self._last.get(workflow_id), queued, owner, queued_at)
        )
        self._last[workflow_id] = task
        self.pending[task] = queued

        def settled(done: asyncio.Task[None]) -> None:
            self.pending.pop(done, None)
            if self._last.get(workflow_id) is done:
                del self._last[workflow_id]
            if not done.cancelled() and done.exception() is not None:
                log.error("signals to %s failed", workflow_id, exc_info=done.exception())

        task.add_done_callback(settled)
        return task

    async def _send_in_turn(
        self,
        before: asyncio.Task[None] | None,
        queued: list[Signal],
        owner: str,
        queued_at: float,
    ) -> None:
        loop = asyncio.get_running_loop()
        limit, users = self._per_user.get(owner, (asyncio.Semaphore(USER_SENDS), 0))
        self._per_user[owner] = (limit, users + 1)
        try:
            if before is not None:
                await asyncio.wait({before})
            # `queued` is also what `drain` reports as unsent, so each signal leaves it once
            # it has been tried or dropped.
            while queued:
                signal = queued[0]
                try:
                    async with limit, self._parallel:
                        left = self.background.total_seconds() - (loop.time() - queued_at)
                        if left <= 0:
                            log.error(
                                "signal %s to %s dropped unsent: queued %.0fs ago",
                                signal.name,
                                signal.workflow_id,
                                loop.time() - queued_at,
                            )
                            continue
                        async with asyncio.timeout(left):
                            await self.inner.send(signal)
                except Exception:
                    log.exception("signal %s to %s failed", signal.name, signal.workflow_id)
                finally:
                    if queued and queued[0] is signal:
                        queued.pop(0)
        finally:
            limit, users = self._per_user[owner]
            if users == 1:
                del self._per_user[owner]
            else:
                self._per_user[owner] = (limit, users - 1)

    async def drain(self, within: timedelta) -> None:
        """Wait up to `within` for the sends still going, including any queued meanwhile, then
        cancel the rest and log each signal left unsent. A signal queued after this returns is
        logged and dropped."""
        loop = asyncio.get_running_loop()
        stop = loop.time() + within.total_seconds()
        while self.pending and (left := stop - loop.time()) > 0:
            await asyncio.wait(set(self.pending), timeout=left)
        self._closed = True
        unsent = dict(self.pending)
        if not unsent:
            return
        for task in unsent:
            task.cancel()
        log.error("stopped with signals to %d workflows unsent", len(unsent))
        for queued in unsent.values():
            for signal in queued:
                log.error("signal %s to %s unsent at shutdown", signal.name, signal.workflow_id)
        await asyncio.wait(unsent)


class TemporalClient:
    """Sends the signals, starts and schedules the domain code queued (`app.signals`)."""

    def __init__(
        self,
        client: Client | None = None,
        *,
        settings: Settings | None = None,
        task_queue: str | None = None,
        times: Timing | None = None,
        schedules: bool = True,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._lock = asyncio.Lock()
        self.task_queue = task_queue or self._settings.temporal_task_queue
        self.timing = times or timing(self._settings)
        # Off for Temporal's time-skipping test server, which has no schedules.
        self.schedules = schedules

    async def client(self) -> Client:
        if self._client is None:
            async with self._lock:
                if self._client is None:
                    self._client = await connect(self._settings, lazy=True)
        return self._client

    async def send(self, signal: Signal) -> None:
        for attempt in range(ATTEMPTS):
            try:
                await self._send(signal)
                return
            except RPCError as e:
                if e.status not in RETRYABLE or attempt == ATTEMPTS - 1:
                    raise
                await asyncio.sleep(0.2 * 2**attempt)

    async def _send(self, signal: Signal) -> None:
        client = await self.client()
        if signal.kind == "schedule":
            if not self.schedules:
                return
            await set_day_schedule(
                client,
                str(signal.args["user_id"]),
                str(signal.args["brief_at"]),
                str(signal.args["tz"]),
                self.task_queue,
                self.timing,
            )
            return
        if signal.kind == "unschedule":
            if not self.schedules:
                return
            try:
                await client.get_schedule_handle(signal.workflow_id).delete()
            except RPCError as e:
                if e.status != RPCStatusCode.NOT_FOUND:
                    raise
            return
        if signal.kind == "terminate":
            try:
                await client.get_workflow_handle(signal.workflow_id).terminate(
                    reason=str(signal.args.get("why") or "")
                )
            except RPCError as e:
                if e.status != RPCStatusCode.NOT_FOUND:
                    raise
            return
        if signal.kind == "start":
            await client.start_workflow(
                signal.name,
                workflow_input(signal.name, signal.args, self.timing),
                id=signal.workflow_id,
                task_queue=self.task_queue,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
            return
        try:
            await client.get_workflow_handle(signal.workflow_id).signal(signal.name, signal.args)
        except RPCError as e:
            if e.status != RPCStatusCode.NOT_FOUND:
                raise
            if signal.name in RESTARTS and signal.workflow_id.startswith(CANDIDATE_PREFIX):
                candidate_id = signal.workflow_id[len(CANDIDATE_PREFIX) :]
                await client.start_workflow(
                    "CandidateWorkflow",
                    CandidateInput(candidate_id=candidate_id, timing=self.timing),
                    id=signal.workflow_id,
                    task_queue=self.task_queue,
                    start_signal=signal.name,
                    start_signal_args=[signal.args],
                )
                return
            log.info("%s isn't running, so %s wasn't sent", signal.workflow_id, signal.name)


async def sync_schedules(client: Client, task_queue: str, t: Timing) -> int:
    """Set every recruiter's daily schedule and remove those of recruiters who are gone (the
    worker does this as it starts and hourly, `app.reconcile.keep_reconciling`). A schedule
    Temporal refuses is logged and the rest are still set, so one recruiter can't hold up the
    others; the API sets it again when their rules change. Returns how many were set."""
    async with get_sessionmaker()() as session:
        users = (await session.execute(select(User.id, User.rules))).all()
    done = 0
    for user_id, rules in users:
        try:
            await set_day_schedule(
                client, user_id, rules.brief_at, rules.quiet_hours.tz, task_queue, t
            )
        except Exception:
            log.exception("couldn't set the daily schedule for user %s", user_id)
            continue
        done += 1
    await remove_orphan_schedules(client)
    return done


async def orphaned(schedule_ids: Iterable[str]) -> list[str]:
    """The daily schedules among `schedule_ids` whose recruiter no longer exists. Read after
    the schedules were listed, so a recruiter who signed up meanwhile is found."""
    owners: dict[uuid.UUID, str] = {}
    for schedule_id in schedule_ids:
        found = DAY_SCHEDULE.fullmatch(schedule_id)
        if found:
            owners[uuid.UUID(found[1])] = schedule_id
    ids = list(owners)
    present: set[uuid.UUID] = set()
    async with get_sessionmaker()() as session:
        for start in range(0, len(ids), ORPHAN_BATCH):
            chunk = ids[start : start + ORPHAN_BATCH]
            present.update((await session.scalars(select(User.id).where(User.id.in_(chunk)))).all())
    return [schedule_id for user_id, schedule_id in owners.items() if user_id not in present]


async def remove_orphan_schedules(client: Client) -> int:
    """Delete the daily schedule of every recruiter who is gone: an account deletion whose
    `unschedule` Temporal never took. Returns how many went."""
    try:
        listed = [s.id async for s in await client.list_schedules()]
    except RPCError as e:
        log.warning("couldn't list the daily schedules: %s", e.message)
        return 0
    removed = 0
    for schedule_id in await orphaned(listed):
        try:
            await client.get_schedule_handle(schedule_id).delete()
        except RPCError as e:
            if e.status != RPCStatusCode.NOT_FOUND:
                log.exception("couldn't remove the orphaned schedule %s", schedule_id)
            continue
        log.info("removed the daily schedule %s: its recruiter is gone", schedule_id)
        removed += 1
    return removed


def workflows() -> list[type[object]]:
    """Every workflow the worker runs. Imported here rather than at the top, so the API, which
    signals through this module, doesn't load the workflow code."""
    from app.workflows.candidate import CandidateWorkflow
    from app.workflows.day import DayWorkflow
    from app.workflows.mailbox import MailboxWorkflow
    from app.workflows.search import SearchWorkflow

    return [SearchWorkflow, CandidateWorkflow, MailboxWorkflow, DayWorkflow]


def build_worker(
    client: Client,
    task_queue: str,
    *,
    activities: Sequence[Callable[..., object]] | None = None,
    shutdown_grace: timedelta = SHUTDOWN_GRACE,
) -> Worker:
    from app.activities import ACTIVITIES

    return Worker(
        client,
        task_queue=task_queue,
        workflows=workflows(),
        activities=list(activities if activities is not None else ACTIVITIES),
        graceful_shutdown_timeout=shutdown_grace,
    )
