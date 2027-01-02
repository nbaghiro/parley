"""Workflows when things go wrong (`.docs/testing-plan.md` section 3.4), on the time-skipping
test server with the real activities: a worker stopped mid-activity, an activity retried after a
partial write or given up on after its retries, a signal that arrives while an activity runs,
pause and resume across a timer, Temporal unreachable when the API signals, rows deleted under
a running workflow, and the state each looping workflow carries across continue-as-new.

What each test holds to is that a write happens once: one person row per person found, one
search of People Data Labs per round with its credits on the ledger once, one draft per step,
one email per send. A signal Temporal couldn't take is dropped after three tries, as
`app.signals` documents, and the change still reaches the workflow through its own re-read of
Postgres or through reconcile."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, NoReturn
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from temporalio.client import (
    Client,
    Interceptor,
    OutboundInterceptor,
    SignalWorkflowInput,
    StartWorkflowInput,
    WorkflowExecutionStatus,
    WorkflowHandle,
)
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode

from app import candidates, mail, morning, replies, searches, sending, signals
from app.activities import ACTIVITIES, common
from app.activities import candidate as candidate_acts
from app.activities.candidate import CHECK_IN_INSTRUCTIONS
from app.activity import RUN_FINISHED
from app.agents import scorer, work
from app.agents.roles import PLANNER
from app.cards import person as person_card
from app.cards.base import Ref
from app.checks import PAUSE_RETRY
from app.providers.fake_outreach import FakeGmail
from app.providers.fake_people import FakePeople
from app.reconcile import reconcile
from app.routes import settings as settings_routes
from app.shapes import QuietHours
from app.tables import Activity, Candidate, Connection, Decision, Message, Person, Search, User
from app.temporal import Bounded, TemporalClient, build_worker
from app.workflows import shared
from app.workflows.base import AFTER_FAILURE
from app.workflows.search import PUT_BACKS
from app.workflows.shared import AskIn, MailboxInput, NextStepIn, SearchInput, Timing
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually, run_tool, sign_in
from tests.workflows.conftest import (
    DAY,
    GRACE,
    POLL,
    Flow,
    approve_draft,
    approved,
    arrive,
    contacted,
    contacted_with_mailbox,
    fetch,
    fetch_all,
    message,
    next_step,
    one_open,
    ready,
    reply,
    resting,
    rounds,
    run_day,
    search_wf,
    sent_to,
    stage_of,
    start,
    status_of,
    waiting_on,
)

# Attempts an agent activity gets (`AGENT_RETRY`), and long enough for its first retry.
ATTEMPTS = 5
RETRY = timedelta(seconds=10)
RUNNING = WorkflowExecutionStatus.RUNNING
ENDED = (WorkflowExecutionStatus.TERMINATED, WorkflowExecutionStatus.COMPLETED)


class Gate:
    """Holds a patched call at its first use until the test lets it go (or never), so a test
    can act while an activity is part way through."""

    def __init__(self) -> None:
        self.reached = asyncio.Event()
        self.opened = asyncio.Event()
        self.calls = 0

    def around[**P, R](self, real: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        async def held(*args: P.args, **kwargs: P.kwargs) -> R:
            self.calls += 1
            if self.calls == 1:
                self.reached.set()
                await self.opened.wait()
            return await real(*args, **kwargs)

        return held


def count_calls[**P, R](
    real: Callable[P, Awaitable[R]], calls: list[int]
) -> Callable[P, Awaitable[R]]:
    async def counted(*args: P.args, **kwargs: P.kwargs) -> R:
        calls.append(1)
        return await real(*args, **kwargs)

    return counted


def fails_first[**P, R](
    real: Callable[P, Awaitable[R]], times: int, error: str, calls: list[int]
) -> Callable[P, Awaitable[R]]:
    """`real`, raising `error` on each of its first `times` calls."""

    async def failing(*args: P.args, **kwargs: P.kwargs) -> R:
        calls.append(1)
        if len(calls) <= times:
            raise RuntimeError(error)
        return await real(*args, **kwargs)

    return failing


async def gave_up(flow: Flow, workflow_id: str, calls: list[int]) -> None:
    """Let an agent activity's retries run out, then wait until the workflow has started the
    wait that follows, so the next skip ends it."""
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n >= ATTEMPTS)
    await flow.settle(workflow_id)


def gave_up_at_error(caplog: pytest.LogCaptureFixture, workflow: str) -> bool:
    """Whether the workflow logged an activity that gave up at error, the level Sentry takes."""
    return any(
        r.levelno == logging.ERROR and r.getMessage().startswith(f"{workflow} ")
        for r in caplog.records
        if r.name.startswith("temporalio.workflow")
    )


async def skip_until[T](
    flow: Flow, read: Callable[[], Awaitable[T]], ok: Callable[[T], bool], step: timedelta
) -> T:
    """Let workflow time pass a step at a time until `ok` holds, at most ten steps. A step the
    workflow records (`next_step`) comes just before the timer it starts, so one skip right
    after it can land before that timer exists."""
    for _ in range(10):
        await flow.skip(step)
        try:
            return await eventually(read, ok, seconds=1)
        except AssertionError:
            continue
    return await eventually(read, ok)


async def ledger_credits(search: Search) -> int:
    rows = await fetch_all(
        select(Activity.data).where(Activity.search_id == search.id, Activity.verb == RUN_FINISHED)
    )
    return sum(credits for d in rows if isinstance(credits := d.get("credits"), int))


async def people_count() -> int:
    return int(await fetch(select(func.count()).select_from(Person)) or 0)


async def test_a_worker_stopped_mid_round_leaves_the_next_one_to_finish_it_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    searched: list[int] = []
    monkeypatch.setattr(FakePeople, "search", count_calls(FakePeople.search, searched))
    gate = Gate()
    monkeypatch.setattr(scorer, "score_all", gate.around(scorer.score_all))
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)

    # The Sourcer searched and added people (both steps committed), and is scoring them when
    # the worker stops. The score never finishes on this worker.
    await asyncio.wait_for(gate.reached.wait(), 15)
    added = await people_count()
    assert added > 0
    assert searched == [1]
    charged = await ledger_credits(setup.search)
    assert charged > 0
    await flow.restart()

    await flow.skip(RETRY)
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    assert posted[0].key == f"round:{setup.search.id}:0"
    # The new worker scored who the first had added, without searching or paying again.
    assert searched == [1]
    assert await people_count() == added
    assert await ledger_credits(setup.search) == charged
    unscored = await fetch(
        select(func.count())
        .select_from(Candidate)
        .where(
            Candidate.search_id == setup.search.id,
            func.jsonb_array_length(Candidate.verdicts) == 0,
        )
    )
    assert unscored == 0
    asked = await fetch_all(
        select(Decision.candidate_id).where(
            Decision.search_id == setup.search.id, Decision.kind == "person"
        )
    )
    assert asked
    assert len(asked) == len(set(asked))


async def test_a_worker_asked_to_stop_lets_the_running_round_finish(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deploy stops the worker with SIGTERM, and it gives what it's running time to finish
    (`SHUTDOWN_GRACE`) rather than cancelling it."""
    await flow.stop()
    flow.worker = build_worker(flow.env.client, flow.queue)
    flow.running = asyncio.create_task(flow.worker.run())
    gate = Gate()
    monkeypatch.setattr(scorer, "score_all", gate.around(scorer.score_all))
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await asyncio.wait_for(gate.reached.wait(), 15)

    stopping = asyncio.create_task(flow.worker.shutdown())
    # The shutdown has begun, and it waits for the held round however long that takes.
    await asyncio.sleep(0)
    assert flow.worker.is_running
    assert not stopping.done()
    gate.opened.set()
    await asyncio.wait_for(stopping, 30)
    await flow.running
    posted = await rounds(setup.search)
    assert [t.key for t in posted] == [f"round:{setup.search.id}:0"]
    assert gate.calls == 1
    await flow.restart()


async def test_a_round_retried_after_a_partial_write_searches_and_charges_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    searched: list[int] = []
    monkeypatch.setattr(FakePeople, "search", count_calls(FakePeople.search, searched))
    posts: list[int] = []
    gone = "The database went away before the round's update was posted."
    monkeypatch.setattr(work, "post_round", fails_first(work.post_round, 1, gone, posts))
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: asyncio.sleep(0, len(posts)), lambda n: n == 1)
    assert await rounds(setup.search) == []
    added = await people_count()
    charged = await ledger_credits(setup.search)
    assert added > 0
    assert charged > 0

    await flow.skip(RETRY)
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    assert len(posts) == 2
    assert searched == [1]
    assert await people_count() == added
    assert await ledger_credits(setup.search) == charged
    # The update counts everyone the round proposed, including those the first attempt did.
    asked = await fetch_all(
        select(Decision).where(Decision.search_id == setup.search.id, Decision.kind == "person")
    )
    assert asked
    assert f"{len(asked)} " in posted[0].body
    assert "above your line" in posted[0].body
    assert len({d.candidate_id for d in asked}) == len(asked)


async def test_a_draft_retried_after_it_committed_is_written_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = work.write_step
    calls = {"n": 0}

    def lost_after_commit[**P, R](real: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            calls["n"] += 1
            drafted = await real(*args, **kwargs)
            if calls["n"] == 1:
                raise RuntimeError("The worker died after the draft was committed.")
            return drafted

        return wrapper

    monkeypatch.setattr(work, "write_step", lost_after_commit(real))
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await eventually(lambda: asyncio.sleep(0, calls["n"]), lambda n: n == 1)
    await flow.skip(RETRY)
    # The retry finds the draft and the workflow asks about it, with no wait for a failed
    # draft in between.
    step = await waiting_on(c, "wait_you")
    asked = await one_open(c, "message")
    assert step["decision_id"] == str(asked.id)
    assert calls["n"] == 2
    drafts = await fetch_all(select(Message.id).where(Message.candidate_id == c.id))
    assert len(drafts) == 1


async def test_a_send_gmail_never_confirmed_is_settled_first_after_the_activity_gives_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-timeout", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, gave_up_at_error(caplog, "candidate")), bool)
    # The first attempt sent; every retry only looked in Sent.
    assert FakeGmail.attempts == ["maya@lumenpay.example"]
    assert await status_of(c, "step:0") == "sending"

    # After the wait that follows a failure, the workflow settles the unconfirmed send before
    # anything else. Sent missed it twice, minutes apart, so the recruiter is asked to check.
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "failed")
    asked = await one_open(c, "message")
    intro = await fetch(select(Message).where(Message.candidate_id == c.id))
    assert intro is not None
    assert asked.message_id == intro.id
    assert FakeGmail.attempts == ["maya@lumenpay.example"]
    failed = await fetch(select(Activity.data).where(Activity.verb == "message.failed"))
    assert failed is not None
    assert failed["reason"] == sending.NOT_FOUND
    # Each look is timed by its own attempt, not the first one's.
    looked = await fetch(select(Activity.data).where(Activity.verb == sending.NOT_IN_SENT))
    assert looked is not None
    assert intro.due_at is not None
    assert datetime.fromisoformat(str(looked["at"])) > intro.due_at


async def test_a_round_that_keeps_failing_is_tried_again_after_a_wait(
    session: AsyncSession,
    flow: Flow,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        work,
        "source_round",
        fails_first(work.source_round, ATTEMPTS, "The sourcing round crashed.", calls),
    )
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n == ATTEMPTS)
    assert await rounds(setup.search) == []
    await eventually(lambda: asyncio.sleep(0, gave_up_at_error(caplog, "search")), bool)
    await flow.skip(AFTER_FAILURE)
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    # The failed attempts never finished a round, so the first to finish is round 0.
    assert posted[0].key == f"round:{setup.search.id}:0"


async def test_find_more_whose_round_gave_up_is_asked_again_after_a_wait(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    calls: list[int] = []
    monkeypatch.setattr(
        work,
        "source_round",
        fails_first(work.source_round, ATTEMPTS, "The sourcing round crashed.", calls),
    )
    signals.queue(session, search_wf(setup.search), "find_more")
    await flow.send(session)
    await gave_up(flow, search_wf(setup.search), calls)
    # The next round isn't due for a day, so only the find_more still asks for one.
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n == ATTEMPTS + 1)
    await flow.settle(search_wf(setup.search))
    await flow.keep("search-find-more-gave-up", search_wf(setup.search))


async def test_a_rescore_that_gave_up_is_tried_again_after_a_wait(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    calls: list[int] = []
    monkeypatch.setattr(
        candidates,
        "rescore",
        fails_first(candidates.rescore, ATTEMPTS, "The database went away.", calls),
    )
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.edit_section(session, search, "line", 40, by="you")
    await flow.send(session)
    await gave_up(flow, search_wf(setup.search), calls)
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n == ATTEMPTS + 1)
    await flow.settle(search_wf(setup.search))
    await flow.keep("search-rescore-gave-up", search_wf(setup.search))


async def test_a_rescore_that_keeps_giving_up_is_dropped_so_sourcing_goes_on(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    calls: list[int] = []
    down = fails_first(candidates.rescore, 1000, "The database went away.", calls)
    monkeypatch.setattr(candidates, "rescore", down)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.edit_section(session, search, "line", 40, by="you")
    await flow.send(session)
    # Asked once, then put back `PUT_BACKS` times, each after the wait that follows a failure.
    gave_up_every_time = (PUT_BACKS + 1) * ATTEMPTS
    await skip_until(
        flow, lambda: asyncio.sleep(0, len(calls)), lambda n: n == gave_up_every_time, AFTER_FAILURE
    )
    # Dropped after that, so the next wait ends with no rescore.
    await flow.settle(search_wf(setup.search))
    await flow.skip(AFTER_FAILURE * 2)
    await flow.settle(search_wf(setup.search))
    assert len(calls) == gave_up_every_time
    signals.queue(session, search_wf(setup.search), "find_more")
    await flow.send(session)
    # The round runs. The people now at the line were never proposed, so after it the rescore
    # is tried again, as for people Autopilot kept back.
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 2)


async def test_a_failing_rescore_for_people_kept_back_doesnt_stop_sourcing(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot", target=2)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    calls: list[int] = []
    down = fails_first(candidates.rescore, 1000, "The database went away.", calls)
    monkeypatch.setattr(candidates, "rescore", down)
    sourced: list[int] = []
    monkeypatch.setattr(work, "source_round", count_calls(work.source_round, sourced))
    # Skipping someone in outreach leaves room for the people Autopilot kept back, so every turn
    # starts with a rescore, and that rescore keeps failing.
    first = await fetch(
        select(Candidate).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "approved"
        )
    )
    assert first is not None
    c = await session.get(Candidate, first.id)
    p = await session.get(Person, first.person_id)
    search = await session.get(Search, setup.search.id)
    assert c is not None
    assert p is not None
    assert search is not None
    await candidates.decide(session, search, [(c, p)], "skip", actor="you", why="Not now")
    await flow.send(session)
    tries = (PUT_BACKS + 1) * ATTEMPTS
    await skip_until(
        flow, lambda: asyncio.sleep(0, len(calls)), lambda n: n >= tries, AFTER_FAILURE
    )
    # Find more still runs a round once the rescore has given up that many times.
    signals.queue(session, search_wf(setup.search), "find_more")
    await flow.send(session)
    await skip_until(flow, lambda: asyncio.sleep(0, len(sourced)), lambda n: n >= 1, AFTER_FAILURE)
    await flow.settle(search_wf(setup.search))
    await flow.keep("search-kept-back-rescore-held", search_wf(setup.search))


async def test_a_mailbox_sync_that_keeps_failing_is_tried_again_after_a_wait(
    session: AsyncSession,
    flow: Flow,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup, c = await contacted_with_mailbox(session, flow, make_user)
    calls: list[int] = []
    monkeypatch.setattr(
        mail, "sync", fails_first(mail.sync, ATTEMPTS, "The mailbox sync crashed.", calls)
    )
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await flow.skip(POLL)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n >= ATTEMPTS)
    assert await stage_of(c) == "contacted"
    await eventually(lambda: asyncio.sleep(0, gave_up_at_error(caplog, "mailbox")), bool)
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: stage_of(c), lambda s: s == "declined")
    assert setup.connection is not None
    mailbox = signals.mailbox_workflow(setup.connection.id)
    assert await flow.status(mailbox) == WorkflowExecutionStatus.RUNNING


async def test_a_check_in_whose_draft_failed_is_still_written_as_a_check_in(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check-in is recorded and the stage moves before the Writer runs. When every attempt
    at the draft fails, the next turn drafts the step through the ordinary path, and it still
    has to be written as the check-in the person agreed to."""

    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await skip_until(flow, lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent", GRACE)
    await waiting_on(c, "check_in")

    real = work.write_step
    asked: list[str] = []

    def writer_down_five_times[**P, R](
        real: Callable[P, Awaitable[R]],
    ) -> Callable[P, Awaitable[R]]:
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            asked.append(str(kwargs.get("instructions", "")))
            if len(asked) <= ATTEMPTS:
                raise RuntimeError("The model is down.")
            return await real(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(work, "write_step", writer_down_five_times(real))
    await flow.skip(91 * DAY)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, len(asked)), lambda n: n >= ATTEMPTS)
    await skip_until(
        flow, lambda: status_of(c, "step:1"), lambda s: s in ("approved", "sent"), AFTER_FAILURE
    )
    # The first draft that worked came after the check-in activity gave up.
    assert len(asked) == ATTEMPTS + 1
    assert asked[-1] == CHECK_IN_INSTRUCTIONS


async def test_a_day_job_that_fails_doesnt_stop_the_others(
    session: AsyncSession,
    flow: Flow,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def model_down(*args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("The model is down.")

    monkeypatch.setattr(morning, "write", model_down)
    setup = await outreach.ready(session, make_user)
    assert await run_day(flow, setup.user) == ["brief"]
    assert gave_up_at_error(caplog, "day")
    # The digest still went, once.
    assert len([s for s in FakeGmail.sent if "avery@example.com" in s.to]) == 1
    assert await fetch(select(func.count()).where(Activity.verb == "brief.sent")) == 0


async def test_a_pause_sent_while_the_draft_is_written_holds_the_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = Gate()
    monkeypatch.setattr(work, "write_step", gate.around(work.write_step))
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await asyncio.wait_for(gate.reached.wait(), 15)

    await person_card.pause(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    gate.opened.set()
    step = await eventually(
        lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused"
    )
    assert step is not None
    assert step["kind"] == "none"
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "approved"

    await person_card.resume(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    # Its grace period ran while paused, so it goes at once.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_an_ask_that_finds_nothing_to_ask_waits_instead_of_looping(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Gmail rejects the intro, and the message changes under the ask so there's no decision to
    wait on: the workflow waits for a signal or the re-read rather than looking again at once,
    and approving it again still ends the wait straight away."""

    @activity.defn(name="candidate.ask")
    async def nothing_to_ask(inp: AskIn) -> str | None:
        return None

    await flow.restart([a for a in ACTIVITIES if a is not candidate_acts.ask] + [nothing_to_ask])
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup, email="rejected@lumenpay.example")
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "failed")
    assert await resting(flow, c) == Timing().recheck

    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    failed = select(func.count()).where(
        Activity.candidate_id == c.id, Activity.verb == "message.failed"
    )
    await eventually(lambda: fetch(failed), lambda n: n == 2)
    await resting(flow, c)
    await flow.keep("candidate-nothing-to-ask", signals.candidate_workflow(c.id))


async def test_an_approval_sent_while_the_workflow_is_busy_isnt_missed(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Review everything: the recruiter approves the intro while the workflow is still
    recording that it waits for them. The `decided` signal is kept, so the wait that follows
    ends at once instead of at the next re-read hours later."""
    gate = Gate()

    @activity.defn(name="set_next_step")
    async def held(inp: NextStepIn) -> None:
        waiting = inp.next_step is not None and inp.next_step.kind == "wait_you"
        if waiting and not gate.reached.is_set():
            gate.reached.set()
            await gate.opened.wait()
        await common.set_next_step(inp)

    await flow.restart([a for a in ACTIVITIES if a is not common.set_next_step] + [held])
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await asyncio.wait_for(gate.reached.wait(), 15)
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    gate.opened.set()
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_find_more_sent_during_a_round_runs_another_round_after_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = Gate()
    monkeypatch.setattr(work, "source_round", gate.around(work.source_round))
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await asyncio.wait_for(gate.reached.wait(), 15)
    signals.queue(session, search_wf(setup.search), "find_more")
    await flow.send(session)
    gate.opened.set()
    await eventually(lambda: asyncio.sleep(0, gate.calls), lambda n: n == 2)
    keys = [t.key for t in await rounds(setup.search)]
    assert keys[0] == f"round:{setup.search.id}:0"


async def test_pausing_while_a_follow_up_waits_for_its_day_holds_it_past_that_day(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    await person_card.pause(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    await flow.skip(5 * DAY)
    assert await message(c, "step:1") is None

    await person_card.resume(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    # The day has passed, so the follow-up is drafted at once and goes after the grace period.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2


async def test_pausing_everything_holds_a_send_until_resumed(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Pausing the whole account sends the workflows no signal. The send activity finds the
    pause when the grace period ends and holds the message for a while (`PAUSE_RETRY`, which
    becomes the message's due time), and the next step says Paused rather than that time.
    Resuming sends it at once, since its grace period already ran, and once only.

    Each skip goes exactly as far as the timer the workflow has settled on, so it never lands
    while a workflow task is open or before the timer it's meant to end."""

    def ahead(step: dict[str, Any] | None, now: datetime) -> timedelta:
        return datetime.fromisoformat(step["at"]) - now if step and step["at"] else timedelta(0)

    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    workflow_id = signals.candidate_workflow(c.id)
    # The intro is due as it's approved; the step to wait for is the grace period after that.
    grace = await eventually(
        lambda: next_step(c),
        lambda s: s is not None and s["kind"] == "send" and ahead(s, datetime.now(UTC)) > GRACE / 2,
    )
    assert grace is not None
    user = await session.get(User, setup.user.id)
    assert user is not None
    await settings_routes.pause_everything(user, session)
    await flow.send(session)
    # The grace period ends and the send is held.
    await flow.settle(workflow_id)
    await flow.skip(ahead(grace, await flow.env.get_current_time()))
    await eventually(
        lambda: next_step(c),
        lambda s: s is not None and s["kind"] == "none" and s["label"] == "Paused",
    )
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "approved"
    held_until: datetime | None = await fetch(
        select(Message.due_at).where(Message.candidate_id == c.id, Message.key == "step:0")
    )
    assert held_until is not None
    assert held_until - await flow.env.get_current_time() <= PAUSE_RETRY

    await session.refresh(user)
    await settings_routes.resume_everything(user, session)
    await flow.send(session)
    # No time passes: the send goes on the resume, with no second grace period.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await flow.settle(workflow_id)
    assert sent_to("maya@") == 1
    await flow.skip(PAUSE_RETRY + GRACE)
    assert sent_to("maya@") == 1


class Unreachable(Interceptor):
    """Temporal refusing every start and signal as if it couldn't be reached, keeping each try."""

    def __init__(self) -> None:
        self.tries: list[str] = []

    def intercept_client(self, next: OutboundInterceptor) -> OutboundInterceptor:
        return Refusing(next, self.tries)


class Refusing(OutboundInterceptor):
    def __init__(self, next: OutboundInterceptor, tries: list[str]) -> None:
        super().__init__(next)
        self.tries = tries

    async def start_workflow(self, input: StartWorkflowInput) -> WorkflowHandle[Any, Any]:
        self.tries.append(input.workflow)
        raise RPCError("Temporal can't be reached", RPCStatusCode.UNAVAILABLE, b"")

    async def signal_workflow(self, input: SignalWorkflowInput) -> None:
        self.tries.append(input.signal)
        raise RPCError("Temporal can't be reached", RPCStatusCode.UNAVAILABLE, b"")


async def test_a_signal_temporal_couldnt_take_is_dropped_and_the_change_still_happens(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The request commits and answers as usual. The client tries each signal three times,
    then logs and drops it (`app.signals.deliver`): it isn't queued for later. What brings
    the change through is the workflows' own re-read of Postgres (`RECHECK`) for a waiting
    workflow, and reconcile (`app.reconcile`) for a start."""
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    await waiting_on(c, "wait_you")

    down = Unreachable()
    config = flow.env.client.config()
    config["interceptors"] = [down]
    signals.use_client(
        TemporalClient(Client(**config), task_queue=flow.queue, times=Timing(), schedules=False)
    )
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    later = await outreach.candidate(
        session, setup, name="Jun Park", email="jun@example.com", stage="new"
    )
    person = await outreach.person_of(session, later)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await candidates.decide(session, search, [(later, person)], "approve", actor="you", why="Test")
    await flow.send(session)
    # Each signal and the start were tried three times, and none raised into the request.
    assert {"decided", "CandidateWorkflow"} <= set(down.tries)
    assert all(down.tries.count(name) == 3 for name in down.tries)
    assert await status_of(c, "step:0") == "approved"
    assert not await started(flow, signals.candidate_workflow(later.id))

    # Temporal is back. Nothing resends the approval: the waiting workflow finds it when it
    # looks again, and sends after the grace period.
    signals.use_client(flow.client)
    await flow.skip(Timing().recheck)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    # Reconcile starts the workflow whose start was dropped.
    assert await reconcile() >= 2
    await eventually(
        lambda: flow.status(signals.candidate_workflow(later.id)),
        lambda s: s == WorkflowExecutionStatus.RUNNING,
    )


async def started(flow: Flow, workflow_id: str) -> bool:
    try:
        await flow.status(workflow_id)
    except RPCError as e:
        if e.status == RPCStatusCode.NOT_FOUND:
            return False
        raise
    return True


class Unanswered(Interceptor):
    """Temporal up but not answering: every start and signal hangs, keeping each try."""

    def __init__(self) -> None:
        self.tries: list[str] = []

    def intercept_client(self, next: OutboundInterceptor) -> OutboundInterceptor:
        return Hanging(next, self.tries)


class Hanging(OutboundInterceptor):
    def __init__(self, next: OutboundInterceptor, tries: list[str]) -> None:
        super().__init__(next)
        self.tries = tries

    async def start_workflow(self, input: StartWorkflowInput) -> WorkflowHandle[Any, Any]:
        self.tries.append(input.workflow)
        await asyncio.sleep(60)
        raise AssertionError("the deadline should have ended this")

    async def signal_workflow(self, input: SignalWorkflowInput) -> None:
        self.tries.append(input.signal)
        await asyncio.sleep(60)


async def test_a_pause_temporal_doesnt_answer_returns_at_once_and_still_holds_the_search(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """The API waits on its sends only until the request's deadline (`app.temporal.Bounded`),
    so Pause answers straight away while Temporal hangs. The search workflow never got `pause`,
    and still stops sourcing: each turn reads the search's status from Postgres first."""
    setup = await ready(session, make_user)
    sign_in(client, setup.user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)

    hung = Unanswered()
    config = flow.env.client.config()
    config["interceptors"] = [hung]
    slow = TemporalClient(Client(**config), task_queue=flow.queue, times=Timing(), schedules=False)
    bounded = Bounded(slow, timedelta(seconds=0.5))
    signals.use_client(bounded)
    began = asyncio.get_running_loop().time()
    r = await client.post(f"/api/searches/{setup.search.id}/pause")
    assert r.status_code == 200, r.text
    assert asyncio.get_running_loop().time() - began < 5
    assert hung.tries == ["pause"]

    # The hanging send is still going in the background; stopping gives up on it.
    await bounded.drain(timedelta(0))
    signals.use_client(flow.client)
    before = await people_count()
    await flow.skip(3 * DAY)
    assert await people_count() == before


async def test_a_candidate_deleted_mid_sequence_ends_its_workflow(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    row = await session.get(Candidate, c.id)
    assert row is not None
    await session.delete(row)
    await session.commit()
    await skip_until(
        flow,
        lambda: flow.status(signals.candidate_workflow(c.id)),
        lambda s: s == WorkflowExecutionStatus.COMPLETED,
        GRACE,
    )
    assert sent_to("maya@") == 0


async def test_a_search_deleted_while_it_waits_ends_its_workflow(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    row = await session.get(Search, setup.search.id)
    assert row is not None
    await session.delete(row)
    await session.commit()
    await flow.skip(DAY + timedelta(minutes=1))
    await flow.finished(search_wf(setup.search))


async def test_a_mailbox_whose_connection_is_gone_stops_watching(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, _ = await contacted_with_mailbox(session, flow, make_user)
    assert setup.connection is not None
    row = await session.get(Connection, setup.connection.id)
    assert row is not None
    await session.delete(row)
    await session.commit()
    await flow.skip(POLL)
    await flow.finished(signals.mailbox_workflow(setup.connection.id))


async def test_deleting_the_account_ends_every_workflow_it_had(
    session: AsyncSession,
    flow: Flow,
    make_user: MakeUser,
    client: AsyncClient,
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot")
    assert setup.connection is not None
    mailbox = signals.mailbox_workflow(setup.connection.id)
    signals.start_mailbox(session, setup.connection.id)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    people = await fetch_all(
        select(Candidate.id).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "approved"
        )
    )
    assert people
    running = [search_wf(setup.search), mailbox, *(signals.candidate_workflow(i) for i in people)]
    for workflow_id in running:
        await eventually(partial(flow.status, workflow_id), lambda s: s == RUNNING)

    sign_in(client, setup.user)
    r = await client.delete("/api/me")
    assert r.status_code == 204, r.text
    for workflow_id in running:
        # Terminated, or ended on its own when it found its row gone before the terminate
        # arrived: either way it's over.
        await eventually(partial(flow.status, workflow_id), lambda s: s in ENDED)
    assert FakeGmail.sent == []


#
# Each looping workflow continues as new after `MAX_ITERATIONS` turns (or when Temporal
# suggests it), carrying its state in its input. With the limit at one, every turn starts a new
# run, so anything the input fails to carry is lost at once. The latest run of each is recorded
# for the replay test (only the latest: the earlier ones end where a limit of one ended them).


@pytest.fixture
def one_turn_per_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shared, "MAX_ITERATIONS", 1)


async def runs(flow: Flow, workflow_id: str) -> int:
    """How many runs the workflow has had, by walking back from the latest."""
    n, run_id = 0, None
    while True:
        history = await flow.env.client.get_workflow_handle(
            workflow_id, run_id=run_id
        ).fetch_history()
        n += 1
        run_id = history.events[
            0
        ].workflow_execution_started_event_attributes.continued_execution_run_id
        if not run_id:
            return n


async def latest_input[T](flow: Flow, workflow_id: str, kind: type[T]) -> T:
    history = await flow.handle(workflow_id).fetch_history()
    payloads = history.events[0].workflow_execution_started_event_attributes.input.payloads
    [value] = pydantic_data_converter.payload_converter.from_payloads(list(payloads), [kind])
    assert isinstance(value, kind)
    return value


async def test_send_now_survives_continue_as_new(
    session: AsyncSession, flow: Flow, make_user: MakeUser, one_turn_per_run: None
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    await person_card.send_now(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    # Drafted, checked and sent across several runs, without waiting for its day or a grace
    # period: no time passes in this test after Send now.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2
    assert await runs(flow, signals.candidate_workflow(c.id)) > 3
    await flow.keep(
        "candidate-continued-after-send-now", signals.candidate_workflow(c.id), last=True
    )


async def test_a_held_send_survives_continue_as_new(
    session: AsyncSession, flow: Flow, make_user: MakeUser, one_turn_per_run: None
) -> None:
    """Quiet hours hold the intro; the run continues as new; ending quiet hours sends it at
    once, which needs the held message's id carried into the new run."""

    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    quiet = QuietHours(
        **{
            "from": (now - timedelta(hours=1)).strftime("%H:%M"),
            "to": (now + timedelta(hours=3)).strftime("%H:%M"),
            "tz": tz,
        }
    )
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await skip_until(
        flow,
        lambda: next_step(c),
        lambda s: (
            s is not None
            and s["at"] is not None
            and datetime.fromisoformat(s["at"]) > datetime.now(UTC) + timedelta(hours=2)
        ),
        GRACE,
    )
    before = await runs(flow, signals.candidate_workflow(c.id))

    user = await session.get(User, setup.user.id)
    assert user is not None
    user.rules = user.rules.model_copy(
        update={
            "quiet_hours": QuietHours.model_validate({"from": "00:00", "to": "00:00", "tz": tz})
        }
    )
    signals.queue(session, signals.candidate_workflow(c.id), "rules_changed")
    await flow.send(session)
    # Sent in a new run with no time passing: no second grace period, because the new run
    # knew which send was held.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert await runs(flow, signals.candidate_workflow(c.id)) > before
    await flow.keep(
        "candidate-continued-after-a-held-send", signals.candidate_workflow(c.id), last=True
    )


async def test_the_round_count_survives_continue_as_new(
    session: AsyncSession, flow: Flow, make_user: MakeUser, one_turn_per_run: None
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    # The next round's time is carried, so a new run doesn't source again before it.
    await flow.skip(timedelta(hours=1))
    carried = await latest_input(flow, search_wf(setup.search), SearchInput)
    assert carried.round == 1
    assert carried.next_round_at is not None

    signals.queue(session, search_wf(setup.search), "find_more")
    await flow.send(session)
    await eventually(lambda: round_keys(setup.search), lambda k: len(k) == 2)
    assert await round_keys(setup.search) == [f"round:{setup.search.id}:{n}" for n in (0, 1)]
    assert await runs(flow, search_wf(setup.search)) > 2
    await flow.keep("search-continued", search_wf(setup.search), last=True)


async def round_keys(search: Search) -> list[str]:
    """The rounds the Sourcer ran, from their ledger rows."""
    rows = await fetch_all(
        select(Activity.data).where(
            Activity.search_id == search.id,
            Activity.verb == RUN_FINISHED,
            Activity.data.has_key("round"),
        )
    )
    return sorted({key for d in rows if isinstance(key := d["round"], str)})


async def test_the_mailbox_history_id_survives_continue_as_new(
    session: AsyncSession, flow: Flow, make_user: MakeUser, one_turn_per_run: None
) -> None:
    setup, c = await contacted_with_mailbox(session, flow, make_user)
    assert setup.connection is not None
    mailbox = signals.mailbox_workflow(setup.connection.id)
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await skip_until(flow, lambda: stage_of(c), lambda s: s == "declined", POLL)
    await flow.skip(POLL)
    carried = await latest_input(flow, mailbox, MailboxInput)
    assert carried.history_id is not None
    assert await runs(flow, mailbox) > 1
    replies = await fetch(
        select(func.count()).select_from(Message).where(Message.direction == "in")
    )
    assert replies == 1
    await flow.keep("mailbox-continued", mailbox, last=True)


async def test_a_reply_whose_signal_was_lost_is_read_after_reconcile(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The process stopped between recording a reply and signalling the workflow, which is
    waiting days for the next step. Reconcile signals it, and the opt-out is read."""
    _, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    row = await replies.record_reply(
        session, candidate=fresh, person=person, channel="email", body="Please remove me."
    )
    await session.commit()
    signals.discard(session)
    await session.execute(
        update(Message)
        .where(Message.id == row.id)
        .values(created_at=func.now() - timedelta(minutes=10))
    )
    await session.commit()

    await reconcile()

    intent = await eventually(
        lambda: fetch(select(Message.intent).where(Message.id == row.id)),
        lambda found: found is not None,
    )
    assert intent == "opt_out"
    gone = await fetch(select(Person.do_not_contact).where(Person.id == person.id))
    assert gone == "opted_out"


async def test_find_more_whose_signal_was_lost_still_runs_one_round(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Temporal couldn't take the Find more signal, so it was dropped, and the next round isn't
    due for a day. The request is kept with the search (its `search.find_more` row, written in
    the same transaction), so reconcile wakes the workflow and the round runs once."""
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    await flow.settle(search_wf(setup.search))
    calls: list[int] = []
    monkeypatch.setattr(work, "source_round", count_calls(work.source_round, calls))

    _, _, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_more",
        {"search_id": str(setup.search.id), "hints": []},
        role=PLANNER,
    )
    assert not failed
    await session.commit()
    signals.discard(session)

    await reconcile()
    await eventually(lambda: asyncio.sleep(0, len(calls)), lambda n: n == 1)
    await flow.settle(search_wf(setup.search))
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 2)

    # Answered: another pass, or a late copy of the signal, doesn't run a second round.
    await reconcile()
    await flow.settle(search_wf(setup.search))
    assert len(calls) == 1
