"""Today and the morning summary (plan sections 1, 8 and 13, M6): the brief job, `GET
/api/today`, the development route that writes the summary now, and the Planner's stats and
needs cards in chat."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import morning, worker
from app.agents.fake import FakeLLM
from app.shapes import Rules, dump
from app.tables import Log, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in

TORONTO = ZoneInfo("America/Toronto")


def toronto(hour: int, minute: int = 0, days: int = 0) -> datetime:
    """A time today in Toronto (or `days` from today), as UTC."""
    day = datetime.now(TORONTO).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TORONTO).astimezone(UTC)


async def due_ids(session: AsyncSession, now: datetime) -> list[str]:
    rows = await session.scalars(morning.due_query(now))
    return [str(u.id) for u in rows.all()]


async def searching_user(
    session: AsyncSession, make_user: MakeUser, *, email: str = "avery@example.com"
) -> outreach.Setup:
    setup = await outreach.ready(session, make_user, email=email)
    # The search has been open since last week.
    setup.search.created_at = toronto(9, days=-7)
    await session.commit()
    return setup


async def test_who_is_due_for_a_summary(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await searching_user(session, make_user)
    me = str(setup.user.id)
    assert await due_ids(session, toronto(6, 59)) == []
    assert await due_ids(session, toronto(7, 0)) == [me]
    assert await due_ids(session, toronto(15)) == [me]

    # A recruiter with nothing set up gets no summary.
    await make_user(email="new@example.com")
    assert await due_ids(session, toronto(8)) == [me]

    # Their own brief_at, in their own time zone.
    user = await session.get(User, setup.user.id)
    assert user is not None
    user.rules = dump(Rules.model_validate({**user.rules, "brief_at": "09:30"}))
    await session.commit()
    assert await due_ids(session, toronto(9, 29)) == []
    assert await due_ids(session, toronto(9, 30)) == [me]

    # Claimed once, not due again today, due again tomorrow.
    await morning.claim(session, user, toronto(9, 30))
    await session.commit()
    assert await due_ids(session, toronto(10)) == []
    assert await due_ids(session, toronto(10, days=1)) == [me]


async def test_a_search_started_after_this_mornings_time_waits_for_tomorrow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    setup.search.created_at = toronto(11)
    await session.commit()
    assert await due_ids(session, toronto(12)) == []
    assert await due_ids(session, toronto(8, days=1)) == [str(setup.user.id)]


async def test_closed_searches_dont_get_a_summary(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    setup.search.status = "closed"
    await session.commit()
    assert await due_ids(session, toronto(8)) == []


async def test_the_brief_job_writes_the_summary_into_today(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    maya = await outreach.candidate(session, setup, name="Maya Okafor")
    await outreach.message(session, setup, maya)

    before = (await client.get("/api/today")).json()
    assert before["summary"] is None and before["needs_total"] == 2
    assert before["has_searches"] is True and before["started"] is False
    assert before["first_name"] == "Avery" and before["brief_at"] == "07:00"
    assert before["needs_key"] == f"needs:user:{setup.user.id}"
    assert before["stats_key"] == f"stats:user:{setup.user.id}"
    assert before["tz"] == "America/Toronto"
    due = datetime.fromisoformat(before["brief_due_at"])
    assert due == toronto(7, 0)

    handled = await worker.run_job(worker.BRIEF, now=toronto(7, 5))
    assert handled == 1
    assert await worker.run_job(worker.BRIEF, now=toronto(7, 6)) == 0

    today = (await client.get("/api/today")).json()
    summary = today["summary"]
    assert summary is not None
    # The scripted Planner's two sentences, from the facts it was given.
    assert summary["body"] == (
        "Your searches were quiet yesterday: nothing went out and no replies came in. "
        "2 things need you, so start with people to review."
    )
    assert [c["type"] for c in summary["cards"]] == ["needs", "stats"]
    assert today["started"] is False

    page = (await client.get("/api/messages", params={"today": 1})).json()
    assert [m["id"] for m in page["messages"]] == [summary["message_id"]]
    assert page["messages"][0]["speaker"] == "planner"

    posted = await session.scalar(select(Log).where(Log.verb == morning.POSTED))
    assert posted is not None and posted.data["status"] == "done"
    assert posted.subject == f"message:{summary['message_id']}"
    steps = (await session.scalars(select(Log).where(Log.run_id == posted.run_id))).all()
    assert {s.verb for s in steps} >= {"run.step", "run.finished"}


async def test_without_the_model_the_summary_comes_from_the_facts(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    # A script with no turns fails the run as if the model were unreachable.
    message_id = await morning.write(setup.user.id, llm=FakeLLM([]))
    message = await session.get(Message, message_id)
    assert message is not None
    assert message.body == (
        "One thing is waiting on you: 1 person to review. "
        "Nothing went out and no replies came in yesterday."
    )
    assert [c["type"] for c in message.cards] == ["needs", "stats"]
    posted = await session.scalar(select(Log).where(Log.verb == morning.POSTED))
    assert posted is not None and posted.data["status"] == "error"


async def test_a_spent_allowance_skips_the_model(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    session.add(
        Log(
            user_id=setup.user.id,
            actor="planner",
            verb="run.step",
            subject=f"user:{setup.user.id}",
            data={"tokens": 10_000_000},
        )
    )
    await session.commit()
    fake = FakeLLM()
    message_id = await morning.write(setup.user.id, llm=fake)
    assert fake.calls == 0
    message = await session.get(Message, message_id)
    assert message is not None and message.body.startswith("Nothing is waiting on you")
    posted = await session.scalar(select(Log).where(Log.verb == morning.POSTED))
    assert posted is not None and posted.data["status"] == "over_allowance"


async def test_the_summary_runs_at_high_effort_with_the_planner(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    fake = FakeLLM()
    await morning.write(setup.user.id, llm=fake)
    assert set(fake.seen_effort) == {"high"}
    assert "show_needs" in fake.seen_tools[0] and "write_brief" in fake.seen_tools[0]
    trigger = fake.seen_history[0][0]
    assert "<morning>" in getattr(trigger, "text", "")


async def test_today_is_started_once_the_recruiter_writes_there(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    sign_in(client, user)
    first = (await client.get("/api/today")).json()
    assert first["summary"] is None and first["has_searches"] is False
    assert first["started"] is False and first["needs_total"] == 0
    r, _ = await send(client, "Hello")
    assert r.status_code == 200
    assert (await client.get("/api/today")).json()["started"] is True


async def test_today_works_out_the_day_and_the_summary_time_in_the_recruiters_zone(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    made = await make_user()
    user = await session.get(User, made.id)
    assert user is not None
    zone = "Pacific/Kiritimati"  # UTC+14, so its day is rarely the test machine's
    user.rules = dump(
        Rules.model_validate(
            {
                **user.rules,
                "brief_at": "06:15",
                "quiet_hours": {**user.rules["quiet_hours"], "tz": zone},
            }
        )
    )
    await session.commit()
    sign_in(client, user)
    today = (await client.get("/api/today")).json()
    local = datetime.now(ZoneInfo(zone))
    assert today["tz"] == zone and today["brief_at"] == "06:15"
    assert today["date"] == local.date().isoformat()
    due = datetime.fromisoformat(today["brief_due_at"]).astimezone(ZoneInfo(zone))
    assert (due.date(), due.hour, due.minute) == (local.date(), 6, 15)


async def test_the_dev_route_writes_the_summary_now(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    me = str(setup.user.id)
    sign_in(client, setup.user)
    # Late today, well after brief_at, the recruiter is due until today's request is recorded.
    late = toronto(23)
    assert await due_ids(session, late) == [me]
    r = await client.post("/api/dev/brief")
    assert r.status_code == 200, r.text
    message_id = r.json()["message_id"]
    today = (await client.get("/api/today")).json()
    assert today["summary"]["message_id"] == message_id
    # Today's request is recorded, so the worker doesn't write a second one.
    assert await due_ids(session, late) == []


async def test_the_dev_route_can_spend_the_allowance_first(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await searching_user(session, make_user)
    await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    sign_in(client, setup.user)
    r = await client.post("/api/dev/brief", json={"allowance_spent": True})
    assert r.status_code == 200, r.text
    summary = (await client.get("/api/today")).json()["summary"]
    assert summary["message_id"] == r.json()["message_id"]
    # Written from the facts, without the model.
    assert summary["body"] == (
        "One thing is waiting on you: 1 person to review. "
        "Nothing went out and no replies came in yesterday."
    )
    assert [c["type"] for c in summary["cards"]] == ["needs", "stats"]
    posted = await session.scalar(select(Log).where(Log.verb == morning.POSTED))
    assert posted is not None and posted.data["status"] == "over_allowance"


async def test_asking_how_its_going_shows_the_stats(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="new", email=None)
    r, events = await send(client, "How's it going?", search_id=str(setup.search.id))
    assert r.status_code == 200
    cards = [e.data for e in events if e.event == "card"]
    assert cards == [
        {
            "type": "stats",
            "ref": f"search:{setup.search.id}",
            "key": f"stats:search:{setup.search.id}",
        }
    ]
    text = "".join(e.data["delta"] for e in events if e.event == "text")
    assert text == "Nobody has been contacted yet. 1 person clears the bar so far."


async def test_asking_what_needs_me_in_today_shows_the_needs_card(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="new", email=None)
    r, events = await send(client, "What needs me?")
    assert r.status_code == 200
    cards = [e.data for e in events if e.event == "card"]
    assert cards == [
        {
            "type": "needs",
            "ref": f"user:{setup.user.id}",
            "key": f"needs:user:{setup.user.id}",
        }
    ]
    text = "".join(e.data["delta"] for e in events if e.event == "text")
    assert text == "1 thing is waiting on you. Start with people to review."
    # In Today the stats cover every open search.
    r, events = await send(client, "What's the reply rate?")
    assert [e.data["key"] for e in events if e.event == "card"] == [f"stats:user:{setup.user.id}"]


async def test_todays_brief_ignores_yesterdays(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await searching_user(session, make_user)
    message_id = await morning.write(setup.user.id)
    user = await session.get(User, setup.user.id)
    assert user is not None
    found = await morning.todays_brief(session, user)
    assert found is not None and found.id == message_id
    assert await morning.todays_brief(session, user, datetime.now(UTC) + timedelta(days=1)) is None
