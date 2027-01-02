"""The development issuer's routes (`/api/dev/*`): on in tests, 404 when switched off."""

from datetime import UTC, datetime

import jwt
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, demo, sending
from app.activities import day
from app.activities.common import email_recruiter
from app.providers import fake_people
from app.settings import get_settings
from app.tables import Search, User
from app.workflows.shared import DayIn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def test_jwks_publishes_the_key_tokens_are_signed_with(client: AsyncClient) -> None:
    keys = (await client.get("/api/dev/jwks.json")).json()["keys"]
    assert [k["kid"] for k in keys] == [auth.dev_kid()]
    token = (await client.post("/api/dev/token", json={"email": "sam@example.com"})).json()
    key = jwt.PyJWK.from_dict(keys[0]).key
    claims = jwt.decode(token["token"], key, algorithms=["EdDSA"], audience=auth.DEV_ISSUER)
    assert claims["sub"] == "dev:sam@example.com"
    assert claims["emailVerified"] is True
    assert token["expires_in"] == 900


async def test_a_minted_token_signs_in_and_creates_the_recruiter(client: AsyncClient) -> None:
    r = await client.post("/api/dev/token", json={"email": " Riley@Example.com ", "name": "Riley"})
    assert r.status_code == 200, r.text
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    me = (await client.get("/api/me", headers=headers)).json()
    assert (me["user"]["email"], me["user"]["name"]) == ("riley@example.com", "Riley")


async def test_an_unverified_token_can_be_minted_and_is_refused(client: AsyncClient) -> None:
    r = await client.post("/api/dev/token", json={"email": "new@example.com", "verified": False})
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    assert (await client.get("/api/me", headers=headers)).status_code == 401


async def test_a_bad_address_is_refused(client: AsyncClient) -> None:
    for email in ("", "nobody", "a@b", "a b@example.com"):
        r = await client.post("/api/dev/token", json={"email": email})
        assert r.status_code == 422, email


async def test_accounts_lists_the_demo_stages(client: AsyncClient) -> None:
    rows = (await client.get("/api/dev/accounts")).json()
    assert [r["key"] for r in rows] == [
        "new",
        "drafting",
        "started",
        "active",
        "outreach",
        "replies",
        "wrapped",
    ]
    assert all(r["email"].endswith("@example.com") for r in rows)
    assert {r["lands"] for r in rows} == {"today", "search"}
    # Each has its own photo, bundled with the web app.
    assert {r["image"] for r in rows} == {f"/avatars/{r['key']}.jpg" for r in rows}


@pytest.mark.parametrize("stage", ["new", "drafting", "started", "active", "wrapped"])
async def test_a_fresh_account_per_stage(
    client: AsyncClient, session: AsyncSession, stage: str
) -> None:
    r = await client.post("/api/dev/accounts", json={"stage": stage})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["key"] == stage
    assert body["email"].startswith(f"e2e.{stage}.")
    headers = {"Authorization": f"Bearer {body['token']}"}
    me = (await client.get("/api/me", headers=headers)).json()
    assert me["user"]["email"] == body["email"]
    searches = (await client.get("/api/searches", headers=headers)).json()
    expected = {"new": 0, "drafting": 1, "started": 1, "active": 3, "wrapped": 2}[stage]
    assert len(searches) == expected
    user = await session.scalar(select(User).where(User.email == body["email"]))
    assert user is not None
    assert user.auth_id == auth.dev_sub(body["email"])


async def test_two_fresh_accounts_never_share_rows(
    client: AsyncClient, session: AsyncSession
) -> None:
    a = (await client.post("/api/dev/accounts", json={"stage": "active"})).json()
    b = (await client.post("/api/dev/accounts", json={"stage": "active"})).json()
    assert a["email"] != b["email"]
    assert await session.scalar(select(func.count()).select_from(Search)) == 6


async def test_a_fresh_account_without_a_seeded_summary_is_left_to_the_brief_job(
    client: AsyncClient, session: AsyncSession
) -> None:
    seeded = (await client.post("/api/dev/accounts", json={"stage": "active"})).json()
    bare = (await client.post("/api/dev/accounts", json={"stage": "active", "brief": False})).json()
    for account, has_summary in ((seeded, True), (bare, False)):
        headers = {"Authorization": f"Bearer {account['token']}"}
        today = (await client.get("/api/today", headers=headers)).json()
        assert (today["summary"] is not None) is has_summary, account["email"]

    # The day's run leaves the seeded account's brief alone and writes the bare one's.
    for account, writes in ((seeded, False), (bare, True)):
        user = await session.scalar(select(User).where(User.email == account["email"]))
        assert user is not None
        turn_id = await day.brief(DayIn(user_id=str(user.id), at=datetime.now(UTC)))
        assert (turn_id is not None) is writes, account["email"]


async def test_an_unknown_stage_is_refused(client: AsyncClient) -> None:
    r = await client.post("/api/dev/accounts", json={"stage": "locked"})
    assert r.status_code == 422


async def test_every_dev_route_is_404_when_the_issuer_is_off(
    client: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch, session: AsyncSession
) -> None:
    monkeypatch.setattr(get_settings(), "auth_dev_issuer", False)
    calls = [
        ("GET", "/api/dev/jwks.json", None),
        ("POST", "/api/dev/token", {"email": "sam@example.com"}),
        ("GET", "/api/dev/accounts", None),
        ("POST", "/api/dev/accounts", {"stage": "active"}),
        ("GET", "/api/dev/gmail/sent", None),
        ("GET", "/api/dev/gmail/expired-state", None),
        ("POST", "/api/dev/gmail/inbox", {"kind": "reply"}),
        ("POST", "/api/dev/brief", None),
        ("POST", "/api/dev/day", None),
        ("PUT", "/api/dev/people-search", {"mode": "on"}),
        ("PUT", "/api/dev/temporal", {"reachable": False}),
        ("PUT", "/api/dev/trial", {"ends_in_days": -1}),
    ]
    paths = {p for p in app.openapi()["paths"] if p.startswith("/api/dev/")}
    assert paths == {path for _, path, _ in calls}
    for method, path, body in calls:
        r = await client.request(method, path, json=body)
        assert r.status_code == 404, f"{method} {path}"
    assert await session.scalar(select(func.count()).select_from(User)) == 0

    # And a token minted while it was on no longer signs anyone in.
    token = auth.mint_dev_token("sam@example.com")
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_the_demo_stages_and_the_route_agree() -> None:
    assert [a.key for a in demo.ACCOUNTS] == [
        "new",
        "drafting",
        "started",
        "active",
        "outreach",
        "replies",
        "wrapped",
    ]


async def test_people_search_is_switched_per_account(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    sign_in(client, user)
    assert fake_people.mode_for(user.id) == "off"
    r = await client.put("/api/dev/people-search", json={"mode": "slow"})
    assert r.status_code == 200
    assert r.json() == {"mode": "slow"}
    assert fake_people.mode_for(user.id) == "slow"
    r = await client.put("/api/dev/people-search", json={"mode": "loud"})
    assert r.status_code == 422


async def test_gmail_sent_lists_what_the_fake_gmail_took_from_the_recruiter(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    assert (await sending.send_now(session, m.id)).outcome == "ready"
    assert await email_recruiter(session, setup.user, key="k", subject="News", body="A note.")
    sign_in(client, setup.user)

    r = await client.get("/api/dev/gmail/sent")
    assert r.status_code == 200
    note, intro = r.json()
    assert intro["to"] == "maya@lumenpay.example"
    assert intro["sender"] == "avery@example.com"
    assert intro["subject"] == "Senior Backend Engineer at Northwind"
    assert intro["text"].startswith("Hi Maya,")
    assert "100 King St W, Toronto ON" in intro["text"]
    assert intro["unsubscribe_url"] in intro["text"]
    assert intro["one_click"]
    assert intro["in_reply_to"] is None
    assert (intro["message_id"], intro["candidate_id"]) == (str(m.id), str(c.id))
    assert (note["to"], note["subject"]) == ("avery@example.com", "News")
    assert note["candidate_id"] is None

    other = await make_user(email="sam@example.com")
    sign_in(client, other)
    r = await client.get("/api/dev/gmail/sent")
    assert r.json() == []
