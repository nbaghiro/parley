"""The worker starts what should be running: a start the API dropped is recovered."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, demo, reconcile, replies, searches, signals
from app import outreach as outreach_keys
from app.shapes import Brief, NextStep
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Connection, Decision, Message, Search
from app.workflows.shared import Timing
from tests import outreach
from tests.conftest import MakeUser


async def test_starts_searches_candidates_and_mailboxes_that_should_run(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    waiting = await outreach.candidate(session, setup, name="Maya Okafor")
    finished = await outreach.candidate(session, setup, name="Owen Grant", stage="contacted")
    finished.next_step = NextStep(kind="none")
    new = await outreach.candidate(session, setup, name="Lena Park", stage="new")
    closed = Search(
        user_id=setup.user.id,
        title="Closed",
        brief=Brief(),
        status="closed",
        closed_reason="filled",
    )
    session.add(closed)
    await session.flush()
    await outreach.candidate(session, setup, name="Ida Lund", search=closed)
    await session.commit()

    assert await reconcile.reconcile() > 0
    starts = {(s.name, s.workflow_id) for s in sent.sent if s.kind == "start"}
    assert ("SearchWorkflow", signals.search_workflow(setup.search.id)) in starts
    assert ("CandidateWorkflow", signals.candidate_workflow(waiting.id)) in starts
    assert setup.connection is not None
    assert ("MailboxWorkflow", signals.mailbox_workflow(setup.connection.id)) in starts
    started = {w for _, w in starts}
    assert signals.candidate_workflow(finished.id) not in started
    assert signals.candidate_workflow(new.id) not in started
    assert signals.search_workflow(closed.id) not in started
    assert len(starts) == 3


async def test_a_candidate_whose_next_step_was_cleared_is_started_again(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """Moving someone back from approved clears their next step, and approving them again
    shows the intro being written. With the start lost, the worker starts them. A row written
    before the column stored None as SQL null holds JSON null instead, and is started too."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Maya Okafor")
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "undo", actor="you", why="Not yet")
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Yes")
    legacy = await outreach.candidate(session, setup, name="Owen Grant")
    await session.execute(
        text("update candidate set next_step = 'null'::jsonb where id = :id"), {"id": legacy.id}
    )
    await session.commit()
    assert c.next_step is not None
    assert (c.next_step.kind, c.next_step.label) == ("none", candidates.WRITING_INTRO)

    await reconcile.reconcile()

    starts = {s.workflow_id for s in sent.sent if s.kind == "start"}
    assert signals.candidate_workflow(c.id) in starts
    assert signals.candidate_workflow(legacy.id) in starts


async def _age(session: AsyncSession, message_id: uuid.UUID, by: timedelta) -> None:
    await session.execute(
        update(Message).where(Message.id == message_id).values(created_at=func.now() - by)
    )
    await session.commit()


def _woken(sent: RecordingClient) -> set[str]:
    return {s.workflow_id for s in sent.sent if s.name == "reply_received"}


async def test_an_unread_reply_whose_signal_was_lost_is_read_in_any_search_state(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """The process stopped between recording a reply and signalling its workflow, and the
    workflow had finished (or the search closed). Reconcile signals `reply_received`, which
    starts a finished workflow again, so an opt-out still counts. A reply recorded a moment ago,
    one already read and one the recruiter is deciding on are left alone."""
    setup = await outreach.ready(session, make_user)
    finished = await outreach.candidate(session, setup, name="Maya Okafor", stage="contacted")
    finished.next_step = NextStep(kind="none")
    closed = Search(
        user_id=setup.user.id,
        title="Closed",
        brief=Brief(),
        status="closed",
        closed_reason="filled",
    )
    session.add(closed)
    await session.flush()
    on_closed = await outreach.candidate(
        session, setup, name="Ida Lund", stage="replied", search=closed
    )
    fresh = await outreach.candidate(session, setup, name="Owen Grant", stage="contacted")
    read = await outreach.candidate(session, setup, name="Lena Park", stage="replied")
    asked = await outreach.candidate(session, setup, name="Jun Park", stage="replied")
    await session.commit()
    rows: dict[uuid.UUID, Message] = {}
    for c in (finished, on_closed, fresh, read, asked):
        p = await outreach.person_of(session, c)
        rows[c.id] = await replies.record_reply(
            session, candidate=c, person=p, channel="email", body="Please remove me."
        )
    rows[read.id].intent = "opt_out"
    session.add(
        Decision(
            user_id=setup.user.id,
            candidate_id=asked.id,
            message_id=rows[asked.id].id,
            kind="reply",
            workflow_id=signals.candidate_workflow(asked.id),
            key=f"reply:{rows[asked.id].id}",
        )
    )
    await session.commit()
    signals.discard(session)
    for c in (finished, on_closed, read, asked):
        await _age(session, rows[c.id].id, timedelta(minutes=10))

    await reconcile.reconcile()

    assert _woken(sent) == {
        signals.candidate_workflow(finished.id),
        signals.candidate_workflow(on_closed.id),
    }
    [signal] = [s for s in sent.sent if s.workflow_id == signals.candidate_workflow(finished.id)]
    assert signal.kind == "signal"


async def test_an_approved_final_note_on_a_closed_search_is_started(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """The recruiter accepted the closing note after the search closed, and its start was lost:
    reconcile starts the candidate's workflow, which sends the note. A note already sent isn't."""
    setup = await outreach.ready(session, make_user)
    closed = Search(
        user_id=setup.user.id,
        title="Closed",
        brief=Brief(),
        status="closed",
        closed_reason="filled",
    )
    session.add(closed)
    await session.flush()
    waiting = await outreach.candidate(
        session, setup, name="Maya Okafor", stage="replied", search=closed
    )
    done = await outreach.candidate(
        session, setup, name="Owen Grant", stage="replied", search=closed
    )
    for c in (waiting, done):
        c.next_step = NextStep(kind="none")
    await outreach.message(
        session, setup, waiting, status="approved", key=outreach_keys.CLOSING_KEY
    )
    await outreach.message(
        session,
        setup,
        done,
        status="sent",
        key=outreach_keys.CLOSING_KEY,
        sent_at=datetime.now(UTC),
    )

    await reconcile.reconcile()

    starts = {s.workflow_id for s in sent.sent if s.kind == "start"}
    assert signals.candidate_workflow(waiting.id) in starts
    assert signals.candidate_workflow(done.id) not in starts


async def test_a_paused_candidate_whose_workflow_ended_is_started(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """A paused candidate shows "Paused" with no next step. Its workflow was terminated, so a
    resume would reach nothing: reconcile starts it (a running one is left as it is)."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    c.paused_at = datetime.now(UTC)
    c.next_step = NextStep(kind="none", label="Paused")
    await session.commit()

    await reconcile.reconcile()

    starts = {s.workflow_id for s in sent.sent if s.kind == "start"}
    assert signals.candidate_workflow(c.id) in starts


async def test_approved_people_are_restarted_after_a_raise_whose_restart_was_lost(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """The Writer gave up on someone approved (it ran out of credits), the recruiter raised the
    allowance, and the restart was lost. Reconcile restarts them while the raise is recent. One
    who already has a message, and one in a search whose allowance wasn't raised, aren't."""
    setup = await outreach.ready(session, make_user)
    gave_up = await outreach.candidate(session, setup, name="Maya Okafor")
    drafted = await outreach.candidate(session, setup, name="Owen Grant")
    await outreach.message(session, setup, drafted, status="cancelled")
    other = Search(
        user_id=setup.user.id,
        title="Other",
        brief=Brief(),
        status="running",
        started_at=datetime.now(UTC),
    )
    session.add(other)
    await session.flush()
    elsewhere = await outreach.candidate(session, setup, name="Ida Lund", search=other)
    for c in (gave_up, drafted, elsewhere):
        c.next_step = NextStep(kind="none", label="Parley couldn't write")
    await session.commit()
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(session, search, {"credits": 2000}, actor="you")
    await session.commit()
    signals.discard(session)

    await reconcile.reconcile()

    starts = {s.workflow_id for s in sent.sent if s.kind == "start"}
    assert signals.candidate_workflow(gave_up.id) in starts
    assert signals.candidate_workflow(drafted.id) not in starts
    assert signals.candidate_workflow(elsewhere.id) not in starts

    # Hours later the raise is old news: someone the Writer gave up on again stays as they are.
    await session.execute(
        update(Activity)
        .where(Activity.search_id == setup.search.id, Activity.verb == "rules.changed")
        .values(created_at=func.now() - reconcile.RAISED_WITHIN - timedelta(minutes=1))
    )
    await session.commit()
    sent.sent.clear()
    await reconcile.reconcile()
    assert signals.candidate_workflow(gave_up.id) not in {s.workflow_id for s in sent.sent}


async def test_reconcile_goes_through_everything_in_batches(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    names = ("Maya Okafor", "Owen Grant", "Lena Park", "Ida Lund", "Jun Park")
    made = [await outreach.candidate(session, setup, name=name) for name in names]

    await reconcile.reconcile(batch=2)

    starts = {s.workflow_id for s in sent.sent if s.kind == "start"}
    assert {signals.candidate_workflow(c.id) for c in made} <= starts


async def test_keep_reconciling_syncs_the_schedules_every_pass(
    make_user: MakeUser, sent: RecordingClient, caplog: pytest.LogCaptureFixture
) -> None:
    """The daily schedules are set again on every pass, so a schedule Temporal lost comes back
    within the hour. A sync that fails is logged and the next pass still runs."""
    await make_user()
    stop = asyncio.Event()
    passes: list[int] = []

    async def sync() -> int:
        passes.append(len(passes))
        if len(passes) == 1:
            raise RuntimeError("Temporal is down")
        if len(passes) == 3:
            stop.set()
        return 1

    await asyncio.wait_for(
        reconcile.keep_reconciling(stop, timedelta(milliseconds=10), sync=sync), 5
    )
    assert len(passes) == 3
    assert "syncing the daily schedules failed" in caplog.text


async def test_a_demo_account_seeded_with_open_searches_is_left_alone(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """Its searches, people and mailbox are history no workflow ran, so reconcile starts none of
    them. A demo account seeded as a draft isn't marked: what it starts later is reconciled."""
    seeded = await demo.seed_stage(session, "outreach", email="seeded@example.com", name="")
    drafting = await demo.seed_stage(session, "drafting", email="drafting@example.com", name="")
    setup = await outreach.ready(session, make_user)
    live = await outreach.candidate(session, setup, name="Maya Okafor")
    await session.commit()

    await reconcile.reconcile()

    started = {s.workflow_id for s in sent.sent}
    assert signals.candidate_workflow(live.id) in started
    assert signals.search_workflow(setup.search.id) in started
    owned = [
        *(await session.scalars(select(Search.id).where(Search.user_id == seeded.id))),
        *(await session.scalars(select(Candidate.id).where(Candidate.user_id == seeded.id))),
        *(await session.scalars(select(Connection.id).where(Connection.user_id == seeded.id))),
    ]
    assert owned
    assert not {w for w in started if w.split(":", 1)[1] in {str(i) for i in owned}}
    drafted = await session.scalar(select(Search).where(Search.user_id == drafting.id))
    assert drafted is not None
    drafted.status = "running"
    await session.commit()
    await reconcile.reconcile()
    assert signals.search_workflow(drafted.id) in {s.workflow_id for s in sent.sent}


def test_the_pass_comes_hourly_and_sooner_under_time_scale() -> None:
    assert reconcile.every(Timing()) == timedelta(hours=1)
    assert reconcile.every(Timing(scale=60)) == timedelta(minutes=1)
    assert reconcile.every(Timing(scale=14400)) == reconcile.MIN_EVERY
