import asyncio
from typing import Any

import pytest
from sqlalchemy import select

from app import worker
from app.tables import Search


def job(name: str) -> worker.Job:
    async def handle(session: Any, row: Any) -> None:
        pass

    return worker.Job(name=name, due=lambda now: select(Search), handle=handle)


async def test_tick_runs_every_job_and_survives_a_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ran: list[str] = []

    async def fake_run_job(j: worker.Job, **kwargs: Any) -> int:
        if j.name == "broken":
            raise RuntimeError("boom")
        ran.append(j.name)
        return 0

    monkeypatch.setattr(worker, "run_job", fake_run_job)
    await worker.tick((job("broken"), job("fine")))
    assert ran == ["fine"]
    assert "broken" in caplog.text


def test_the_job_list_is_empty_in_m1() -> None:
    assert worker.JOBS == ()


async def test_run_stops_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "TICK_SECONDS", 0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    await asyncio.sleep(0.03)
    stop.set()
    await asyncio.wait_for(task, timeout=1)
