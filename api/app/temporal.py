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
- `day_schedule(...)` and `set_day_schedule(...)` keep one schedule per recruiter, id
  `user:{id}:day`, that starts `DayWorkflow` at `brief_at` in their time zone.
- `build_worker(client, task_queue)` hosts every workflow and activity.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Any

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

from app.settings import Settings, get_settings
from app.signals import Signal, day_workflow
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


def workflow_input(workflow_type: str, args: dict[str, Any], t: Timing) -> Any:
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
                signal.args["user_id"],
                signal.args["brief_at"],
                signal.args["tz"],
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
    """Set every recruiter's daily schedule (the worker does this as it starts)."""
    from sqlalchemy import select

    from app.db import get_sessionmaker
    from app.shapes import Rules
    from app.tables import User

    async with get_sessionmaker()() as session:
        users = (await session.execute(select(User.id, User.rules))).all()
    for user_id, rules in users:
        r = Rules.model_validate(rules)
        await set_day_schedule(client, user_id, r.brief_at, r.quiet_hours.tz, task_queue, t)
    return len(users)


def build_worker(
    client: Client, task_queue: str, *, activities: Sequence[Any] | None = None
) -> Worker:
    from app.activities import ACTIVITIES
    from app.workflows.all import WORKFLOWS

    return Worker(
        client,
        task_queue=task_queue,
        workflows=WORKFLOWS,
        activities=list(activities if activities is not None else ACTIVITIES),
    )
