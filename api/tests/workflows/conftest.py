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
from typing import Any

import pytest
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.api.enums.v1 import EventType
from temporalio.api.history.v1 import HistoryEvent
from temporalio.client import WorkflowExecutionStatus, WorkflowHandle, WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app import candidates, replies, searches, signals
from app.cards import draft as draft_card
from app.cards.base import Ref
from app.db import get_sessionmaker
from app.providers import fake_outreach, fake_people
from app.providers.fake_outreach import FakeGmail
from app.routes import dev
from app.shapes import NextStep
from app.signals import Signal
from app.tables import Candidate, Decision, Message, Person, Search, Turn, User
from app.temporal import TemporalClient, build_worker
from app.workflows.shared import DayInput, Timing
from tests import outreach
from tests.conftest import MakeUser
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


DAY = timedelta(days=1)


async def approved(
    session: AsyncSession,
    flow: Flow,
    setup: outreach.Setup,
    *,
    name: str = "Maya Okafor",
    company: str = "Lumen Pay",
    email: str | object | None = ...,
) -> Candidate:
    """A candidate the recruiter approves, which starts their workflow."""
    c = await outreach.candidate(
        session, setup, stage="new", name=name, company=company, email=email
    )
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Test")
    await flow.send(session)
    return c


async def next_step(c: Candidate) -> dict[str, Any] | None:
    step: NextStep | None = await fetch(select(Candidate.next_step).where(Candidate.id == c.id))
    return None if step is None else step.model_dump(mode="json")


async def waiting_on(c: Candidate, kind: str) -> dict[str, Any]:
    step = await eventually(lambda: next_step(c), lambda s: s is not None and s["kind"] == kind)
    assert step is not None
    return step


async def message(c: Candidate, key: str) -> Message | None:
    found: Message | None = await fetch(
        select(Message).where(Message.candidate_id == c.id, Message.key == key)
    )
    return found


async def status_of(c: Candidate, key: str) -> str | None:
    m = await message(c, key)
    return m.status if m else None


async def open_decisions(c: Candidate, kind: str) -> list[Decision]:
    return await fetch_all(
        select(Decision).where(
            Decision.candidate_id == c.id, Decision.kind == kind, Decision.status == "open"
        )
    )


async def one_open(c: Candidate, kind: str) -> Decision:
    found = await eventually(lambda: open_decisions(c, kind), lambda d: len(d) == 1)
    return found[0]


async def approve_draft(session: AsyncSession, user: User, m: Message) -> None:
    await draft_card.approve(session, user, Ref("message", str(m.id)), {})
    await flow_send(session)


async def flow_send(session: AsyncSession) -> None:
    await session.commit()
    await signals.deliver(session)


def sent_to(email: str) -> int:
    return sum(1 for s in FakeGmail.sent if email in s.to)


async def reply(session: AsyncSession, setup: outreach.Setup, c: Candidate, body: str) -> Message:
    """The person writes back, recorded as the mailbox records it."""
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    row = await replies.record_reply(
        session,
        candidate=fresh,
        person=person,
        channel="email",
        body=body,
        subject="Re: Senior Backend Engineer",
    )
    await flow_send(session)
    return row


async def contacted(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> tuple[outreach.Setup, Candidate]:
    """An autopilot candidate whose intro has gone."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    return setup, c


async def resting(flow: Flow, c: Candidate) -> timedelta:
    """Wait until the workflow sits on a timer, and return how long it set it for: a workflow
    that keeps looking again without waiting never gets there."""

    async def events() -> list[HistoryEvent]:
        return list((await flow.handle(signals.candidate_workflow(c.id)).fetch_history()).events)

    found = await eventually(
        events, lambda e: e[-1].event_type == EventType.EVENT_TYPE_TIMER_STARTED
    )
    return found[-1].timer_started_event_attributes.start_to_fire_timeout.ToTimedelta()


POLL = timedelta(seconds=150)


async def contacted_with_mailbox(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> tuple[outreach.Setup, Candidate]:
    """An autopilot candidate whose intro has gone, with the recruiter's mailbox workflow
    started to read what comes back."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await outreach.candidate(session, setup, stage="new")
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Test")
    assert setup.connection is not None
    signals.start_mailbox(session, setup.connection.id)
    await flow.send(session)
    await flow.skip(GRACE)
    await eventually(lambda: sent_intro(c), lambda m: m is not None)
    return setup, c


async def sent_intro(c: Candidate) -> Message | None:
    found: Message | None = await fetch(
        select(Message).where(
            Message.candidate_id == c.id, Message.key == "step:0", Message.status == "sent"
        )
    )
    return found


async def arrive(
    session: AsyncSession, setup: outreach.Setup, c: Candidate, kind: dev.InboxKind, body: str
) -> None:
    """A message arrives in the recruiter's fake Gmail, on the intro's thread."""
    sent = await sent_intro(c)
    assert sent is not None
    assert setup.connection is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    raw = dev.inbox_mail(
        kind,
        candidate=person,
        sent=sent,
        mailbox=setup.connection.handle,
        body=body,
    )
    fake_outreach.deliver(setup.connection.handle, raw, thread_id=sent.thread_id)


async def ready(session: AsyncSession, make_user: MakeUser, **rules: object) -> outreach.Setup:
    """A recruiter with people search on and a draft search, ready to start."""
    setup = await outreach.ready(session, make_user)
    setup.user.rules = outreach.rules(**rules)
    fake_people.set_mode(setup.user.id, "on")
    setup.search.status = "draft"
    setup.search.started_at = None
    await session.commit()
    return setup


async def start(session: AsyncSession, flow: Flow, search: Search) -> None:
    await session.refresh(search)
    await searches.start(session, search, actor="you")
    await flow.send(session)


def search_wf(search: Search) -> str:
    return signals.search_workflow(search.id)


async def rounds(search: Search) -> list[Turn]:
    return await fetch_all(
        select(Turn).where(Turn.search_id == search.id, Turn.kind == "update").order_by(Turn.key)
    )


async def run_day(flow: Flow, user: User, *, keep: str | None = None) -> list[str]:
    workflow_id = f"{signals.day_workflow(user.id)}-{uuid.uuid4().hex[:8]}"
    result: list[str] = await flow.env.client.execute_workflow(
        "DayWorkflow",
        DayInput(user_id=str(user.id)),
        id=workflow_id,
        task_queue=flow.queue,
        result_type=list[str],
    )
    if keep:
        await flow.keep(keep, workflow_id)
    return result
