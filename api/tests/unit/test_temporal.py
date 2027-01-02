"""The pieces of the Temporal runtime that need no server: inputs, timing, the clock, and the
API's deadline on its sends."""

import asyncio
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client

from app import outreach, signals
from app.settings import get_settings
from app.temporal import Bounded, TemporalClient, timing, workflow_input
from app.workflows.shared import CandidateInput, SearchInput, Timing, until


def test_each_workflow_starts_from_the_ids_the_domain_queued() -> None:
    t = Timing(scale=10)
    search = workflow_input("SearchWorkflow", {"search_id": "s-1"}, t)
    assert search == SearchInput(search_id="s-1", timing=t)
    candidate = workflow_input("CandidateWorkflow", {"candidate_id": "c-1"}, t)
    assert candidate == CandidateInput(candidate_id="c-1", timing=t)
    with pytest.raises(ValueError, match="Unknown workflow type"):
        workflow_input("NoSuchWorkflow", {}, t)


def test_time_scale_shortens_what_a_workflow_waits() -> None:
    t = Timing(scale=8640, grace_seconds=8640, mail_poll_seconds=120, source_every_hours=24)
    assert t.grace == timedelta(seconds=1)
    assert t.source_every == timedelta(seconds=10)
    assert t.of(timedelta(days=4)) == timedelta(seconds=40)
    assert Timing().grace == timedelta(minutes=2)


def test_timing_comes_from_the_settings() -> None:
    assert timing() == Timing(
        scale=1, grace_seconds=120, mail_poll_seconds=120, source_every_hours=24
    )


def test_a_sequence_day_follows_the_time_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    assert outreach.sequence_day(3) == timedelta(days=3)
    monkeypatch.setattr(get_settings(), "time_scale", 8640.0)
    assert outreach.sequence_day(3) == timedelta(seconds=30)


def test_until_is_never_negative() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    assert until(now, now + timedelta(hours=1)) == timedelta(hours=1)
    assert until(now, now - timedelta(hours=1)) == timedelta(0)
    assert until(now, None) == timedelta(0)


class _Slow:
    """A Temporal that's up but slow: each send takes `takes` seconds, then is kept in order.
    A signal named in `fails` is refused once it has taken its time."""

    def __init__(self, takes: float, fails: frozenset[str] = frozenset()) -> None:
        self.takes = takes
        self.fails = fails
        self.sent: list[signals.Signal] = []

    async def send(self, signal: signals.Signal) -> None:
        await asyncio.sleep(self.takes)
        if signal.name in self.fails:
            raise ConnectionError("refused")
        self.sent.append(signal)

    def to(self, workflow_id: str) -> list[str]:
        return [s.name for s in self.sent if s.workflow_id == workflow_id]


def _session() -> AsyncSession:
    return cast(AsyncSession, SimpleNamespace(info={}))


async def _deliver_timed(session: AsyncSession) -> float:
    started = asyncio.get_running_loop().time()
    await asyncio.wait_for(signals.deliver(session), 10)
    return asyncio.get_running_loop().time() - started


@pytest.fixture
def slow_api() -> Iterator[tuple[Bounded, _Slow]]:
    """The API's client in front of a Temporal that takes 0.3 s a send, with a 0.2 s deadline
    on each request. What's still going when the test ends is cancelled."""
    temporal = _Slow(0.3)
    bounded = Bounded(temporal, timedelta(seconds=0.2))
    before = signals.client()
    signals.use_client(bounded)
    yield bounded, temporal
    signals.use_client(before)
    for task in bounded.pending:
        task.cancel()


async def test_a_slow_temporal_still_gets_every_signal_in_order_after_the_request_returns(
    slow_api: tuple[Bounded, _Slow],
) -> None:
    """The request waits at most the deadline for all its sends together. What hasn't gone by
    then goes on in the background, each workflow's signals in the order they were queued."""
    bounded, temporal = slow_api
    session = _session()
    signals.queue(session, "search:s", "find_more")
    for name in ("decided", "resume", "edit", "send_now"):
        signals.queue(session, "candidate:c", name)

    assert await _deliver_timed(session) < 0.5
    assert temporal.sent == []
    await bounded.drain(timedelta(seconds=5))
    assert temporal.to("search:s") == ["find_more"]
    assert temporal.to("candidate:c") == ["decided", "resume", "edit", "send_now"]
    assert not bounded.pending


async def test_a_later_requests_signal_waits_for_the_ones_still_going_to_that_workflow(
    slow_api: tuple[Bounded, _Slow],
) -> None:
    bounded, temporal = slow_api
    first, second = _session(), _session()
    signals.queue(first, "candidate:c", "pause")
    signals.queue(first, "candidate:c", "edit")
    await _deliver_timed(first)
    signals.queue(second, "candidate:c", "resume")
    await _deliver_timed(second)
    await bounded.drain(timedelta(seconds=5))
    assert temporal.to("candidate:c") == ["pause", "edit", "resume"]


async def test_resume_everything_for_many_people_returns_within_the_deadline(
    slow_api: tuple[Bounded, _Slow],
) -> None:
    """The deadline is for the whole request, not each signal: 120 workflows that each take
    longer than it still answer in about the deadline, and every one of them is told."""
    bounded, temporal = slow_api
    session = _session()
    for n in range(120):
        signals.queue(session, f"candidate:{n}", "resume")
    assert await _deliver_timed(session) < 0.5
    await bounded.drain(timedelta(seconds=10))
    assert len(temporal.sent) == 120


async def test_a_refused_signal_is_logged_and_the_next_one_to_that_workflow_still_goes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    temporal = _Slow(0.0, fails=frozenset({"pause"}))
    bounded = Bounded(temporal, timedelta(seconds=1))
    before = signals.client()
    signals.use_client(bounded)
    session = _session()
    signals.queue(session, "candidate:c", "pause")
    signals.queue(session, "candidate:c", "resume")
    try:
        with caplog.at_level(logging.ERROR, "parley.temporal"):
            await signals.deliver(session)
    finally:
        signals.use_client(before)
    assert temporal.to("candidate:c") == ["resume"]
    assert "signal pause to candidate:c failed" in caplog.text


class _Hanging:
    """A Temporal client whose signals never answer, as one that's up but overloaded."""

    def __init__(self) -> None:
        self.calls = 0

    def get_workflow_handle(self, workflow_id: str) -> "_Hanging":
        return self

    async def signal(self, name: str, args: object) -> None:
        self.calls += 1
        await asyncio.sleep(60)


async def test_a_send_temporal_never_answers_is_dropped_after_the_background_deadline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The request answers at its deadline. The send goes on in the background until its own
    deadline, is logged and dropped for the workflows' re-reads and reconcile to recover, and
    the next signal to that workflow is still tried."""
    hanging = _Hanging()
    real = TemporalClient(cast(Client, hanging), schedules=False)
    bounded = Bounded(real, timedelta(seconds=0.1), background=timedelta(seconds=0.3))
    before = signals.client()
    signals.use_client(bounded)
    session = _session()
    signals.queue(session, "search:x", "pause")
    signals.queue(session, "search:x", "resume")
    try:
        with caplog.at_level(logging.ERROR, "parley.temporal"):
            assert await _deliver_timed(session) < 0.3
            await bounded.drain(timedelta(seconds=5))
    finally:
        signals.use_client(before)
    assert hanging.calls == 2
    assert "signal pause to search:x failed" in caplog.text
    assert "signal resume to search:x failed" in caplog.text
    assert not bounded.pending


async def test_stopping_waits_a_bounded_time_then_cancels_what_is_left(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bounded = Bounded(_Slow(60), timedelta(seconds=0.05))
    before = signals.client()
    signals.use_client(bounded)
    session = _session()
    signals.queue(session, "search:x", "pause")
    try:
        await signals.deliver(session)
        started = asyncio.get_running_loop().time()
        with caplog.at_level(logging.ERROR, "parley.temporal"):
            await bounded.drain(timedelta(seconds=0.2))
        assert asyncio.get_running_loop().time() - started < 1
    finally:
        signals.use_client(before)
    assert not bounded.pending
    assert "stopped with signals to 1 workflows unsent" in caplog.text
