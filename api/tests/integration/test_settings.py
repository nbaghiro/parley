from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shapes import Origin, dump
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Message, Person, Search, User
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_read_and_replace_rules(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    rules = (await client.get("/api/settings")).json()
    assert rules["autonomy"] == "intros"
    assert rules["quiet_hours"] == {"from": "19:00", "to": "08:00", "tz": "America/Toronto"}

    rules["daily_limit"] = 25
    rules["quiet_hours"]["from"] = "18:30"
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text
    assert r.json()["daily_limit"] == 25

    again = (await client.get("/api/settings")).json()
    assert again == rules
    assert (await client.get("/api/me")).json()["rules"] == rules

    [entry] = await session.scalars(select(Activity).where(Activity.verb == "rules.changed"))
    assert entry.data == {"fields": ["daily_limit", "quiet_hours"]}
    assert entry.search_id is None


async def test_bad_rules_are_refused(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    rules = (await client.get("/api/settings")).json()
    for change in (
        {"daily_limit": -1},
        {"brief_at": "noon"},
        {"autonomy": "never"},
        {"approval": "every_message"},
        {"exclude": {"companies": [""]}},
    ):
        r = await client.put("/api/settings", json={**rules, **change})
        assert r.status_code == 422, change


async def test_a_default_searches_inherit_tells_their_workflows(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    running = Search(user_id=user.id, title="Running", status="running")
    closed = Search(user_id=user.id, title="Closed", status="closed", closed_reason="filled")
    session.add_all([running, closed])
    await session.commit()
    rules = (await client.get("/api/settings")).json()
    rules["daily_limit"] = 10
    await client.put("/api/settings", json=rules)
    assert sent.named("rules_changed") == []
    rules["autonomy"] = "autopilot"
    await client.put("/api/settings", json=rules)
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"search:{running.id}"


async def test_pause_everything(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    r = await client.post("/api/settings/pause")
    assert r.status_code == 200 and r.json()["paused_at"] is not None
    assert (await client.get("/api/settings/usage")).json()["paused"] is True
    assert (await client.get("/api/me")).json()["user"]["paused_at"] is not None
    r = await client.post("/api/settings/resume")
    assert r.json()["paused_at"] is None
    words = (await client.get("/api/activity")).json()["entries"]
    assert [e["text"] for e in words] == ["Resumed everything", "Paused everything"]


async def _held_send(session: AsyncSession, user: User) -> tuple[Search, Candidate]:
    """A running search with one approved person whose approved intro hasn't gone yet."""
    search = Search(user_id=user.id, title="Running", status="running")
    person = Person(
        user_id=user.id,
        name="Priya",
        email="priya@x.co",
        origin=dump(Origin(kind="paste", fetched_at=datetime.now(UTC))),
    )
    session.add_all([search, person])
    await session.flush()
    candidate = Candidate(
        user_id=user.id, search_id=search.id, person_id=person.id, stage="approved"
    )
    session.add(candidate)
    await session.flush()
    session.add(
        Message(
            user_id=user.id,
            candidate_id=candidate.id,
            channel="email",
            direction="out",
            key="step:0",
            author="parley",
            status="approved",
            body="Hello",
            # Held until quiet hours end.
            due_at=datetime.now(UTC) + timedelta(hours=3),
        )
    )
    await session.commit()
    return search, candidate


async def test_changing_the_mailbox_limits_wakes_held_sends(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    _, candidate = await _held_send(session, user)
    rules = (await client.get("/api/settings")).json()
    rules["brief_at"] = "06:30"
    await client.put("/api/settings", json=rules)
    assert sent.named("rules_changed") == []
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": "America/Toronto"}
    await client.put("/api/settings", json=rules)
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"candidate:{candidate.id}"


async def test_resuming_everything_wakes_the_workflows(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, candidate = await _held_send(session, user)
    await client.post("/api/settings/pause")
    await client.post("/api/settings/resume")
    woken = {s.workflow_id for s in sent.named("resume")}
    assert woken == {f"search:{search.id}", f"candidate:{candidate.id}"}
    # Resuming when nothing is paused wakes nothing.
    await client.post("/api/settings/resume")
    assert len(sent.named("resume")) == 2
