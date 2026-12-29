"""The pieces of the Temporal runtime that need no server: inputs, timing and the clock."""

from datetime import UTC, datetime, timedelta

import pytest

from app import outreach
from app.settings import get_settings
from app.temporal import timing, workflow_input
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
