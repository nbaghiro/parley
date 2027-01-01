"""DayWorkflow on the time-skipping test server: the brief and the digest once a day, proposals
for quiet searches and skip patterns, and the retention sweep. Also the shape of the daily
schedule that starts it."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.activities import day
from app.providers.fake_outreach import FakeGmail
from app.shapes import Brief
from app.tables import Activity, Decision, Person, Search, Turn, User
from app.temporal import day_schedule, orphaned, remove_orphan_schedules, sync_schedules
from app.workflows.shared import DayIn, DayInput, Timing
from tests import outreach
from tests.conftest import MakeUser
from tests.workflows.conftest import Flow, count, fetch, fetch_all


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


async def test_the_brief_and_digest_go_once_a_day(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    assert await run_day(flow, setup.user, keep="day-brief-and-digest") == []
    briefs = await fetch_all(select(Activity).where(Activity.verb == "brief.sent"))
    assert len(briefs) == 1
    # Run again on the same day (a retried activity, or a second run), nothing more goes.
    stamp = briefs[0].data["date"]
    at = datetime.fromisoformat(f"{stamp}T12:00:00-05:00")
    again = DayIn(user_id=str(setup.user.id), at=at)
    assert await day.brief(again) is None
    assert await day.digest(again) is True
    assert await count(select(func.count()).where(Activity.verb == "brief.sent")) == 1
    turn_id = briefs[0].data["turn_id"]
    assert isinstance(turn_id, str)
    turn = await fetch(select(Turn).where(Turn.id == uuid.UUID(turn_id)))
    assert turn is not None
    assert turn.search_id is None
    assert turn.speaker == "parley"
    digests = [s for s in FakeGmail.sent if "avery@example.com" in s.to]
    assert len(digests) == 1
    assert "Senior Backend Engineer" in digests[0].text


async def test_nothing_is_written_without_an_open_search(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    setup.search.closed_at = datetime.now(UTC)
    await session.commit()
    await run_day(flow, setup.user)
    assert await count(select(func.count()).select_from(Turn)) == 0
    assert FakeGmail.sent == []


async def test_a_quiet_search_gets_a_proposal_in_its_thread(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    setup.search.started_at = datetime.now(UTC) - timedelta(days=12)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC) - timedelta(days=10)
    )
    await run_day(flow, setup.user)
    await run_day(flow, setup.user)
    [d] = await fetch_all(select(Decision).where(Decision.kind == "proposal"))
    line = Brief.model_validate(setup.search.brief).line.value
    assert d.payload["change"] == {"line": line - 5}
    assert d.workflow_id == signals.day_workflow(setup.user.id)
    assert d.key.startswith(f"quiet:{setup.search.id}:")
    turn = await fetch(select(Turn).where(Turn.key == f"proposal:{d.id}"))
    assert turn is not None
    assert turn.search_id == setup.search.id
    assert turn.kind == "update"


async def test_a_search_isnt_quiet_until_a_week_after_its_first_email(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    now = datetime.now(UTC)
    setup.search.started_at = now - timedelta(days=30)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, c, status="sent", sent_at=now - timedelta(days=3))
    day_in = DayIn(user_id=str(setup.user.id), at=now)
    assert await day.quiet_searches(day_in) == []
    assert await count(select(func.count()).where(Decision.kind == "proposal")) == 0
    later = DayIn(user_id=str(setup.user.id), at=now + timedelta(days=5))
    assert len(await day.quiet_searches(later)) == 1


async def test_mostly_skipped_proposals_suggest_a_higher_line(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    now = datetime.now(UTC)
    for i in range(10):
        c = await outreach.candidate(
            session, setup, name=f"P{i} Example", stage="skipped" if i < 9 else "approved"
        )
        session.add(
            Decision(
                user_id=setup.user.id,
                search_id=setup.search.id,
                candidate_id=c.id,
                kind="person",
                status="resolved",
                answer={"approve": i >= 9},
                workflow_id=signals.search_workflow(setup.search.id),
                key=f"person:{c.id}",
                resolved_at=now - timedelta(minutes=i),
            )
        )
    await session.commit()
    await run_day(flow, setup.user)
    [d] = await fetch_all(select(Decision).where(Decision.kind == "proposal"))
    line = Brief.model_validate(setup.search.brief).line.value
    assert d.payload["change"] == {"line": line + 5}
    why = d.payload["why"]
    assert isinstance(why, str)
    assert "9 of the last 10" in why


async def test_the_sweep_deletes_expired_people(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="new")
    person = await outreach.person_of(session, c)
    person.delete_after = datetime.now(UTC) - timedelta(days=1)
    await session.commit()
    await run_day(flow, setup.user)
    assert await fetch(select(Person).where(Person.id == person.id)) is None
    assert await fetch(select(Search).where(Search.id == setup.search.id)) is not None


def test_the_daily_schedule_runs_at_brief_at_in_the_recruiters_zone() -> None:
    user_id = uuid.uuid4()
    schedule = day_schedule(user_id, "07:30", "America/Vancouver", "parley", Timing())
    [calendar] = schedule.spec.calendars
    assert [r.start for r in calendar.hour] == [7]
    assert [r.start for r in calendar.minute] == [30]
    assert schedule.spec.time_zone_name == "America/Vancouver"
    action = schedule.action
    assert getattr(action, "workflow", None) == "DayWorkflow"
    assert getattr(action, "id", None) == signals.day_workflow(user_id)


async def test_a_schedule_temporal_refuses_doesnt_stop_the_others(
    flow: Flow, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    """The time-skipping server has no schedules, so it refuses every one: the worker logs
    each recruiter's and carries on rather than crash as it starts."""
    users = [await make_user(), await make_user("blake@example.com", "Blake Moss")]
    assert await sync_schedules(flow.env.client, flow.queue, Timing()) == 0
    refused = {r.getMessage() for r in caplog.records if r.name == "parley.temporal" and r.exc_info}
    assert refused == {f"couldn't set the daily schedule for user {u.id}" for u in users}


async def test_only_the_schedules_of_recruiters_who_are_gone_are_orphaned(
    make_user: MakeUser,
) -> None:
    """A deleted account whose `unschedule` was lost leaves its daily schedule behind: the
    worker's hourly sync finds it by its id and removes it. Anything else is left alone."""
    kept = await make_user()
    gone = uuid.uuid4()
    ids = [
        signals.day_workflow(kept.id),
        signals.day_workflow(gone),
        "something-else",
        "user:x:day",
    ]
    assert await orphaned(ids) == [signals.day_workflow(gone)]
    assert await orphaned([]) == []


async def test_syncing_schedules_carries_on_when_temporal_cant_list_them(
    flow: Flow, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    """The time-skipping server has no schedules to list: the sync logs that and returns."""
    await make_user()
    assert await remove_orphan_schedules(flow.env.client) == 0
    assert "couldn't list the daily schedules" in caplog.text


async def test_a_day_for_a_recruiter_who_is_gone_does_nothing(flow: Flow, db: str) -> None:
    """A schedule left behind by a deleted account starts a day for nobody: every job finds no
    recruiter and the day ends without a failure."""
    assert await run_day(flow, User(id=uuid.uuid4())) == []


async def test_a_digest_gmail_never_confirmed_is_looked_for_then_given_up_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Gmail times out on the digest and it never shows in Sent. The retries keep looking until
    `LOOK_AGAIN` has passed, then give up quietly: the day's jobs all finish, and the digest
    was handed to Gmail once."""
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-timeout")
    assert await run_day(flow, setup.user) == []
    assert len([a for a in FakeGmail.attempts if a == "avery@example.com"]) == 1
    assert await count(select(func.count()).where(Activity.verb == "recruiter.emailed")) == 0
