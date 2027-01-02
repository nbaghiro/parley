"""The sign-in routes (`app.routes.auth`) and cookie sessions (`app.auth`).

Most tests run on the in-memory stand-in (`AUTH_STAND_IN`), whose code is always `000000`.
The ones about Neon itself (down, refusing to delete a user) run the real provider against the
faked Neon server in `tests/neon.py`.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, identity, limits
from app.identity import StandIn
from app.observability import JsonFormatter, TextFormatter
from app.routes.auth import safe_return
from app.settings import get_settings
from app.tables import User
from tests.conftest import MakeUser
from tests.helpers import sign_in
from tests.neon import CODE as NEON_CODE
from tests.neon import FakeNeon

CODE = identity.STAND_IN_CODE
PASSWORD = "plum tree 42"


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> StandIn:
    monkeypatch.setattr(get_settings(), "auth_stand_in", True)
    provider = identity.stand_in()
    assert provider is not None
    return provider


@pytest.fixture
async def web(app: FastAPI, db: str) -> AsyncIterator[AsyncClient]:
    """A browser on the app's origin: it sends `Origin` and keeps cookies."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": auth.origin(get_settings().app_url)},
    ) as c:
        yield c


def set_cookie(r: Response, name: str = auth.SESSION_COOKIE) -> str | None:
    for header in r.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header
    return None


def on_site(location: str) -> str:
    """A path on this site, from an absolute URL on APP_URL or a path already (the stand-in's
    Google page answers with the callback's path)."""
    return location.removeprefix(auth.origin(get_settings().app_url))


async def signed_up(web: AsyncClient, email: str = "riley@example.com") -> Response:
    r = await web.post(
        "/api/auth/sign-up", json={"name": "Riley Morgan", "email": email, "password": PASSWORD}
    )
    assert r.json() == {"next": "code"}, r.text
    r = await web.post("/api/auth/verify", json={"email": email, "code": CODE})
    assert r.status_code == 200, r.text
    return r


async def test_sign_up_verify_and_use_the_session(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    r = await signed_up(web)
    assert r.json() == {
        "next": "signed-in",
        "user": {"email": "riley@example.com", "name": "Riley Morgan"},
    }
    assert ("email-verification", "riley@example.com") in stand_in.sent

    me = await web.get("/api/me")
    assert me.status_code == 200, me.text
    assert me.json()["user"]["email"] == "riley@example.com"
    user = await session.scalar(select(User))
    assert user is not None
    assert user.auth_id.startswith(identity.STAND_IN_PREFIX)


async def test_sign_up_again_on_an_unverified_address_sends_a_fresh_code(
    web: AsyncClient, stand_in: StandIn
) -> None:
    body = {"name": "Riley", "email": "riley@example.com", "password": PASSWORD}
    assert (await web.post("/api/auth/sign-up", json=body)).json() == {"next": "code"}
    assert (await web.post("/api/auth/sign-up", json=body)).json() == {"next": "code"}
    assert stand_in.sent.count(("email-verification", "riley@example.com")) == 2

    # With another password, the person is sent to sign in, and no code goes out.
    other = {**body, "password": "something else"}
    assert (await web.post("/api/auth/sign-up", json=other)).json() == {"next": "sign-in"}
    assert stand_in.sent.count(("email-verification", "riley@example.com")) == 2


async def test_sign_up_on_a_verified_address_answers_sign_in(
    web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web)
    web.cookies.clear()
    sessions = len(stand_in.sessions)
    body = {"name": "Riley", "email": "riley@example.com", "password": PASSWORD}
    r = await web.post("/api/auth/sign-up", json=body)
    assert r.json() == {"next": "sign-in"}
    assert set_cookie(r) is None
    # The session opened to tell the cases apart was closed again.
    assert len(stand_in.sessions) == sessions


async def test_sign_in_with_a_password(web: AsyncClient, stand_in: StandIn) -> None:
    await signed_up(web)
    web.cookies.clear()
    r = await web.post(
        "/api/auth/sign-in", json={"email": "Riley@Example.com", "password": PASSWORD}
    )
    assert r.json()["next"] == "signed-in"
    assert set_cookie(r) is not None
    assert (await web.get("/api/me")).status_code == 200


async def test_a_wrong_password_and_an_unknown_address_answer_alike(
    web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web)
    web.cookies.clear()
    wrong = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": "not it at all"}
    )
    unknown = await web.post(
        "/api/auth/sign-in", json={"email": "nobody@example.com", "password": "not it at all"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["detail"] == {
        "code": "wrong_password",
        "message": "That email and password don't match.",
    }


async def test_an_unverified_sign_in_gets_a_fresh_code(web: AsyncClient, stand_in: StandIn) -> None:
    body = {"name": "Riley", "email": "riley@example.com", "password": PASSWORD}
    await web.post("/api/auth/sign-up", json=body)
    r = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": PASSWORD}
    )
    assert r.json() == {"next": "verify", "user": None}
    assert set_cookie(r) is None
    assert stand_in.sent.count(("email-verification", "riley@example.com")) == 2
    r = await web.post("/api/auth/verify", json={"email": "riley@example.com", "code": CODE})
    assert r.json()["next"] == "signed-in"


async def test_a_short_password_is_refused_at_sign_up(web: AsyncClient, stand_in: StandIn) -> None:
    body = {"name": "Riley", "email": "riley@example.com", "password": "short"}
    assert (await web.post("/api/auth/sign-up", json=body)).status_code == 422
    assert stand_in.accounts == {}


async def test_the_code_routes_answer_the_same_for_any_address(
    web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web)
    web.cookies.clear()
    for path in ("/api/auth/code", "/api/auth/reset"):
        known = await web.post(path, json={"email": "riley@example.com"})
        unknown = await web.post(path, json={"email": "nobody@example.com"})
        assert known.status_code == unknown.status_code == 202
        assert known.json() == unknown.json()
        assert known.json()["next"] == "code"


async def test_sign_in_with_a_code(web: AsyncClient, stand_in: StandIn) -> None:
    await web.post("/api/auth/code", json={"email": "sam@example.com"})
    wrong = await web.post(
        "/api/auth/code/sign-in", json={"email": "sam@example.com", "code": "123456"}
    )
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "wrong_code"
    r = await web.post("/api/auth/code/sign-in", json={"email": "sam@example.com", "code": CODE})
    assert r.json()["next"] == "signed-in"
    assert (await web.get("/api/me")).json()["user"]["email"] == "sam@example.com"


async def test_too_many_wrong_codes(web: AsyncClient, stand_in: StandIn) -> None:
    await web.post("/api/auth/code", json={"email": "sam@example.com"})
    codes = []
    for _ in range(4):
        r = await web.post(
            "/api/auth/code/sign-in", json={"email": "sam@example.com", "code": "123456"}
        )
        codes.append(r.json()["detail"]["code"])
    assert codes == ["wrong_code"] * 3 + ["too_many_attempts"]


async def test_a_reset_signs_in_and_ends_the_other_sessions(
    app: FastAPI, web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web)
    assert (await web.get("/api/me")).status_code == 200

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": auth.origin(get_settings().app_url)},
    ) as phone:
        r = await phone.post("/api/auth/reset", json={"email": "riley@example.com"})
        assert r.status_code == 202
        r = await phone.post(
            "/api/auth/reset",
            json={"email": "riley@example.com", "code": CODE, "password": "a brand new one"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["next"] == "signed-in"
        assert (await phone.get("/api/me")).status_code == 200

    # The first session ended, even though its JWT was cached.
    r = await web.get("/api/me")
    assert r.status_code == 401
    assert "Max-Age=0" in (set_cookie(r) or "")
    r = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": PASSWORD}
    )
    assert r.status_code == 401


async def test_reset_needs_the_code_and_password_together(
    web: AsyncClient, stand_in: StandIn
) -> None:
    r = await web.post("/api/auth/reset", json={"email": "riley@example.com", "code": CODE})
    assert r.status_code == 422


async def test_no_password_reaches_a_log_line(
    web: AsyncClient, stand_in: StandIn, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await signed_up(web)
    await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": "wrong pw 1"}
    )
    await web.post("/api/auth/reset", json={"email": "riley@example.com"})
    await web.post(
        "/api/auth/reset",
        json={"email": "riley@example.com", "code": CODE, "password": "secret new pw 2"},
    )
    await web.post(
        "/api/auth/sign-up", json={"name": "R", "email": "x@example.com", "password": "short"}
    )
    assert caplog.records
    lines = [
        formatter.format(record)
        for record in caplog.records
        for formatter in (JsonFormatter(), TextFormatter())
    ]
    for secret in (PASSWORD, "wrong pw 1", "secret new pw 2"):
        assert not any(secret in line for line in lines), secret


async def test_the_cookie_flags(web: AsyncClient, stand_in: StandIn) -> None:
    r = await signed_up(web)
    header = set_cookie(r)
    assert header is not None
    parts = [p.strip() for p in header.split(";")]
    assert "HttpOnly" in parts
    assert "SameSite=Lax" in parts
    assert "Path=/" in parts
    assert "Secure" not in parts  # APP_URL is http://localhost in tests
    max_age = int(next(p for p in parts if p.startswith("Max-Age=")).split("=")[1])
    assert 7 * 24 * 3600 - 60 < max_age <= 7 * 24 * 3600


async def test_the_cookie_is_secure_on_https(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "session_cookie_secure", True)
    header = set_cookie(await signed_up(web))
    assert header is not None
    assert "; Secure" in header


async def test_a_dead_cookie_is_cleared(web: AsyncClient, stand_in: StandIn) -> None:
    web.cookies.set(auth.SESSION_COOKIE, "no-such-session")
    r = await web.get("/api/auth/session")
    assert r.status_code == 200
    assert r.json() == {"user": None, "expired": True}
    assert r.headers["cache-control"] == "no-store"
    header = set_cookie(r)
    assert header is not None
    assert "Max-Age=0" in header

    web.cookies.set(auth.SESSION_COOKIE, "no-such-session")
    r = await web.get("/api/me")
    assert r.status_code == 401
    assert "Max-Age=0" in (set_cookie(r) or "")


async def test_the_session_route(web: AsyncClient, stand_in: StandIn) -> None:
    assert (await web.get("/api/auth/session")).json() == {"user": None, "expired": False}
    await signed_up(web)
    r = await web.get("/api/auth/session")
    assert r.json() == {
        "user": {"email": "riley@example.com", "name": "Riley Morgan"},
        "expired": False,
    }


async def test_sign_out_ends_the_session(web: AsyncClient, stand_in: StandIn) -> None:
    await signed_up(web)
    token = web.cookies[auth.SESSION_COOKIE]
    r = await web.post("/api/auth/sign-out")
    assert r.status_code == 204
    assert "Max-Age=0" in (set_cookie(r) or "")
    assert token not in stand_in.sessions
    web.cookies.set(auth.SESSION_COOKIE, token)
    assert (await web.get("/api/me")).status_code == 401


async def test_a_renewed_session_carries_the_new_expiry(
    web: AsyncClient, stand_in: StandIn
) -> None:
    await signed_up(web)
    token = web.cookies[auth.SESSION_COOKIE]
    stand_in.sessions[token].expires_at -= timedelta(days=2)
    auth.reset_sessions()
    r = await web.get("/api/me")
    assert r.status_code == 200
    header = set_cookie(r)
    assert header is not None
    assert "Max-Age=604" in header


async def test_the_jwt_is_cached_between_requests(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    await signed_up(web)
    asked: list[str] = []
    original = stand_in.session

    async def counting(token: str) -> identity.SessionState | None:
        asked.append(token)
        return await original(token)

    monkeypatch.setattr(stand_in, "session", counting)
    for _ in range(3):
        assert (await web.get("/api/me")).status_code == 200
    assert asked == []


async def test_a_bearer_still_works_and_wins(
    client: AsyncClient, make_user: MakeUser, stand_in: StandIn
) -> None:
    user = await make_user()
    sign_in(client, user)
    client.cookies.set(auth.SESSION_COOKIE, "whatever")
    assert (await client.get("/api/me")).json()["user"]["id"] == str(user.id)


@pytest.fixture
def neon() -> Iterator[FakeNeon]:
    server = FakeNeon()
    with respx.mock(assert_all_called=False) as mock:
        server.mount(mock)
        yield server


async def test_neon_down_answers_503_not_a_sign_out(web: AsyncClient, neon: FakeNeon) -> None:
    neon.add("avery@example.com")
    r = await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    assert r.status_code == 200, r.text
    auth.reset_sessions()
    neon.down = True

    r = await web.get("/api/me")
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "auth_unavailable"
    assert set_cookie(r) is None  # the cookie stays

    r = await web.get("/api/auth/session")
    assert r.status_code == 503
    assert set_cookie(r) is None

    r = await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    assert r.status_code == 503

    neon.down = False
    assert (await web.get("/api/me")).status_code == 200


async def test_a_session_whose_jwt_isnt_one_reads_as_signed_out(
    web: AsyncClient, neon: FakeNeon
) -> None:
    neon.add("avery@example.com")
    r = await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    assert r.status_code == 200, r.text
    auth.reset_sessions()
    neon.bad_jwt = True

    r = await web.get("/api/me")

    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "unauthenticated"


async def test_signing_in_through_neon(
    web: AsyncClient, neon: FakeNeon, session: AsyncSession
) -> None:
    account = neon.add("avery@example.com")
    r = await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    assert r.json()["user"]["email"] == "avery@example.com"
    assert web.cookies[auth.SESSION_COOKIE] in neon.sessions
    assert (await web.get("/api/me")).status_code == 200
    user = await session.scalar(select(User))
    assert user is not None
    assert user.auth_id == account.id


async def test_the_origin_check(web: AsyncClient, stand_in: StandIn) -> None:
    await signed_up(web)
    allowed = await web.post("/api/settings/pause")
    assert allowed.status_code == 200, allowed.text

    foreign = await web.post("/api/settings/resume", headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert foreign.json()["detail"]["code"] == "bad_origin"

    del web.headers["Origin"]
    missing = await web.post("/api/settings/resume")
    assert missing.status_code == 403

    # Reading needs no Origin.
    assert (await web.get("/api/me")).status_code == 200


async def test_requests_without_the_cookie_skip_the_origin_check(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    sign_in(client, user)
    r = await client.post("/api/settings/pause", headers={"Origin": "https://elsewhere.example"})
    assert r.status_code == 200
    # The one-click unsubscribe from a mail provider carries no cookie and no Origin.
    r = await client.post("/u/not-a-token")
    assert r.status_code == 400


async def test_the_sign_in_routes_refuse_a_foreign_origin(
    client: AsyncClient, stand_in: StandIn
) -> None:
    r = await client.post(
        "/api/auth/code",
        json={"email": "sam@example.com"},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert stand_in.sent == []


async def test_trusted_origins_are_accepted(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trusted_origins", ("http://parley.localhost",))
    await signed_up(web)
    r = await web.post("/api/settings/pause", headers={"Origin": "http://parley.localhost"})
    assert r.status_code == 200


async def test_the_per_address_limit(web: AsyncClient, stand_in: StandIn) -> None:
    for _ in range(limits.PER_ADDRESS):
        r = await web.post("/api/auth/code", json={"email": "sam@example.com"})
        assert r.status_code == 202
    r = await web.post("/api/auth/code", json={"email": "Sam@Example.com"})
    assert r.status_code == 429
    assert r.json()["detail"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) > 0
    # Another address from the same place is still fine.
    assert (await web.post("/api/auth/code", json={"email": "kim@example.com"})).status_code == 202


async def test_the_per_ip_limit_covers_every_sign_in_route(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "by_ip", limits.Window(6))
    calls: list[tuple[str, dict[str, str]]] = [
        ("/api/auth/sign-up", {"name": "A", "email": "a@example.com", "password": PASSWORD}),
        ("/api/auth/verify", {"email": "b@example.com", "code": CODE}),
        ("/api/auth/sign-in", {"email": "c@example.com", "password": PASSWORD}),
        ("/api/auth/code", {"email": "d@example.com"}),
        ("/api/auth/code/sign-in", {"email": "e@example.com", "code": CODE}),
        ("/api/auth/reset", {"email": "f@example.com"}),
    ]
    for path, body in calls:
        assert (await web.post(path, json=body)).status_code != 429, path
    for path, body in calls:
        assert (await web.post(path, json=body)).status_code == 429, path
    r = await web.get("/api/auth/google", follow_redirects=False)
    assert r.headers["location"] == "/signin?error=rate_limited"


async def test_a_forged_forwarded_for_doesnt_reset_the_per_ip_limit(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The caller writes the left end of X-Forwarded-For, so a fresh value on every request
    mustn't buy a fresh window."""
    monkeypatch.setattr(limits, "by_ip", limits.Window(2))
    codes = []
    for n in range(3):
        r = await web.post(
            "/api/auth/code",
            json={"email": f"p{n}@example.com"},
            headers={"X-Forwarded-For": f"203.0.113.{n}, 10.0.0.1"},
        )
        codes.append(r.status_code)
    assert codes == [202, 202, 429]


async def test_the_limit_keys_on_the_trusted_header(
    web: AsyncClient, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "client_ip_header", "CF-Connecting-IP")
    monkeypatch.setattr(limits, "by_ip", limits.Window(1))

    async def send(ip: str, forwarded: str) -> int:
        r = await web.post(
            "/api/auth/code",
            json={"email": "sam@example.com"},
            headers={"CF-Connecting-IP": ip, "X-Forwarded-For": forwarded},
        )
        return r.status_code

    assert await send("198.51.100.7", "203.0.113.1") == 202
    assert await send("198.51.100.7", "203.0.113.2") == 429
    assert await send("198.51.100.8", "203.0.113.2") == 202


def test_uvicorn_doesnt_trust_every_forwarder() -> None:
    dockerfile = (Path(__file__).parents[2] / "Dockerfile").read_text()
    assert "--forwarded-allow-ips" not in dockerfile.split("CMD", 1)[1]
    assert "--no-proxy-headers" in dockerfile


def test_return_paths_stay_on_this_site() -> None:
    assert safe_return(None) == "/"
    assert safe_return("/searches/1?tab=people") == "/searches/1?tab=people"
    for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "evil", "/a\nb"):
        assert safe_return(bad) is None, bad


async def test_google_refuses_a_return_path_off_the_site(
    web: AsyncClient, stand_in: StandIn
) -> None:
    r = await web.get("/api/auth/google", params={"return": "//evil.example"})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "bad_return"


async def google_page(web: AsyncClient, return_to: str = "/today") -> str:
    r = await web.get("/api/auth/google", params={"return": return_to})
    assert r.status_code == 303
    for name in ("parley_google_state", "parley_google_challenge", "parley_google_return"):
        header = set_cookie(r, name)
        assert header is not None
        assert "HttpOnly" in header
        assert "Path=/api/auth/google" in header
    page = r.headers["location"]
    assert page.startswith("/api/auth/stand-in/google?token=")
    assert (await web.get(page)).status_code == 200
    return page.split("token=")[1]


async def test_google_signs_in_and_returns(web: AsyncClient, stand_in: StandIn) -> None:
    token = await google_page(web)
    r = await web.get(
        "/api/auth/stand-in/google/answer",
        params={"token": token, "answer": "approve", "email": "jo@example.com", "name": "Jo"},
    )
    assert r.status_code == 303
    # Back to the callback on whichever origin served the page, not necessarily APP_URL's.
    assert r.headers["location"].startswith("/api/auth/google/callback?state=")
    r = await web.get(on_site(r.headers["location"]))
    assert r.status_code == 303
    assert r.headers["location"] == "/today"
    assert set_cookie(r) is not None
    assert (await web.get("/api/me")).json()["user"]["email"] == "jo@example.com"


async def test_google_comes_back_to_a_trusted_origin_it_started_on(
    app: FastAPI, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opened on http://parley.localhost while APP_URL names localhost:8030, Google returns to
    parley.localhost, where its state and challenge cookies are. An untrusted host gets
    APP_URL's origin."""
    monkeypatch.setattr(get_settings(), "trusted_origins", ("http://parley.localhost",))
    for base, expected in (
        ("http://parley.localhost", "http://parley.localhost"),
        ("http://evil.example", auth.origin(get_settings().app_url)),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=base) as browser:
            r = await browser.get("/api/auth/google", params={"return": "/today"})
        [leg] = stand_in.google.values()
        stand_in.google.clear()
        assert leg.callback_url.startswith(f"{expected}/api/auth/google/callback?state="), r


async def test_google_comes_back_to_the_https_web_origin_behind_renders_proxy(
    app: FastAPI, stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Render uvicorn sees http and, through the web origin's /api rewrite, possibly the API's
    own host. The forwarded https headers, or the origin the web app names, pick the web
    origin from TRUSTED_ORIGINS; an origin off the list is ignored."""
    web_origin = "https://parley-web-x.onrender.com"
    monkeypatch.setattr(get_settings(), "trusted_origins", (web_origin,))
    app_origin = auth.origin(get_settings().app_url)
    for headers, params, expected in (
        ({"host": "parley-web-x.onrender.com", "x-forwarded-proto": "https"}, {}, web_origin),
        (
            {"host": "parley-api-x.onrender.com", "x-forwarded-proto": "https"},
            {"origin": web_origin},
            web_origin,
        ),
        (
            {"host": "parley-api-x.onrender.com", "x-forwarded-proto": "https"},
            {"origin": "https://evil.example"},
            app_origin,
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://api") as c:
            await c.get("/api/auth/google", params={"return": "/today", **params}, headers=headers)
        [leg] = stand_in.google.values()
        stand_in.google.clear()
        assert leg.callback_url.startswith(f"{expected}/api/auth/google/callback?state=")


async def test_google_cancelled(web: AsyncClient, stand_in: StandIn) -> None:
    token = await google_page(web)
    r = await web.get(
        "/api/auth/stand-in/google/answer", params={"token": token, "answer": "cancel"}
    )
    r = await web.get(on_site(r.headers["location"]))
    assert r.headers["location"] == "/signin?error=google_cancelled"
    assert set_cookie(r) is None


async def test_google_state_mismatch(web: AsyncClient, stand_in: StandIn) -> None:
    token = await google_page(web)
    r = await web.get(
        "/api/auth/stand-in/google/answer",
        params={"token": token, "answer": "approve", "email": "jo@example.com"},
    )
    # Another browser's state: the cookie this one holds doesn't match.
    web.cookies.set("parley_google_state", "someone-elses", path="/api/auth/google")
    r = await web.get(on_site(r.headers["location"]))
    assert r.headers["location"] == "/signin?error=google_failed"
    assert set_cookie(r) is None


async def test_a_code_sign_in_removes_a_strangers_unproven_password(
    web: AsyncClient, app: FastAPI, stand_in: StandIn
) -> None:
    """Someone signs up with another person's address and never enters the code. When the
    owner later signs in with a code, the stranger's password and name no longer work."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": auth.origin(get_settings().app_url)},
    ) as stranger:
        body = {"name": "Not Riley", "email": "riley@example.com", "password": "stranger pw 1"}
        assert (await stranger.post("/api/auth/sign-up", json=body)).json() == {"next": "code"}

        await web.post("/api/auth/code", json={"email": "riley@example.com"})
        r = await web.post(
            "/api/auth/code/sign-in", json={"email": "riley@example.com", "code": CODE}
        )
        assert r.json() == {
            "next": "signed-in",
            "user": {"email": "riley@example.com", "name": "riley"},
        }
        me = await web.get("/api/me")
        assert me.json()["user"]["name"] == "riley"

        r = await stranger.post(
            "/api/auth/sign-in", json={"email": "riley@example.com", "password": "stranger pw 1"}
        )
        assert r.status_code == 401
        assert set_cookie(r) is None
    assert stand_in.accounts["riley@example.com"].password is None
    # The owner's own session is the one left.
    assert (await web.get("/api/me")).status_code == 200


async def test_a_new_account_takes_the_browsers_time_zone_and_keeps_it(
    web: AsyncClient, stand_in: StandIn
) -> None:
    """The zone the browser names at its first sign-in starts the account's quiet hours and
    summary time. Later sign-ins from elsewhere leave it alone, and a name Python doesn't know
    falls back to the default."""
    web.headers["X-Time-Zone"] = "America/Vancouver"
    await signed_up(web)
    assert (await web.get("/api/me")).json()["rules"]["quiet_hours"]["tz"] == "America/Vancouver"

    web.cookies.clear()
    web.headers["X-Time-Zone"] = "America/Halifax"
    r = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": PASSWORD}
    )
    assert r.json()["next"] == "signed-in"
    assert (await web.get("/api/me")).json()["rules"]["quiet_hours"]["tz"] == "America/Vancouver"

    web.cookies.clear()
    web.headers["X-Time-Zone"] = "Mars/Olympus_Mons"
    await signed_up(web, "sam@example.com")
    assert (await web.get("/api/me")).json()["rules"]["quiet_hours"]["tz"] == "America/Toronto"


async def test_google_brings_the_browsers_time_zone_through_the_redirects(
    web: AsyncClient, stand_in: StandIn
) -> None:
    r = await web.get("/api/auth/google", params={"return": "/today", "zone": "America/Denver"})
    token = r.headers["location"].split("token=", 1)[1]
    r = await web.get(
        "/api/auth/stand-in/google/answer",
        params={"token": token, "answer": "approve", "email": "jo@example.com", "name": "Jo"},
    )
    r = await web.get(on_site(r.headers["location"]))
    assert r.headers["location"] == "/today"
    assert "Max-Age=0" in (set_cookie(r, "parley_google_zone") or "")
    assert (await web.get("/api/me")).json()["rules"]["quiet_hours"]["tz"] == "America/Denver"


async def test_google_removes_a_strangers_unproven_password(
    web: AsyncClient, stand_in: StandIn
) -> None:
    body = {"name": "Not Jo", "email": "jo@example.com", "password": "stranger pw 1"}
    await web.post("/api/auth/sign-up", json=body)
    token = await google_page(web)
    r = await web.get(
        "/api/auth/stand-in/google/answer",
        params={"token": token, "answer": "approve", "email": "jo@example.com", "name": "Jo"},
    )
    r = await web.get(on_site(r.headers["location"]))
    assert r.headers["location"] == "/today"
    assert stand_in.accounts["jo@example.com"].password is None
    web.cookies.clear()
    r = await web.post(
        "/api/auth/sign-in", json={"email": "jo@example.com", "password": "stranger pw 1"}
    )
    assert r.status_code == 401


async def test_a_strangers_sign_up_name_doesnt_survive_the_owners_password_reset(
    web: AsyncClient, app: FastAPI, stand_in: StandIn
) -> None:
    """Someone signs up with another person's address and a name of their choosing, and never
    enters the code. The owner is told the address has an account, resets the password and
    confirms the address: the account and its email footer carry the owner's address, not the
    stranger's name."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": auth.origin(get_settings().app_url)},
    ) as stranger:
        body = {"name": "Not Vic", "email": "vic@example.com", "password": "stranger pw 1"}
        assert (await stranger.post("/api/auth/sign-up", json=body)).json() == {"next": "code"}

    owner = {"name": "Vic Owner", "email": "vic@example.com", "password": "owner pw 12"}
    assert (await web.post("/api/auth/sign-up", json=owner)).json() == {"next": "sign-in"}
    await web.post("/api/auth/reset", json={"email": "vic@example.com"})
    r = await web.post(
        "/api/auth/reset",
        json={"email": "vic@example.com", "code": CODE, "password": "owner pw 12"},
    )
    assert r.json() == {"next": "verify", "user": None}
    r = await web.post("/api/auth/verify", json={"email": "vic@example.com", "code": CODE})
    assert r.json() == {"next": "signed-in", "user": {"email": "vic@example.com", "name": "vic"}}
    me = (await web.get("/api/me")).json()
    assert me["user"]["name"] == "vic"
    assert me["rules"]["footer"]["name"] == "vic"
    # The password the owner chose still signs in, and Neon Auth no longer holds the
    # stranger's name either, so it doesn't come back on the next sign-in.
    web.cookies.clear()
    r = await web.post(
        "/api/auth/sign-in", json={"email": "vic@example.com", "password": "owner pw 12"}
    )
    assert r.json() == {"next": "signed-in", "user": {"email": "vic@example.com", "name": "vic"}}
    assert stand_in.accounts["vic@example.com"].name == "vic"


async def test_neon_renames_a_strangers_sign_up_after_the_owners_reset(
    web: AsyncClient, neon: FakeNeon
) -> None:
    """On Neon the rename is Better Auth's `update-user`, sent with the session that the
    owner's confirmation opened."""
    stranger = {"name": "Not Vic", "email": "vic@example.com", "password": "stranger pw 1"}
    assert (await web.post("/api/auth/sign-up", json=stranger)).json() == {"next": "code"}
    await web.post("/api/auth/reset", json={"email": "vic@example.com"})
    r = await web.post(
        "/api/auth/reset",
        json={"email": "vic@example.com", "code": NEON_CODE, "password": "owner pw 12"},
    )
    assert r.json() == {"next": "verify", "user": None}
    r = await web.post("/api/auth/verify", json={"email": "vic@example.com", "code": NEON_CODE})
    assert r.json() == {"next": "signed-in", "user": {"email": "vic@example.com", "name": "vic"}}
    assert neon.accounts["vic@example.com"].name == "vic"
    renamed = [q for q in neon.requests if q.url.path.endswith("/update-user")]
    assert len(renamed) == 1
    assert json.loads(renamed[0].content) == {"name": "vic"}
    assert identity.NEON_SESSION in str(renamed[0].headers["cookie"])


async def test_a_sign_up_keeps_its_name_when_its_code_is_entered(
    web: AsyncClient, stand_in: StandIn
) -> None:
    """Without a reset in between, the name chosen at sign-up is the one the code confirms."""
    r = await signed_up(web)
    assert r.json()["user"] == {"email": "riley@example.com", "name": "Riley Morgan"}
    assert (await web.get("/api/me")).json()["rules"]["footer"]["name"] == "Riley Morgan"


async def test_a_code_sign_in_keeps_a_proven_password(web: AsyncClient, stand_in: StandIn) -> None:
    """An account whose address was proven at sign-up keeps its password when its owner signs
    in with a code instead."""
    await signed_up(web)
    web.cookies.clear()
    await web.post("/api/auth/code", json={"email": "riley@example.com"})
    r = await web.post("/api/auth/code/sign-in", json={"email": "riley@example.com", "code": CODE})
    assert r.json()["user"] == {"email": "riley@example.com", "name": "Riley Morgan"}
    web.cookies.clear()
    r = await web.post(
        "/api/auth/sign-in", json={"email": "riley@example.com", "password": PASSWORD}
    )
    assert r.json()["next"] == "signed-in"


async def test_neon_code_sign_in_removes_an_unproven_password(
    web: AsyncClient, neon: FakeNeon, session: AsyncSession, neon_auth_table: None
) -> None:
    account = neon.add("riley@example.com", "stranger pw 1", verified=False)
    old_session = "00000000-0000-0000-0000-000000000001"
    await session.execute(
        text("insert into neon_auth.\"user\" (id, email, name) values (:id, :email, 'Not Riley')"),
        {"id": account.id, "email": account.email},
    )
    await session.execute(
        text(
            'insert into neon_auth.account (id, "userId", "providerId", password) '
            "values (gen_random_uuid(), :id, 'credential', 'hash')"
        ),
        {"id": account.id},
    )
    await session.execute(
        text("insert into neon_auth.session (id, \"userId\", token) values (:s, :id, 'old')"),
        {"s": old_session, "id": account.id},
    )
    await session.commit()

    await web.post("/api/auth/code", json={"email": "riley@example.com"})
    r = await web.post(
        "/api/auth/code/sign-in", json={"email": "riley@example.com", "code": NEON_CODE}
    )
    assert r.status_code == 200, r.text
    assert r.json()["user"]["name"] == "riley"
    assert await session.scalar(text("select count(*) from neon_auth.account")) == 0
    assert await session.scalar(text("select count(*) from neon_auth.session")) == 0
    assert await session.scalar(text('select name from neon_auth."user"')) == "riley"


async def test_neon_keeps_the_session_that_proved_the_address(
    session: AsyncSession, neon_auth_table: None
) -> None:
    """The cookie is `<token>.<signature>`, URL-encoded; `neon_auth.session` holds the bare
    token, so that's the row left."""
    user_id = "00000000-0000-0000-0000-0000000000aa"
    await session.execute(
        text("insert into neon_auth.\"user\" (id, email) values (:id, 'a@example.com')"),
        {"id": user_id},
    )
    await session.execute(
        text(
            'insert into neon_auth.account (id, "userId", "providerId") values '
            "(gen_random_uuid(), :id, 'credential'), (gen_random_uuid(), :id, 'google')"
        ),
        {"id": user_id},
    )
    await session.execute(
        text(
            'insert into neon_auth.session (id, "userId", token) values '
            "(gen_random_uuid(), :id, 'keepme'), (gen_random_uuid(), :id, 'other')"
        ),
        {"id": user_id},
    )
    await session.commit()
    neon_ = identity.Neon(get_settings().neon_auth_url, identity.app_origin())
    assert await neon_.drop_unproven_password(user_id, "keepme.c2ln%2Bbg%3D%3D", "a") is True
    tokens = (await session.scalars(text("select token from neon_auth.session"))).all()
    assert tokens == ["keepme"]
    providers = (await session.scalars(text('select "providerId" from neon_auth.account'))).all()
    assert providers == ["google"]
    # Nothing left to remove the second time.
    assert await neon_.drop_unproven_password(user_id, "keepme.x", "a") is False


async def test_neon_code_sign_in_fails_closed_without_neon_auth(
    web: AsyncClient,
    neon: FakeNeon,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In production, when the `neon_auth` tables can't be reached, a first sign-in by code is
    refused rather than leaving a password nobody proved."""
    monkeypatch.setattr(get_settings(), "environment", "production")
    await web.post("/api/auth/code", json={"email": "riley@example.com"})
    r = await web.post(
        "/api/auth/code/sign-in", json={"email": "riley@example.com", "code": NEON_CODE}
    )
    assert r.status_code == 503
    assert "Max-Age=0" in (set_cookie(r) or "")
    assert neon.sessions == {}
    assert any("unproven password" in rec.getMessage() for rec in caplog.records)


async def test_neon_code_sign_in_without_neon_auth_warns_outside_production(
    web: AsyncClient, neon: FakeNeon, caplog: pytest.LogCaptureFixture
) -> None:
    await web.post("/api/auth/code", json={"email": "riley@example.com"})
    r = await web.post(
        "/api/auth/code/sign-in", json={"email": "riley@example.com", "code": NEON_CODE}
    )
    assert r.status_code == 200, r.text
    assert any("NEON_AUTH_DATABASE_URL" in rec.getMessage() for rec in caplog.records)


async def test_the_neon_auth_check_names_each_grant_the_role_lacks(
    session: AsyncSession, neon_auth_table: None
) -> None:
    role = f"parley_no_grants_{uuid.uuid4().hex[:8]}"
    conn = await session.connection()
    await conn.execute(text(f"create role {role}"))
    await conn.execute(text(f"grant usage on schema neon_auth to {role}"))
    await conn.execute(text(f"grant select, delete on neon_auth.account to {role}"))
    await conn.execute(text(f'grant select, update on neon_auth."user" to {role}'))
    try:
        assert await identity.neon_auth_problems(conn) == []
        await conn.execute(text(f"set role {role}"))
        problems = await identity.neon_auth_problems(conn)
        await conn.execute(text("reset role"))
    finally:
        await session.rollback()
    assert problems == [
        'the database role lacks SELECT, DELETE on neon_auth."session"',
        'the database role lacks DELETE on neon_auth."user"',
    ]


async def test_production_refuses_to_start_without_the_neon_auth_tables(db: str) -> None:
    with pytest.raises(RuntimeError, match=r'neon_auth."account" doesn\'t exist'):
        await identity.refuse_without_neon_auth()


async def test_production_starts_when_the_role_can_change_neon_auth(neon_auth_table: None) -> None:
    await identity.refuse_without_neon_auth()


async def test_the_stand_in_google_page_is_gone_without_the_stand_in(web: AsyncClient) -> None:
    r = await web.get("/api/auth/stand-in/google", params={"token": "x"})
    assert r.status_code == 404


@pytest.fixture
async def neon_auth_table(db: str, session: AsyncSession) -> AsyncIterator[None]:
    """The part of Neon's `neon_auth` tables the API edits, as they are on `dev`: the account
    row the deletion fallback removes, and the password and sessions `_proven` removes."""
    await session.execute(text("create schema if not exists neon_auth"))
    await session.execute(
        text(
            'create table if not exists neon_auth."user" '
            "(id uuid primary key, email text, name text)"
        )
    )
    await session.execute(
        text(
            "create table if not exists neon_auth.account (id uuid primary key, "
            '"userId" uuid references neon_auth."user"(id) on delete cascade, '
            '"providerId" text, password text)'
        )
    )
    await session.execute(
        text(
            "create table if not exists neon_auth.session (id uuid primary key, "
            '"userId" uuid references neon_auth."user"(id) on delete cascade, token text)'
        )
    )
    await session.commit()
    yield
    await session.execute(text("drop schema neon_auth cascade"))
    await session.commit()


async def test_deleting_a_stand_in_account(
    web: AsyncClient, stand_in: StandIn, session: AsyncSession
) -> None:
    await signed_up(web)
    r = await web.delete("/api/me")
    assert r.status_code == 204, r.text
    assert "Max-Age=0" in (set_cookie(r) or "")
    assert stand_in.accounts == {}
    assert stand_in.sessions == {}
    assert await session.scalar(select(func.count()).select_from(User)) == 0


@pytest.mark.parametrize("neon_refuses", [True, False])
async def test_deleting_a_neon_account(
    web: AsyncClient,
    neon: FakeNeon,
    session: AsyncSession,
    neon_auth_table: None,
    neon_refuses: bool,
) -> None:
    account = neon.add("avery@example.com")
    await session.execute(
        text('insert into neon_auth."user" (id, email) values (:id, :email)'),
        {"id": account.id, "email": account.email},
    )
    await session.commit()
    neon.delete_enabled = not neon_refuses
    r = await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    assert r.status_code == 200

    r = await web.delete("/api/me")
    assert r.status_code == 204, r.text
    assert "delete-user" in neon.paths()
    left = await session.scalar(text('select count(*) from neon_auth."user"'))
    # Refused: the fallback removed the row. Accepted: Neon deleted the account itself (the
    # fake doesn't share this table), so the fallback left it alone.
    assert left == (0 if neon_refuses else 1)
    assert await session.scalar(select(func.count()).select_from(User)) == 0


async def test_a_failed_fallback_still_deletes_the_parley_account(
    web: AsyncClient,
    neon: FakeNeon,
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without a `neon_auth` schema (a local database), the Parley account still goes, and the
    leftover Neon account is logged."""
    neon.add("avery@example.com")
    await web.post(
        "/api/auth/sign-in", json={"email": "avery@example.com", "password": "correct horse"}
    )
    r = await web.delete("/api/me")
    assert r.status_code == 204
    assert await session.scalar(select(func.count()).select_from(User)) == 0
    assert any("still there" in rec.getMessage() for rec in caplog.records)
