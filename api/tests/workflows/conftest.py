"""Workflow tests: the real workflows and activities on Temporal's time-skipping test server,
against the test database, with FakeLLM and the fake providers.

`flow` starts a test server and a worker on a task queue of its own, and installs a
`TemporalClient` on it as the signal client, so the API-side code a test calls (approving a
decision, recording a reply) signals and starts workflows the way it does in production. Time
only moves when a test skips it (`flow.skip`), so a test can look at what a workflow is waiting
for before letting it go on.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowExecutionStatus, WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

from app import signals
from app.db import get_sessionmaker
from app.providers.fake_outreach import FakeGmail
from app.temporal import TemporalClient, build_worker
from app.workflows.shared import Timing

GRACE = timedelta(seconds=120)


@dataclass
class Flow:
    env: WorkflowEnvironment
    client: TemporalClient
    queue: str

    async def skip(self, duration: timedelta) -> None:
        await self.env.sleep(duration)

    async def send(self, session: AsyncSession) -> None:
        """Commit, then deliver what the session queued, as a request does."""
        await session.commit()
        await signals.deliver(session)

    def handle(self, workflow_id: str) -> WorkflowHandle[Any, Any]:
        return self.env.client.get_workflow_handle(workflow_id)

    async def status(self, workflow_id: str) -> WorkflowExecutionStatus | None:
        return (await self.handle(workflow_id).describe()).status

    async def finished(self, workflow_id: str) -> None:
        await eventually(
            lambda: self.status(workflow_id),
            lambda s: s == WorkflowExecutionStatus.COMPLETED,
        )


async def eventually[T](
    read: Callable[[], Awaitable[T]],
    ok: Callable[[T], bool] = bool,
    *,
    seconds: float = 15.0,
) -> T:
    """Read until `ok` holds (in real time; workflow time stands still meanwhile)."""
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        value = await read()
        if ok(value):
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"Still {value!r} after {seconds} seconds")
        await asyncio.sleep(0.05)


async def fetch(query: Any) -> Any:
    """One scalar from a fresh session, so a test sees what the activities committed."""
    async with get_sessionmaker()() as s:
        return await s.scalar(query)


async def fetch_all(query: Any) -> list[Any]:
    async with get_sessionmaker()() as s:
        return list((await s.scalars(query)).all())


@pytest.fixture
async def flow(db: str) -> AsyncIterator[Flow]:
    FakeGmail.sent.clear()
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        queue = f"test-{uuid.uuid4()}"
        client = TemporalClient(env.client, task_queue=queue, times=Timing(), schedules=False)
        signals.use_client(client)
        async with build_worker(env.client, queue):
            yield Flow(env, client, queue)
    finally:
        await env.shutdown()
