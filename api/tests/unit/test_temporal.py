"""The pieces of the Temporal runtime that need no server: inputs, timing, the clock, and the
deadline on the API's sends."""

import asyncio
import logging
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


class _Hanging:
    """A Temporal client whose signals never answer, as one that's up but overloaded."""

    def __init__(self) -> None:
        self.calls = 0

    def get_workflow_handle(self, workflow_id: str) -> "_Hanging":
        return self

    async def signal(self, name: str, args: object) -> None:
        self.calls += 1
        await asyncio.sleep(60)


async def test_a_send_temporal_doesnt_answer_gives_up_at_the_deadline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The API sends inside the request, so a slow Temporal must not hold the response: each
    send, retries included, gives up after the deadline, and `deliver` logs and drops it for
    the workflows' re-reads and reconcile to recover."""
    hanging = _Hanging()
    real = TemporalClient(cast(Client, hanging), schedules=False)
    before = signals.client()
    signals.use_client(Bounded(real, timedelta(seconds=0.2)))
    session = cast(AsyncSession, SimpleNamespace(info={}))
    signals.queue(session, "search:x", "pause")

    try:
        started = asyncio.get_running_loop().time()
        with caplog.at_level(logging.ERROR, "parley.signals"):
            sent = await asyncio.wait_for(signals.deliver(session), 5)
        took = asyncio.get_running_loop().time() - started
    finally:
        signals.use_client(before)
    assert [s.name for s in sent] == ["pause"]
    assert took < 1
    assert hanging.calls == 1
    assert "signal pause to search:x failed" in caplog.text
