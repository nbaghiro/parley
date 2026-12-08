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
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode

from app import candidates, signals
from app.activities import ACTIVITIES, common
from app.activity import RUN_FINISHED
from app.agents import scorer, work
from app.cards import person as person_card
from app.cards.base import Ref
from app.providers.fake_outreach import FakeGmail
from app.providers.fake_people import FakePeople
from app.reconcile import reconcile
from app.tables import Activity, Candidate, Connection, Decision, Message, Person, Search, User
from app.temporal import TemporalClient
from app.workflows.base import AFTER_FAILURE
from app.workflows.shared import MailboxInput, NextStepIn, SearchInput, Timing
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in
from tests.workflows.conftest import GRACE, Flow, eventually, fetch, fetch_all
from tests.workflows.test_candidate import (
    DAY,
    approve_draft,
    approved,
    contacted,
    message,
    next_step,
    one_open,
    reply,
    sent_to,
    status_of,
    waiting_on,
)
from tests.workflows.test_day import run_day
from tests.workflows.test_mailbox import POLL, arrive
from tests.workflows.test_mailbox import contacted as mailbox_contacted
from tests.workflows.test_mailbox import stage_of as candidate_stage
from tests.workflows.test_search import ready, rounds, start, wf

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
    return sum(int(d.get("credits") or 0) for d in rows)


async def people_count() -> int:
    return int(await fetch(select(func.count()).select_from(Person)) or 0)


# --- a worker stopped mid-activity -----------------------------------------------------------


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
    assert added > 0 and searched == [1]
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
    assert asked and len(asked) == len(set(asked))


# --- an activity retried after a partial write -----------------------------------------------


async def test_a_round_retried_after_a_partial_write_searches_and_charges_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    searched: list[int] = []
    monkeypatch.setattr(FakePeople, "search", count_calls(FakePeople.search, searched))
    real_post = work.post_round
    posts = {"n": 0}

    async def fails_once(*args: Any, **kwargs: Any) -> Any:
        posts["n"] += 1
        if posts["n"] == 1:
            raise RuntimeError("The database went away before the round's update was posted.")
        return await real_post(*args, **kwargs)

    monkeypatch.setattr(work, "post_round", fails_once)
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: asyncio.sleep(0, posts["n"]), lambda n: n == 1)
    assert await rounds(setup.search) == []
    added = await people_count()
    charged = await ledger_credits(setup.search)
    assert added > 0 and charged > 0

    await flow.skip(RETRY)
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    assert posts["n"] == 2 and searched == [1]
    assert await people_count() == added
    assert await ledger_credits(setup.search) == charged
    # The update counts everyone the round proposed, including those the first attempt did.
    asked = await fetch_all(
        select(Decision).where(Decision.search_id == setup.search.id, Decision.kind == "person")
    )
    assert asked and f"{len(asked)} " in posted[0].body and "above your line" in posted[0].body
    assert len({d.candidate_id for d in asked}) == len(asked)


async def test_a_draft_retried_after_it_committed_is_written_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = work.write_step
    calls = {"n": 0}

    async def lost_after_commit(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        drafted = await real(*args, **kwargs)
        if calls["n"] == 1:
            raise RuntimeError("The worker died after the draft was committed.")
        return drafted

    monkeypatch.setattr(work, "write_step", lost_after_commit)
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await eventually(lambda: asyncio.sleep(0, calls["n"]), lambda n: n == 1)
    await flow.skip(RETRY)
    # The retry finds the draft and the workflow asks about it, with no wait for a failed
    # draft in between.
    step = await waiting_on(c, "wait_you")
    asked = await one_open(c, "message")
    assert step["decision_id"] == str(asked.id) and calls["n"] == 2
    drafts = await fetch_all(select(Message.id).where(Message.candidate_id == c.id))
    assert len(drafts) == 1


# --- an activity that gives up after its retries ---------------------------------------------


async def test_a_send_gmail_never_confirmed_is_settled_first_after_the_activity_gives_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.providers.gmail import GmailError

    real = FakeGmail.send
    calls = {"n": 0}

    async def unconfirmed_five_times(self: FakeGmail, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] <= ATTEMPTS:
            raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(FakeGmail, "send", unconfirmed_five_times)
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, calls["n"]), lambda n: n == ATTEMPTS)
    assert await status_of(c, "step:0") == "sending" and sent_to("maya@") == 0

    # The workflow waits after a failure, then settles the unconfirmed send before anything
    # else: Gmail's Sent has nothing, so it goes, once.
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1
    await waiting_on(c, "wait_reply")


async def test_a_round_that_keeps_failing_is_tried_again_after_a_wait(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = work.source_round
    calls = {"n": 0}

    async def fails_five_times(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] <= ATTEMPTS:
            raise RuntimeError("People Data Labs is down.")
        return await real(*args, **kwargs)

    monkeypatch.setattr(work, "source_round", fails_five_times)
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, calls["n"]), lambda n: n == ATTEMPTS)
    assert await rounds(setup.search) == []
    await flow.skip(AFTER_FAILURE)
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    # The failed attempts never finished a round, so the first to finish is round 0.
    assert posted[0].key == f"round:{setup.search.id}:0"


async def test_a_mailbox_sync_that_keeps_failing_is_tried_again_after_a_wait(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import mail

    setup, c = await mailbox_contacted(session, flow, make_user)
    real = mail.sync
    calls = {"n": 0}

    async def fails_five_times(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] <= ATTEMPTS:
            raise RuntimeError("Gmail is down.")
        return await real(*args, **kwargs)

    monkeypatch.setattr(mail, "sync", fails_five_times)
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await flow.skip(POLL)
    for _ in range(ATTEMPTS):
        await flow.skip(timedelta(minutes=2))
    await eventually(lambda: asyncio.sleep(0, calls["n"]), lambda n: n >= ATTEMPTS)
    assert await candidate_stage(c) == "contacted"
    await flow.skip(AFTER_FAILURE)
    await eventually(lambda: candidate_stage(c), lambda s: s == "declined")
    assert setup.connection is not None
    mailbox = signals.mailbox_workflow(setup.connection.id)
    assert await flow.status(mailbox) == WorkflowExecutionStatus.RUNNING


async def test_a_check_in_whose_draft_failed_is_still_written_as_a_check_in(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check-in is recorded and the stage moves before the Writer runs. When every attempt
    at the draft fails, the next turn drafts the step through the ordinary path, and it still
    has to be written as the check-in the person agreed to."""
    from app.activities.candidate import CHECK_IN_INSTRUCTIONS

    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await skip_until(flow, lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent", GRACE)
    await waiting_on(c, "check_in")

    real = work.write_step
    asked: list[str] = []

    async def writer_down_five_times(*args: Any, instructions: str = "", **kwargs: Any) -> Any:
        asked.append(instructions)
        if len(asked) <= ATTEMPTS:
            raise RuntimeError("The model is down.")
        return await real(*args, instructions=instructions, **kwargs)

    monkeypatch.setattr(work, "write_step", writer_down_five_times)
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
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import morning

    async def model_down(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("The model is down.")

    monkeypatch.setattr(morning, "write", model_down)
    setup = await outreach.ready(session, make_user)
    assert await run_day(flow, setup.user) == ["brief"]
    # The digest still went, once.
    assert len([s for s in FakeGmail.sent if "avery@example.com" in s.to]) == 1
    assert await fetch(select(func.count()).where(Activity.verb == "brief.sent")) == 0


# --- a signal that arrives while an activity runs --------------------------------------------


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
    assert step is not None and step["kind"] == "none"
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0 and await status_of(c, "step:0") == "approved"

    await person_card.resume(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_an_approval_sent_while_the_workflow_is_busy_isnt_missed(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Review everything: the recruiter approves the intro while the workflow is still
    recording that it waits for them. The `decided` signal is kept, so the wait that follows
    ends at once instead of at the next re-read hours later."""
    gate = Gate()

    @activity.defn(name="set_next_step")
    async def held(inp: NextStepIn) -> None:
        if (inp.next_step or {}).get("kind") == "wait_you" and not gate.reached.is_set():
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
    signals.queue(session, wf(setup.search), "find_more")
    await flow.send(session)
    gate.opened.set()
    await eventually(lambda: asyncio.sleep(0, gate.calls), lambda n: n == 2)
    keys = [t.key for t in await rounds(setup.search)]
    assert keys[0] == f"round:{setup.search.id}:0"


# --- pause and resume across a timer ---------------------------------------------------------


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
    pause when the grace period ends and holds the message for a while (`PAUSE_RETRY`,
    which becomes the message's due time). After a resume the message goes once that hold
    is over, after a grace period, and once only."""
    from app.routes import settings as settings_routes

    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    held = await waiting_on(c, "send")
    user = await session.get(User, setup.user.id)
    assert user is not None
    await settings_routes.pause_everything(user, session)
    await flow.send(session)
    # The grace period ends and the send is held.
    await skip_until(
        flow, lambda: next_step(c), lambda s: s is not None and s["at"] != held["at"], GRACE
    )
    assert sent_to("maya@") == 0 and await status_of(c, "step:0") == "approved"

    await session.refresh(user)
    await settings_routes.resume_everything(user, session)
    await flow.send(session)
    await flow.settle(signals.candidate_workflow(c.id))
    # Within the hold and one grace period: ten skips of two minutes at most.
    await skip_until(flow, lambda: status_of(c, "step:0"), lambda s: s == "sent", GRACE)
    assert sent_to("maya@") == 1


# --- Temporal unreachable when the API signals -----------------------------------------------


async def test_a_signal_temporal_couldnt_take_is_dropped_and_the_change_still_happens(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request commits and answers as usual. The client tries each signal three times,
    then logs and drops it (`app.signals.deliver`): it isn't queued for later. What brings
    the change through is the workflows' own re-read of Postgres (`RECHECK`) for a waiting
    workflow, and reconcile (`app.reconcile`) for a start."""
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    await waiting_on(c, "wait_you")

    tries: list[str] = []
    real = TemporalClient._send

    async def unavailable(self: TemporalClient, signal: signals.Signal) -> None:
        tries.append(signal.name)
        raise RPCError("Temporal can't be reached", RPCStatusCode.UNAVAILABLE, b"")

    monkeypatch.setattr(TemporalClient, "_send", unavailable)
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
    assert {"decided", "CandidateWorkflow"} <= set(tries)
    assert all(tries.count(name) == 3 for name in tries)
    assert await status_of(c, "step:0") == "approved"
    assert not await started(flow, signals.candidate_workflow(later.id))

    # Temporal is back. Nothing resends the approval: the waiting workflow finds it when it
    # looks again, and sends after the grace period.
    monkeypatch.setattr(TemporalClient, "_send", real)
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


# --- rows deleted under a running workflow ---------------------------------------------------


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
    await flow.finished(wf(setup.search))


async def test_a_mailbox_whose_connection_is_gone_stops_watching(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, _ = await mailbox_contacted(session, flow, make_user)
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
    signals.start(session, "MailboxWorkflow", mailbox, {"connection_id": str(setup.connection.id)})
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    people = await fetch_all(
        select(Candidate.id).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "approved"
        )
    )
    assert people
    running = [wf(setup.search), mailbox, *(signals.candidate_workflow(i) for i in people)]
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


# --- continue-as-new -------------------------------------------------------------------------
#
# Each looping workflow continues as new after `MAX_ITERATIONS` turns (or when Temporal
# suggests it), carrying its state in its input. With the limit at one, every turn starts a new
# run, so anything the input fails to carry is lost at once. The latest run of each is recorded
# for the replay test (only the latest: the earlier ones end where a limit of one ended them).


@pytest.fixture
def one_turn_per_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workflows import shared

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
    return value  # type: ignore[no-any-return]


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
    from zoneinfo import ZoneInfo

    from app.shapes import QuietHours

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
    user.rules = {**user.rules, "quiet_hours": {"from": "00:00", "to": "00:00", "tz": tz}}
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
    carried = await latest_input(flow, wf(setup.search), SearchInput)
    assert carried.round == 1 and carried.next_round_at is not None

    signals.queue(session, wf(setup.search), "find_more")
    await flow.send(session)
    await eventually(lambda: round_keys(setup.search), lambda k: len(k) == 2)
    assert await round_keys(setup.search) == [f"round:{setup.search.id}:{n}" for n in (0, 1)]
    assert await runs(flow, wf(setup.search)) > 2
    await flow.keep("search-continued", wf(setup.search), last=True)


async def round_keys(search: Search) -> list[str]:
    """The rounds the Sourcer ran, from their ledger rows."""
    rows = await fetch_all(
        select(Activity.data).where(
            Activity.search_id == search.id,
            Activity.verb == RUN_FINISHED,
            Activity.data.has_key("round"),
        )
    )
    return sorted({d["round"] for d in rows})


async def test_the_mailbox_history_id_survives_continue_as_new(
    session: AsyncSession, flow: Flow, make_user: MakeUser, one_turn_per_run: None
) -> None:
    setup, c = await mailbox_contacted(session, flow, make_user)
    assert setup.connection is not None
    mailbox = signals.mailbox_workflow(setup.connection.id)
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await skip_until(flow, lambda: candidate_stage(c), lambda s: s == "declined", POLL)
    await flow.skip(POLL)
    carried = await latest_input(flow, mailbox, MailboxInput)
    assert carried.history_id is not None
    assert await runs(flow, mailbox) > 1
    replies = await fetch(
        select(func.count()).select_from(Message).where(Message.direction == "in")
    )
    assert replies == 1
    await flow.keep("mailbox-continued", mailbox, last=True)
