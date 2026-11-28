"""Connecting Gmail (plan sections 6 and 9): the start route, the callback the web app posts
Google's answer to, reconnecting, and disconnecting. The fake Gmail skips the consent screen;
one test runs the real adapter against `respx`."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto, worker
from app.providers import gmail
from app.providers.fake_outreach import FakeGmail
from app.settings import Settings
from app.tables import Connection, Log
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def start(client: AsyncClient, return_to: str | None = None) -> str:
    params = {"return_to": return_to} if return_to else {}
    r = await client.get("/api/connections/gmail/start", params=params)
    assert r.status_code == 200, r.text
    url: str = r.json()["url"]
    return url


def query_of(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def finish(client: AsyncClient, url: str, **changes: str) -> dict[str, object]:
    """What the web app does on `/connect/gmail`: post what Google sent back to the API."""
    found = query_of(url)
    body: dict[str, str] = {k: found[k] for k in ("state", "code", "error") if k in found}
    body.update(changes)
    r = await client.post("/api/connections/gmail/callback", json=body)
    assert r.status_code == 200, r.text
    answer: dict[str, object] = r.json()
    return answer


async def test_connecting_saves_the_sealed_grant_and_comes_back(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    url = await start(client, "/settings?tab=email")
    assert url.startswith("http://localhost:8030/connect/gmail?")

    answer = await finish(client, url)
    assert answer == {
        "outcome": "connected",
        "reason": None,
        "location": "/settings?tab=email&gmail=connected",
    }

    row = await session.scalar(select(Connection).where(Connection.provider == "gmail"))
    assert row is not None and row.handle == "avery@example.com" and row.status == "ok"
    assert gmail.refresh_token_of(row.secret) == "fake-refresh-fake-gmail-ok"
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(row.secret)  # sealed for OAuth, not as a plain key
    listed = (await client.get("/api/connections")).json()
    assert [(c["provider"], c["handle"], c["status"]) for c in listed] == [
        ("gmail", "avery@example.com", "ok")
    ]
    assert "fake-refresh" not in str(listed)
    saved = await session.scalar(select(Log).where(Log.verb == "connection.saved"))
    assert saved is not None and saved.data == {"provider": "gmail", "replaced": False}


@pytest.mark.parametrize(
    ("changes", "location"),
    [
        ({"code": "fake-gmail-bad"}, "/settings?gmail=failed"),
        ({"code": "fake-noscope"}, "/settings?gmail=denied&reason=scope"),
        ({"code": "", "error": "access_denied"}, "/settings?gmail=denied&reason=access_denied"),
        ({"code": "", "error": "server_error"}, "/settings?gmail=failed&reason=server_error"),
    ],
)
async def test_what_comes_back_when_it_doesnt_connect(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    changes: dict[str, str],
    location: str,
) -> None:
    sign_in(client, await make_user())
    url = await start(client)
    answer = await finish(client, url, **changes)
    assert answer["location"] == location
    assert await session.scalar(select(Connection)) is None


async def test_a_forged_or_stale_state_connects_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, await make_user())
    url = await start(client, "https://evil.example/steal")
    state = query_of(url)["state"]
    answer = await finish(client, url, state=f"{state[:-2]}00")
    assert answer["location"] == "/settings?gmail=failed&reason=state"
    answer = await finish(client, url, state="")
    assert answer["location"] == "/settings?gmail=failed&reason=state"
    monkeypatch.setattr("app.routes.connections.time.time", lambda: 10**10)
    answer = await finish(client, url)
    assert answer["location"] == "/settings?gmail=failed&reason=expired"
    assert await session.scalar(select(Connection)) is None


async def test_the_dev_issuer_hands_out_an_expired_state_for_the_e2e_specs(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    state = (await client.get("/api/dev/gmail/expired-state")).json()["state"]
    r = await client.post(
        "/api/connections/gmail/callback", json={"state": state, "code": "fake-gmail-ok"}
    )
    assert r.json()["location"] == "/settings?gmail=failed&reason=expired"
    assert await session.scalar(select(Connection)) is None


async def test_a_consent_started_on_another_account_is_never_attached_to_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    # The attacker starts a flow on their own Parley account and sends the consent link to a
    # victim. The victim approves, so Google sends the victim's browser back with the code and
    # the attacker's state; the victim's browser carries the victim's sign-in.
    attacker = await make_user(email="mallory@example.com")
    victim = await make_user(email="avery@example.com")
    sign_in(client, attacker)
    url = await start(client)
    sign_in(client, victim)
    answer = await finish(client, url)
    assert answer["outcome"] == "failed" and answer["reason"] == "account"
    assert await session.scalar(select(Connection)) is None

    # Without the victim's sign-in there's no way in at all.
    client.headers.pop("Authorization", None)
    r = await client.post("/api/connections/gmail/callback", json=query_of(url))
    assert r.status_code == 401
    assert await session.scalar(select(Connection)) is None


async def test_a_state_works_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    url = await start(client)
    assert (await finish(client, url))["outcome"] == "connected"
    await client.delete("/api/connections/gmail")
    answer = await finish(client, url)
    assert answer["outcome"] == "failed" and answer["reason"] == "used"
    assert await session.scalar(select(Connection)) is None


async def test_an_offsite_return_path_falls_back_to_settings(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    for bad in ("https://evil.example/x", "//evil.example/x", "settings"):
        url = await start(client, bad)
        answer = await finish(client, url)
        assert answer["location"] == "/settings?gmail=connected"


async def test_reconnecting_resolves_the_notice_and_sends_what_was_waiting(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-revoked")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await worker.run_job(worker.SEND)
    await session.refresh(m)
    assert m.due_at is not None and m.due_at > datetime.now(UTC)
    raised = await session.scalar(select(Log).where(Log.verb == "notice.raised"))
    assert raised is not None

    url = await start(client)
    assert (await finish(client, url))["outcome"] == "connected"
    assert setup.connection is not None
    await session.refresh(setup.connection)
    assert setup.connection.status == "ok"
    [card] = (await client.get("/api/cards", params={"ref": f"notice:log:{raised.id}"})).json()
    assert card["resolved"] is True
    await session.refresh(m)
    assert m.due_at is not None and m.due_at <= datetime.now(UTC)
    await worker.run_job(worker.SEND)
    await session.refresh(m)
    assert m.status == "sent"


async def test_reconnecting_leaves_a_follow_up_approved_for_a_later_day_alone(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    # Under intro_only a follow-up is approved straight away for its day in the sequence.
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-revoked", approval="intro_only"
    )
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent_at = datetime.now(UTC) - timedelta(days=1)
    await outreach.message(session, setup, c, status="sent", sent_at=sent_at, thread_id="t-1")
    day = datetime.now(UTC) + timedelta(days=5)
    follow_up = await outreach.message(
        session, setup, c, status="approved", subject_line="Re: Hello", due_at=day
    )
    # And an intro to someone else that was held because Gmail stopped accepting the grant.
    other = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    intro = await outreach.message(session, setup, other, status="approved")
    await worker.run_job(worker.SEND)
    await session.refresh(intro)
    assert intro.status == "approved" and intro.due_at is not None
    assert intro.due_at > datetime.now(UTC)

    url = await start(client)
    assert (await finish(client, url, code="fake-gmail-ok"))["outcome"] == "connected"
    await session.refresh(follow_up)
    await session.refresh(intro)
    assert follow_up.due_at == day
    assert intro.due_at is not None and intro.due_at <= datetime.now(UTC)
    FakeGmail.sent.clear()
    await worker.run_job(worker.SEND)
    await session.refresh(follow_up)
    assert follow_up.status == "approved"
    assert [s.to for s in FakeGmail.sent] == ["Dan Ray <dan@x.example>"]
    FakeGmail.sent.clear()


async def test_disconnecting_revokes_and_removes_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    revoked: list[str] = []

    async def revoke(self: object, token: str) -> None:
        revoked.append(token)

    from app.providers.fake_outreach import FakeGmail

    monkeypatch.setattr(FakeGmail, "revoke", revoke)
    r = await client.delete("/api/connections/gmail")
    assert r.status_code == 204
    assert revoked == ["fake-refresh-ok"]
    assert await session.scalar(select(Connection)) is None


async def test_without_google_set_up_the_start_route_says_so(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, await make_user())
    off = Settings(fake_providers=False, google_client_id="", google_client_secret="")
    monkeypatch.setattr(gmail, "get_settings", lambda: off)
    r = await client.get("/api/connections/gmail/start")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "gmail_unavailable"


@respx.mock
async def test_the_google_adapter_end_to_end(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Settings(fake_providers=False, google_client_id="cid", google_client_secret="csecret")
    monkeypatch.setattr(gmail, "get_settings", lambda: real)
    sign_in(client, await make_user())
    url = await start(client)
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == gmail.AUTH_URL
    query = parse_qs(parts.query)
    assert query["client_id"] == ["cid"] and query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"] and query["login_hint"] == ["avery@example.com"]
    assert query["redirect_uri"] == ["http://localhost:8030/connect/gmail"]
    assert set(query["scope"][0].split()) == {"openid", "email", *gmail.SCOPES}

    token = respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(
            200,
            json={
                "access_token": "at-1",
                "refresh_token": "rt-1",
                "expires_in": 3599,
                "scope": " ".join(gmail.SCOPES),
            },
        )
    )
    respx.get(f"{gmail.API}/profile").mock(
        return_value=Response(200, json={"emailAddress": "Avery.Chen@Gmail.com"})
    )
    r = await client.post(
        "/api/connections/gmail/callback", json={"code": "real-code", "state": query["state"][0]}
    )
    assert r.json()["outcome"] == "connected"
    form = parse_qs(token.calls[0].request.content.decode())
    assert form["grant_type"] == ["authorization_code"] and form["code"] == ["real-code"]
    assert form["redirect_uri"] == ["http://localhost:8030/connect/gmail"]
    assert form["client_secret"] == ["csecret"]
    row = await session.scalar(select(Connection))
    assert row is not None and row.handle == "avery.chen@gmail.com"
    assert gmail.refresh_token_of(row.secret) == "rt-1"
