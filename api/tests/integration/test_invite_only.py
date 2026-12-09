"""Invite-only sign-up (`app.invites`): with INVITE_ONLY on, an address needs an invite, an
entry in INVITE_ALLOW or an existing account before Parley makes it an account."""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import invites
from app.auth import mint_dev_token
from app.identity import StandIn
from app.settings import get_settings
from app.tables import User
from tests.conftest import MakeUser
from tests.integration.test_sign_in import (
    CODE,
    PASSWORD,
    google_page,
    on_site,
    set_cookie,
    signed_up,
    stand_in,
    web,
)

__all__ = ["stand_in", "web"]


@pytest.fixture(autouse=True)
def invite_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "invite_only", True)
    monkeypatch.setattr(
        get_settings(), "invite_allow", frozenset({"naib@example.com", "@galleo.example"})
    )


async def users(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0


async def test_sign_up_without_an_invite_is_refused_before_neon(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    r = await web.post(
        "/api/auth/sign-up",
        json={"name": "Riley", "email": "riley@example.com", "password": PASSWORD},
    )
    assert r.status_code == 403 and r.json()["detail"]["code"] == "invite_only"
    # Neon was never asked: the address can't sign in with that password.
    r = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": PASSWORD}
    )
    assert r.status_code != 200 or r.json().get("next") != "signed-in"
    assert await users(session) == 0


async def test_an_invited_address_signs_up(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    await invites.invite(session, "Riley@Example.com")
    await signed_up(web, "riley@example.com")
    assert (await web.get("/api/me")).json()["user"]["email"] == "riley@example.com"


async def test_the_allow_list_takes_addresses_and_domains(
    web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web, "naib@example.com")
    web.cookies.clear()
    await signed_up(web, "ops@galleo.example")


async def test_a_code_sign_in_without_an_invite_opens_no_session(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    await web.post("/api/auth/code", json={"email": "sam@example.com"})
    r = await web.post("/api/auth/code/sign-in", json={"email": "sam@example.com", "code": CODE})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "invite_only"
    assert (await web.get("/api/me")).status_code == 401
    assert await users(session) == 0


async def test_google_without_an_invite_returns_to_sign_in(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    token = await google_page(web)
    r = await web.get(
        "/api/auth/stand-in/google/answer",
        params={"token": token, "answer": "approve", "email": "jo@example.com", "name": "Jo"},
    )
    r = await web.get(on_site(r.headers["location"]))
    assert r.status_code == 303 and r.headers["location"] == "/signin?error=invite_only"
    assert (await web.get("/api/me")).status_code == 401
    assert await users(session) == 0


async def test_existing_accounts_still_sign_in(client: AsyncClient, make_user: MakeUser) -> None:
    await make_user(email="sam@example.com", name="Sam Patel")
    token = mint_dev_token("sam@example.com", "Sam Patel")
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


async def test_a_first_request_without_an_invite_makes_no_account(
    client: AsyncClient, session: AsyncSession
) -> None:
    token = mint_dev_token("stranger@example.com", "Stranger")
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "invite_only"
    assert await users(session) == 0


async def test_a_request_alone_is_not_an_invite(client: AsyncClient, session: AsyncSession) -> None:
    await client.post("/api/invites", json={"email": "riley@example.com", "name": "Riley"})
    assert not await invites.may_join(session, "riley@example.com")
    await invites.invite(session, "riley@example.com")
    assert await invites.may_join(session, "riley@example.com")


async def test_sign_up_stays_open_without_the_setting(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "invite_only", False)
    r = await signed_up(web, "anyone@example.com")
    assert set_cookie(r) is not None
