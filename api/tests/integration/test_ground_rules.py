"""What Ground rules reads beside the rules (plan section 13, M6): recent decisions from the log
(`GET /api/log?decisions=true`, every entry in words) and today's usage
(`GET /api/settings/usage`)."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.log import write_log
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_recent_decisions_in_words(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    priya = await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    leo = await outreach.candidate(session, setup, name="Leo Kim", stage="new", email=None)
    people = f"people:search:{setup.search.id}:new"
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": people, "args": {"candidate_id": str(priya.id)}}
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/act", json={"verb": "skip", "ref": people, "args": {"candidate_id": str(leo.id)}}
    )
    assert r.status_code == 200, r.text
    rules = (await client.get("/api/settings")).json()
    r = await client.put("/api/settings", json={**rules, "daily_limit": 25, "brief_at": "06:30"})
    assert r.status_code == 200
    r = await client.post("/api/blocks", json={"value": "nope@example.com"})
    assert r.status_code == 201, r.text
    # The agent's trace isn't a decision.
    await write_log(
        session,
        user_id=setup.user.id,
        actor="planner",
        verb="run.step",
        subject=f"search:{setup.search.id}",
        data={"tokens": 10},
    )
    await session.commit()

    entries = (await client.get("/api/log", params={"decisions": "true"})).json()["entries"]
    lines = [(e["who"], e["text"]) for e in entries]
    assert lines == [
        ("You", "Added nope@example.com to never contact"),
        ("You", "Changed the morning summary time and daily limit"),
        ("You", "Skipped Leo Kim"),
        ("You", "Approved Priya Raman"),
    ]
    assert entries[-1]["why"] is not None

    # Every entry has words, decisions or not; rows with no wording say so with null.
    everything = (await client.get("/api/log", params={"runs": "true"})).json()["entries"]
    by_verb = {e["verb"]: e for e in everything}
    assert by_verb["run.step"]["text"] is None and by_verb["run.step"]["who"] == "Planner"
    assert by_verb["stage.changed"]["text"] in ("Skipped Leo Kim", "Approved Priya Raman")


async def test_sends_and_searches_in_words(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, name="Maya Okafor")
    for verb, subject, data in [
        ("message.sent", f"message:{maya.id}", {"candidate_id": str(maya.id), "channel": "email"}),
        ("search.status_changed", f"search:{setup.search.id}", {"from": "live", "to": "paused"}),
        ("connection.saved", "connection:x", {"provider": "gmail"}),
        ("email.bounced", f"candidate:{maya.id}", {}),
    ]:
        await write_log(
            session, user_id=setup.user.id, actor="worker", verb=verb, subject=subject, data=data
        )
    await session.commit()
    entries = (await client.get("/api/log", params={"decisions": "true"})).json()["entries"]
    assert [(e["who"], e["text"]) for e in entries] == [
        ("Parley", "An email to Maya Okafor bounced"),
        ("Parley", "Connected Gmail"),
        ("Parley", f"Paused {setup.search.title}"),
        ("Parley", "Sent an email to Maya Okafor"),
    ]


async def test_usage_counts_todays_emails_against_the_limit(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, daily_limit=30)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup)
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    usage = (await client.get("/api/settings/usage")).json()
    assert usage == {
        "sends_today": 1,
        "daily_limit": 30,
        "quiet_until": None,
        "tz": "America/Toronto",
    }


async def test_usage_says_when_quiet_hours_end(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    # Quiet all day but the last minute, so the test is quiet whenever it runs (almost).
    from app.shapes import QuietHours

    quiet = QuietHours(**{"from": "00:00", "to": "23:59", "tz": "UTC"})
    setup = await outreach.ready(session, make_user, quiet_hours=quiet)
    sign_in(client, setup.user)
    usage = (await client.get("/api/settings/usage")).json()
    now = datetime.now(UTC)
    if now.strftime("%H:%M") == "23:59":
        assert usage["quiet_until"] is None
    else:
        end = datetime.fromisoformat(usage["quiet_until"])
        assert now < end <= now + timedelta(days=1)
        assert end.strftime("%H:%M") == "23:59"
    assert usage["tz"] == "UTC"
