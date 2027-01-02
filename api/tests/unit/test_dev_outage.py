"""The dev Temporal outage (`PUT /api/dev/temporal`), in front of the API's bounded client. No
database: `user:{id}:...` workflow ids name their recruiter, and the one query the route makes
(the recruiter's Gmail connections) answers that there are none."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from app import signals, temporal
from app.routes import dev
from app.tables import User
from app.temporal import Bounded


class _NoConnections:
    async def scalars(self, _: object) -> list[uuid.UUID]:
        return []


def _sessionmaker() -> Callable[[], AbstractAsyncContextManager[_NoConnections]]:
    @asynccontextmanager
    async def session() -> AsyncIterator[_NoConnections]:
        yield _NoConnections()

    return session


class _Told(signals.RecordingClient):
    """Records what reaches Temporal, and says when a signal with a given name has."""

    def __init__(self) -> None:
        super().__init__()
        self.arrived: dict[str, asyncio.Event] = {}

    async def send(self, signal: signals.Signal) -> None:
        await super().send(signal)
        self.arrived.setdefault(signal.name, asyncio.Event()).set()

    async def wait_for(self, name: str, seconds: float) -> None:
        await asyncio.wait_for(self.arrived.setdefault(name, asyncio.Event()).wait(), seconds)


def _as(user_id: uuid.UUID) -> User:
    return cast(User, SimpleNamespace(id=user_id))


async def test_setting_reachable_again_frees_the_slots_a_slow_outage_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Account A's slow outage hangs 20 of its sends, enough to fill every slot when one
    account may use them all. Setting A reachable ends those hangs at once, so account B's
    signal goes straight away rather than about 30 s later, and A's backlog clears."""
    monkeypatch.setattr(temporal, "USER_SENDS", temporal.PARALLEL_SENDS)
    monkeypatch.setattr(dev, "get_sessionmaker", _sessionmaker)
    a, b = uuid.uuid4(), uuid.uuid4()
    told = _Told()
    bounded = Bounded(told, timedelta(seconds=0.01))
    before = signals.client()
    signals.use_client(bounded)
    try:
        await dev.dev_temporal(dev.TemporalReach(reachable=False, slow=True), _as(a))
        session = cast(Any, SimpleNamespace(info={}))
        workflows = [f"user:{a}:w{n}" for n in range(20)]
        for workflow_id in workflows:
            signals.queue(session, workflow_id, "stop")
        await signals.deliver(session)
        await asyncio.sleep(0.05)
        assert bounded.pending

        answer = await dev.dev_temporal(dev.TemporalReach(reachable=True), _as(a))
        other = cast(Any, SimpleNamespace(info={}))
        signals.queue(other, signals.day_workflow(b), "wake")
        await signals.deliver(other)

        await told.wait_for("wake", 1)
        started = asyncio.get_running_loop().time()
        await bounded.drain(timedelta(seconds=5))
        assert asyncio.get_running_loop().time() - started < 1
        # Those hanging when A was set reachable were refused; the ones behind them went.
        assert len(answer.refused) + len(told.named("stop")) == len(workflows)
    finally:
        await dev.dev_temporal(dev.TemporalReach(reachable=True), _as(a))
        signals.use_client(before)
        await bounded.drain(timedelta(0))
