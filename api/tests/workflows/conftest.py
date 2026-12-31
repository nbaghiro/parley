"""Workflow tests: the real workflows and activities on Temporal's time-skipping test server,
against the test database, with FakeLLM and the fake providers.

`flow` starts a test server and a worker on a task queue of its own, and installs a
`TemporalClient` on it as the signal client, so the API-side code a test calls (approving a
decision, recording a reply) signals and starts workflows the way it does in production. Time
only moves when a test skips it (`flow.skip`), so a test can look at what a workflow is waiting
for before letting it go on.

`flow.restart()` stops the worker, cancelling whatever it was running, and starts a new one on
the same queue, as a crashed host does. The test workers get no shutdown grace for that reason
(production's is `app.temporal.SHUTDOWN_GRACE`).

`flow.keep(name, workflow_id)` saves a workflow's history to `histories/{name}.json` when
`RECORD_HISTORIES=1` (`make record-histories`), and does nothing otherwise. `test_replay.py`
replays every saved history, and those kept by hand under `histories/kept/`, against the
current workflow code, so a change that would break a run already in flight fails there first.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.api.enums.v1 import EventType
from temporalio.client import WorkflowExecutionStatus, WorkflowHandle, WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app import signals
from app.db import get_sessionmaker
from app.signals import Signal
from app.tables import Candidate
from app.temporal import TemporalClient, build_worker
from app.workflows.shared import Timing
from tests.helpers import eventually

GRACE = timedelta(seconds=120)
# Stopping a test worker cancels what it runs at once, as a crash does.
CRASH = timedelta(0)


HISTORIES = Path(__file__).parent / "histories"
# History events after which the workflow still has work to do before it waits.
OPEN_TASK = frozenset(
    {
        EventType.EVENT_TYPE_WORKFLOW_TASK_SCHEDULED,
        EventType.EVENT_TYPE_WORKFLOW_TASK_STARTED,
        EventType.EVENT_TYPE_WORKFLOW_EXECUTION_SIGNALED,
        EventType.EVENT_TYPE_ACTIVITY_TASK_COMPLETED,
        EventType.EVENT_TYPE_ACTIVITY_TASK_FAILED,
        EventType.EVENT_TYPE_TIMER_FIRED,
    }
)


def recording() -> bool:
    return os.environ.get("RECORD_HISTORIES") == "1"


class TrackedClient(TemporalClient):
    """The real client, noting every workflow it starts or signals, so a skip can wait for
    them all to settle first."""

    touched: set[str]

    async def send(self, signal: Signal) -> None:
        if signal.kind not in ("schedule", "unschedule"):
            self.touched.add(signal.workflow_id)
        await super().send(signal)


@dataclass
class Flow:
    env: WorkflowEnvironment
    client: TrackedClient
    queue: str
    worker: Worker
    running: asyncio.Task[None]

    async def skip(self, duration: timedelta) -> None:
        # A skip that lands while a workflow task is open can hang the time-skipping server.
        # Activities may stay pending (held, or waiting out a retry), since time has to pass.
        for workflow_id in sorted(self.client.touched):
            await self.settle(workflow_id, activities=False)
        await self.env.sleep(duration)

    async def restart(self, activities: Sequence[Callable[..., object]] | None = None) -> None:
        """Stop the worker (what it's running is cancelled) and start a fresh one, with the
        real activities or the ones given."""
        await self.stop()
        self.worker = build_worker(
            self.env.client, self.queue, activities=activities, shutdown_grace=CRASH
        )
        self.running = asyncio.create_task(self.worker.run())

    async def stop(self) -> None:
        await self.worker.shutdown()
        await self.running

    async def keep(self, name: str, workflow_id: str, *, last: bool = False) -> None:
        """Save every run of the workflow (continue-as-new makes several) for the replay
        test, when recording. `last` saves only the latest run: for a test that made the
        workflow continue as new sooner than the code does (`MAX_ITERATIONS`), whose earlier
        runs only replay under that same setting."""
        if not recording():
            return
        HISTORIES.mkdir(exist_ok=True)
        # The test server has no visibility queries, so the runs are found by walking back
        # from the latest along each run's `continued_execution_run_id`.
        runs: list[WorkflowHistory] = []
        run_id: str | None = None
        while True:
            history = await self.env.client.get_workflow_handle(
                workflow_id, run_id=run_id
            ).fetch_history()
            runs.insert(0, history)
            started = history.events[0].workflow_execution_started_event_attributes
            run_id = started.continued_execution_run_id or None
            if run_id is None or last:
                break
        for n, history in enumerate(runs):
            # A failed activity's stack trace holds this machine's paths, and replay ignores it.
            for event in history.events:
                failure = event.activity_task_failed_event_attributes.failure
                while failure.ByteSize():
                    failure.stack_trace = ""
                    failure = failure.cause
            suffix = f"-{n}" if len(runs) > 1 else ""
            (HISTORIES / f"{name}{suffix}.json").write_text(history.to_json(), encoding="utf-8")

    async def send(self, session: AsyncSession) -> None:
        """Commit, then deliver what the session queued, as a request does."""
        await session.commit()
        await signals.deliver(session)

    def handle(self, workflow_id: str) -> WorkflowHandle[object, object]:
        return self.env.client.get_workflow_handle(workflow_id)

    async def status(self, workflow_id: str) -> WorkflowExecutionStatus | None:
        return (await self.handle(workflow_id).describe()).status

    async def settle(self, workflow_id: str, *, activities: bool = True) -> None:
        """Wait until the workflow has handled what it was sent: its history ends in a
        completed workflow task (or the run ended) and no activity is running. Skipping time
        while a signal's workflow task is still open can trip the time-skipping server
        ("invalid history builder state"), and the skip then times out."""

        async def quiet() -> bool:
            handle = self.handle(workflow_id)
            try:
                described = await handle.describe()
            except RPCError as e:
                if e.status == RPCStatusCode.NOT_FOUND:
                    return True
                raise
            if activities and described.raw_description.pending_activities:
                return False
            history = await handle.fetch_history()
            return history.events[-1].event_type not in OPEN_TASK

        await eventually(quiet)

    async def finished(self, workflow_id: str) -> None:
        await eventually(
            lambda: self.status(workflow_id),
            lambda s: s == WorkflowExecutionStatus.COMPLETED,
        )


async def fetch[T](query: Select[T]) -> T | None:
    """One scalar from a fresh session, so a test sees what the activities committed."""
    async with get_sessionmaker()() as s:
        return await s.scalar(query)


async def stage_of(c: Candidate) -> str:
    stage = await fetch(select(Candidate.stage).where(Candidate.id == c.id))
    assert stage is not None
    return stage


async def count(query: Select[int]) -> int:
    return await fetch(query) or 0


async def fetch_all[T](query: Select[T]) -> list[T]:
    async with get_sessionmaker()() as s:
        return list((await s.scalars(query)).all())


@pytest.fixture
async def flow(db: str) -> AsyncIterator[Flow]:
    # A fixed identity, so recorded histories don't carry the machine's host name.
    env = await WorkflowEnvironment.start_time_skipping(
        data_converter=pydantic_data_converter, identity="parley-tests"
    )
    server_up = True
    try:
        queue = f"test-{uuid.uuid4()}"
        client = TrackedClient(env.client, task_queue=queue, times=Timing(), schedules=False)
        client.touched = set()
        signals.use_client(client)
        worker = build_worker(env.client, queue, shutdown_grace=CRASH)
        flow = Flow(env, client, queue, worker, asyncio.create_task(worker.run()))
        try:
            yield flow
        finally:
            # Under load the test server can leave a worker poll unanswered, so shutdown never
            # finishes. Stopping the server usually ends the poll; if even that doesn't, the
            # worker is cancelled, so a stuck teardown costs a minute rather than the whole run.
            stopping = asyncio.ensure_future(flow.stop())
            done, _ = await asyncio.wait({stopping}, timeout=30)
            if not done:
                server_up = False
                await asyncio.wait({asyncio.ensure_future(env.shutdown())}, timeout=15)
                done, _ = await asyncio.wait({stopping}, timeout=15)
            if not done:
                flow.running.cancel()
                stopping.cancel()
                await asyncio.gather(flow.running, stopping, return_exceptions=True)
            else:
                await stopping
    finally:
        if server_up:
            await env.shutdown()
