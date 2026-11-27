from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.shapes import Origin, dump
from app.tables import Candidate, Message, Search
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
