"""`GET` and `DELETE /api/connections` (plan 6, 9, 10). People Data Labs, Findymail and
MillionVerifier run on Parley's own keys, so a recruiter has no key to save; Gmail's connect and
remove flows are in `test_gmail.py`."""

from httpx import AsyncClient

from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_theres_no_provider_key_to_save(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    assert (await client.get("/api/connections")).json() == []
    for provider in ("pdl", "apollo", "findymail"):
        r = await client.put(f"/api/connections/{provider}", json={"key": "a-key-12345678"})
        assert r.status_code == 405, provider


async def test_removing_a_connection_that_isnt_there(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    r = await client.delete("/api/connections/gmail")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    r = await client.delete("/api/connections/pdl")
    assert r.status_code == 422
