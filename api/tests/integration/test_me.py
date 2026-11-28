"""`GET /api/me` and auto-provisioning: the first request with a new token creates the
recruiter, and later ones find the same row."""

import asyncio

import httpx
import jwt
import respx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.auth import mint_dev_token
from app.tables import Log, User
from tests.conftest import MakeUser
from tests.helpers import sign_in


def bearer(email: str, name: str = "", *, verified: bool = True) -> dict[str, str]:
    return {"Authorization": f"Bearer {mint_dev_token(email, name, verified=verified)}"}


async def test_the_first_request_creates_the_recruiter(
    client: AsyncClient, session: AsyncSession
) -> None:
    r = await client.get("/api/me", headers=bearer("riley@example.com", "Riley Morgan"))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user"]["email"] == "riley@example.com"
    assert me["user"]["name"] == "Riley Morgan"
    assert me["rules"]["approval"] == "every_message"
    assert me["rules"]["footer"]["name"] == "Riley Morgan"
    assert me["connections"] == []

    user = await session.scalar(select(User))
    assert user is not None and user.auth_id == "dev:riley@example.com"
    [created] = await session.scalars(select(Log).where(Log.verb == "user.created"))
    assert created.user_id == user.id


async def test_later_requests_find_the_same_row(client: AsyncClient, session: AsyncSession) -> None:
    first = (await client.get("/api/me", headers=bearer("riley@example.com"))).json()
    second = await client.get("/api/settings", headers=bearer("riley@example.com"))
    assert second.status_code == 200
    third = (await client.get("/api/me", headers=bearer("riley@example.com"))).json()
    assert first["user"]["id"] == third["user"]["id"]
    assert await session.scalar(select(func.count()).select_from(User)) == 1
    assert await session.scalar(select(func.count()).select_from(Log)) == 1


async def test_parallel_first_requests_create_one_row(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = bearer("riley@example.com")
    results = await asyncio.gather(
        *(client.get(path, headers=headers) for path in ["/api/me", "/api/searches"] * 3)
    )
    assert [r.status_code for r in results] == [200] * 6
    assert await session.scalar(select(func.count()).select_from(User)) == 1


async def test_the_email_follows_the_token(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user(email="sam@example.com", name="Sam Patel")
    token = mint_dev_token("sam@example.com", "Sam Patel")
    # Neon Auth changed the address: the sub stays, the email claim moves.
    claims = jwt.decode(token, options={"verify_signature": False})
    claims["email"] = "sam.patel@example.com"
    moved = jwt.encode(
        claims, auth.dev_private_key(), algorithm="EdDSA", headers={"kid": auth.dev_kid()}
    )
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {moved}"})
    assert r.json()["user"]["email"] == "sam.patel@example.com"
    stored = await session.get(User, user.id)
    assert stored is not None and stored.email == "sam.patel@example.com"
    [changed] = await session.scalars(select(Log).where(Log.verb == "user.email_changed"))
    assert changed.data == {"from": "sam@example.com", "to": "sam.patel@example.com"}


async def test_the_name_is_kept_once_the_row_exists(
    client: AsyncClient, make_user: MakeUser
) -> None:
    await make_user(email="sam@example.com", name="Sam Patel")
    r = await client.get("/api/me", headers=bearer("sam@example.com", "Someone Else"))
    assert r.json()["user"]["name"] == "Sam Patel"


async def test_an_unverified_address_is_refused(client: AsyncClient, session: AsyncSession) -> None:
    r = await client.get("/api/me", headers=bearer("new@example.com", verified=False))
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "email_not_verified"
    assert await session.scalar(select(func.count()).select_from(User)) == 0


async def test_no_token_is_unauthenticated(client: AsyncClient) -> None:
    r = await client.get("/api/me")
    assert r.status_code == 401
    assert r.json()["detail"] == {
        "code": "unauthenticated",
        "message": "Please sign in to continue.",
    }


async def test_signed_in_helper(client: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    sign_in(client, user)
    assert (await client.get("/api/me")).json()["user"]["id"] == str(user.id)


async def test_an_unreachable_neon_key_set_answers_503(client: AsyncClient) -> None:
    issuer = auth.neon_issuer()
    token = jwt.encode(
        {"iss": issuer, "aud": issuer, "sub": "neon-1", "exp": 2_000_000_000},
        Ed25519PrivateKey.generate(),
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get(auth.neon_jwks().url).mock(return_value=httpx.Response(503))
        r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "auth_unavailable"
