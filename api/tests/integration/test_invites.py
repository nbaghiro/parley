"""`POST /api/invites`: the public request-an-invite form."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import limits
from app.tables import InviteRequest

ASK = {
    "email": "Riley@Northwind.example",
    "name": "Riley Morgan",
    "company": "Northwind",
    "hiring": "Backend engineers",
    "volume": "3-10",
}


async def test_a_request_is_stored_once_per_address(
    client: AsyncClient, session: AsyncSession
) -> None:
    r = await client.post("/api/invites", json=ASK)
    assert r.status_code == 202, r.text
    assert r.json() == {"ok": True}
    # Asking again updates the same row, and the answer is the same.
    r = await client.post("/api/invites", json={**ASK, "volume": "11-25", "hiring": ""})
    assert r.status_code == 202
    rows = (await session.scalars(select(InviteRequest))).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.email == "riley@northwind.example"
    assert (row.name, row.company, row.volume, row.hiring) == (
        "Riley Morgan",
        "Northwind",
        "11-25",
        "",
    )
    assert row.updated_at >= row.created_at and row.invited_at is None


async def test_only_name_and_email_are_needed(client: AsyncClient) -> None:
    r = await client.post("/api/invites", json={"email": "sam@example.com", "name": "Sam"})
    assert r.status_code == 202


async def test_bad_input_is_refused(client: AsyncClient) -> None:
    for body in (
        {**ASK, "email": "not an address"},
        {**ASK, "name": ""},
        {**ASK, "volume": "lots"},
        {**ASK, "hiring": "x" * 1001},
    ):
        assert (await client.post("/api/invites", json=body)).status_code == 422, body


async def test_the_honeypot_is_answered_but_not_stored(
    client: AsyncClient, session: AsyncSession
) -> None:
    r = await client.post("/api/invites", json={**ASK, "website": "https://spam.example"})
    assert r.status_code == 202 and r.json() == {"ok": True}
    assert await session.scalar(select(func.count()).select_from(InviteRequest)) == 0


async def test_requests_count_against_the_sign_in_limits(client: AsyncClient) -> None:
    for _ in range(limits.PER_ADDRESS):
        assert (await client.post("/api/invites", json=ASK)).status_code == 202
    r = await client.post("/api/invites", json=ASK)
    assert r.status_code == 429
    assert r.json()["detail"]["code"] == "rate_limited"
