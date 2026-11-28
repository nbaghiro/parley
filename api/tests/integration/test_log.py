"""Activity: `GET /api/log` (plan section 6)."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.log import write_log
from app.tables import Search
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_activity_pages_filters_and_hides_the_trace(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="S", brief={})
    other = Search(user_id=user.id, title="T", brief={})
    session.add_all([search, other])
    await session.flush()
    candidate_id = uuid.uuid4()
    await write_log(
        session, user_id=user.id, actor="user", verb="search.started", subject=f"search:{search.id}"
    )
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="stage.changed",
        subject=f"candidate:{candidate_id}",
        data={"search_id": str(search.id), "from": "new", "to": "approved"},
    )
    await write_log(
        session, user_id=user.id, actor="planner", verb="run.step", subject=f"search:{search.id}"
    )
    await write_log(
        session, user_id=user.id, actor="user", verb="search.started", subject=f"search:{other.id}"
    )
    await session.commit()

    everything = (await client.get("/api/log")).json()
    assert [e["verb"] for e in everything["entries"]] == [
        "search.started",
        "stage.changed",
        "search.started",
    ]
    with_runs = (await client.get("/api/log", params={"runs": "true"})).json()
    assert "run.step" in [e["verb"] for e in with_runs["entries"]]

    about = (await client.get("/api/log", params={"search": str(search.id)})).json()
    assert [e["verb"] for e in about["entries"]] == ["stage.changed", "search.started"]
    one = (await client.get("/api/log", params={"subject": f"candidate:{candidate_id}"})).json()
    assert [e["data"]["to"] for e in one["entries"]] == ["approved"]

    first = (await client.get("/api/log", params={"limit": 2})).json()
    assert len(first["entries"]) == 2 and first["before"] == first["entries"][1]["id"]
    rest = (await client.get("/api/log", params={"limit": 2, "before": first["before"]})).json()
    assert len(rest["entries"]) == 1 and rest["before"] is None

    r = await client.get("/api/log", params={"before": str(uuid.uuid4())})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_cursor"
