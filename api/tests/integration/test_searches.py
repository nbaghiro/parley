from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.demo import _payments_brief
from app.shapes import Origin, dump
from app.tables import Candidate, Log, Message, Search
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_create_list_read_and_change_status(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    assert (await client.get("/api/searches")).json() == []

    r = await client.post("/api/searches", json={})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["title"] == "New search"
    assert created["status"] == "draft"
    assert created["brief"]["line"]["value"] == 80

    r = await client.post("/api/searches", json={"title": "  Senior payments engineer "})
    second = r.json()
    assert second["title"] == "Senior payments engineer"

    listed = (await client.get("/api/searches")).json()
    assert [s["id"] for s in listed] == [second["id"], created["id"]]
    assert listed[0] == {
        "id": second["id"],
        "title": "Senior payments engineer",
        "status": "draft",
        "needs": 0,
    }

    r = await client.patch(f"/api/searches/{created['id']}", json={"status": "closed"})
    assert r.json()["status"] == "closed"
    r = await client.get(f"/api/searches/{created['id']}")
    assert r.json()["status"] == "closed"

    bad = await client.patch(f"/api/searches/{created['id']}", json={"status": "archived"})
    assert bad.status_code == 422


async def test_unknown_search_is_404(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    r = await client.get("/api/searches/0193f0e4-0000-7000-8000-000000000000")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "not_found"
    assert (await client.get("/api/searches/not-a-uuid")).status_code == 422


async def test_needs_counts_drafts_and_handed_off_candidates(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Role")
    session.add(search)
    await session.flush()
    origin = dump(Origin(kind="paste", fetched_at=datetime.now(UTC)))
    session.add_all(
        [
            Candidate(search_id=search.id, name="A", origin=origin, stage="handed_off"),
            Candidate(search_id=search.id, name="B", origin=origin),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="email",
                speaker="writer",
                status="draft",
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="email",
                speaker="writer",
                status="sent",
            ),
        ]
    )
    await session.commit()
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 2


async def _status(client: AsyncClient, search_id: object, to: str) -> tuple[int, dict]:  # type: ignore[type-arg]
    r = await client.patch(f"/api/searches/{search_id}", json={"status": to})
    return r.status_code, r.json()


async def test_patch_to_live_runs_the_start_checks(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Going live through PATCH is the same as Start on the plan card: an empty brief is
    refused, and a ready one gets a `next_source_at` so the source job picks it up."""
    user = await make_user()
    sign_in(client, user)
    empty = (await client.post("/api/searches", json={"title": "Empty"})).json()
    status, body = await _status(client, empty["id"], "live")
    assert status == 409 and body["detail"]["code"] == "action_refused"
    assert body["detail"]["message"].startswith("Before starting: Add the job title.")
    assert (await client.get(f"/api/searches/{empty['id']}")).json()["status"] == "draft"

    ready = Search(user_id=user.id, title="Payments", brief=_payments_brief())
    session.add(ready)
    await session.commit()
    status, body = await _status(client, ready.id, "live")
    assert status == 200, body
    assert body["status"] == "live" and body["next_source_at"] is not None
    started = await session.scalar(
        select(Log).where(Log.verb == "search.started", Log.subject == f"search:{ready.id}")
    )
    assert started is not None and started.data == {"from": "draft"}

    # Live again is a no-op, not an error.
    status, body = await _status(client, ready.id, "live")
    assert status == 200 and body["status"] == "live"


async def test_pause_and_resume_reset_the_source_time(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    search = Search(
        user_id=user.id,
        title="Payments",
        brief=_payments_brief(),
        status="live",
        next_source_at=long_ago,
    )
    session.add(search)
    await session.commit()

    status, body = await _status(client, search.id, "paused")
    assert status == 200 and body["status"] == "paused"
    status, body = await _status(client, search.id, "paused")
    assert status == 200 and body["status"] == "paused"

    status, body = await _status(client, search.id, "live")
    assert status == 200 and body["status"] == "live"
    assert datetime.fromisoformat(body["next_source_at"]) > long_ago


async def test_patch_refuses_moves_that_skip_a_check(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    draft = (await client.post("/api/searches", json={"title": "Draft"})).json()
    status, body = await _status(client, draft["id"], "paused")
    assert status == 409 and body["detail"]["message"] == "Only a running search can be paused."

    live = Search(user_id=user.id, title="Live", brief=_payments_brief(), status="live")
    closed = Search(user_id=user.id, title="Closed", brief=_payments_brief(), status="closed")
    session.add_all([live, closed])
    await session.commit()

    status, body = await _status(client, live.id, "draft")
    assert status == 409 and "back to draft" in body["detail"]["message"]

    for to in ("live", "paused", "draft"):
        status, body = await _status(client, closed.id, to)
        assert status == 409, (to, body)
        assert body["detail"]["code"] == "action_refused"
        assert body["detail"]["message"].startswith("This search is closed.")
    assert (await client.get(f"/api/searches/{closed.id}")).json()["status"] == "closed"

    status, body = await _status(client, live.id, "closed")
    assert status == 200 and body["status"] == "closed"
