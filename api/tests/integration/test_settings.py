from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.tables import Log
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_read_and_replace_rules(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    rules = (await client.get("/api/settings")).json()
    assert rules["approval"] == "every_message"
    assert rules["quiet_hours"] == {"from": "19:00", "to": "08:00", "tz": "America/Toronto"}

    rules["daily_limit"] = 25
    rules["quiet_hours"]["from"] = "18:30"
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text
    assert r.json()["daily_limit"] == 25

    again = (await client.get("/api/settings")).json()
    assert again == rules
    assert (await client.get("/api/me")).json()["rules"] == rules

    [entry] = await session.scalars(select(Log).where(Log.verb == "rules.changed"))
    assert entry.data == {"fields": ["daily_limit", "quiet_hours"]}


async def test_bad_rules_are_refused(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    rules = (await client.get("/api/settings")).json()
    for change in ({"daily_limit": -1}, {"brief_at": "noon"}, {"approval": "never"}):
        r = await client.put("/api/settings", json={**rules, **change})
        assert r.status_code == 422, change
