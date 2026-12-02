"""People search keys in Settings: `GET`, `PUT` and `DELETE /api/connections` (plan 6, 9, 10).

The fake provider (FAKE_PROVIDERS) checks keys: one starting with `bad` is refused, and one
containing `unreachable` is accepted but fails every search."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.providers.people import ProviderError
from app.routes import connections
from app.tables import Activity, Connection
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_saving_a_key_seals_it_and_never_returns_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    assert (await client.get("/api/connections")).json() == []

    r = await client.put("/api/connections/pdl", json={"key": "  pdl-live-key-7f2a  "})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "pdl" and body["status"] == "ok"
    assert body["handle"] == "Key ending 7f2a"
    assert "pdl-live-key-7f2a" not in r.text

    row = await session.scalar(select(Connection))
    assert row is not None and crypto.unseal(row.secret) == "pdl-live-key-7f2a"
    listed = (await client.get("/api/connections")).json()
    assert [c["provider"] for c in listed] == ["pdl"]
    me = (await client.get("/api/me")).json()
    assert me["connections"] == [{"provider": "pdl", "status": "ok"}]

    # Saving again replaces the key and clears a failed status.
    row.status = "failed"
    await session.commit()
    r = await client.put("/api/connections/pdl", json={"key": "pdl-second-key-9b1c"})
    assert r.json()["status"] == "ok" and r.json()["handle"] == "Key ending 9b1c"
    await session.refresh(row)
    assert crypto.unseal(row.secret) == "pdl-second-key-9b1c"
    assert len((await session.scalars(select(Connection))).all()) == 1

    logged = (
        await session.scalars(select(Activity).where(Activity.verb == "connection.connected"))
    ).all()
    assert [(r.data["provider"], r.data["replaced"]) for r in logged] == [
        ("pdl", False),
        ("pdl", True),
    ]
    assert all(set(r.data) == {"provider", "replaced"} for r in logged)


async def test_refused_and_unreachable_keys_save_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    r = await client.put("/api/connections/apollo", json={"key": "bad-apollo-key"})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "invalid_key",
        "message": "Apollo didn't accept that key. Check it and try again.",
    }
    r = await client.put("/api/connections/pdl", json={"key": "short"})
    assert r.status_code == 422
    r = await client.put("/api/connections/gmail", json={"key": "gmail-isnt-a-key"})
    assert r.status_code == 422
    assert (await session.scalars(select(Connection))).all() == []


async def test_removing_a_connection(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    await client.put("/api/connections/apollo", json={"key": "apollo-key-1234"})
    assert (await client.delete("/api/connections/apollo")).status_code == 204
    assert (await client.get("/api/connections")).json() == []
    r = await client.delete("/api/connections/apollo")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    removed = await session.scalar(select(Activity).where(Activity.verb == "connection.removed"))
    assert removed is not None and removed.data == {"provider": "apollo"}


async def test_a_provider_that_cant_be_reached_answers_502(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        async def verify_key(self) -> bool:
            raise ProviderError("pdl", "couldn't be reached (ConnectError)")

    monkeypatch.setattr(connections, "adapter", lambda provider, key: Down())
    sign_in(client, await make_user())
    r = await client.put("/api/connections/pdl", json={"key": "pdl-key-12345"})
    assert r.status_code == 502
    assert r.json()["detail"]["code"] == "provider_unavailable"
    assert (await session.scalars(select(Connection))).all() == []
