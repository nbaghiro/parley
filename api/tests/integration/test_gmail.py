"""`/api/connections` (`.docs/integrations.md` section 1), which is Gmail alone: People Data Labs,
Findymail and MillionVerifier run on Parley's own keys, so a recruiter has no key to save.
Connecting Gmail covers the start route, the callback the web app posts Google's answer to,
reconnecting, and disconnecting. The fake Gmail skips the consent screen; one test runs the real
adapter against `respx`."""

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.providers import gmail
from app.providers.fake_outreach import FakeGmail
from app.sending import send_now
from app.settings import get_settings
from app.signals import RecordingClient
from app.tables import Activity, Connection, Message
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
    assert row is not None
    assert row.handle == "avery@example.com"
    assert row.status == "ok"
    assert gmail.refresh_token_of(row.secret) == "fake-refresh-fake-gmail-ok"
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(row.secret)  # sealed for OAuth, not as a plain key
    listed = (await client.get("/api/connections")).json()
    assert [(c["provider"], c["handle"], c["status"]) for c in listed] == [
        ("gmail", "avery@example.com", "ok")
    ]
    assert "fake-refresh" not in str(listed)
    saved = await session.scalar(select(Activity).where(Activity.verb == "connection.connected"))
    assert saved is not None
    assert saved.data == {"provider": "gmail", "replaced": False}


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


async def test_a_forged_state_connects_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    url = await start(client, "https://evil.example/steal")
    state = query_of(url)["state"]
    answer = await finish(client, url, state=f"{state[:-2]}00")
    assert answer["location"] == "/settings?gmail=failed&reason=state"
    answer = await finish(client, url, state="")
    assert answer["location"] == "/settings?gmail=failed&reason=state"
    assert await session.scalar(select(Connection)) is None


async def test_an_expired_state_connects_nothing(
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
    assert answer["outcome"] == "failed"
    assert answer["reason"] == "account"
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
    assert answer["outcome"] == "failed"
    assert answer["reason"] == "used"
    assert await session.scalar(select(Connection)) is None


async def test_an_offsite_return_path_falls_back_to_settings(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    for bad in ("https://evil.example/x", "//evil.example/x", "settings"):
        url = await start(client, bad)
        answer = await finish(client, url)
        assert answer["location"] == "/settings?gmail=connected"


async def test_a_refused_grant_waits_in_needs_you_until_gmail_is_reconnected(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-revoked")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    outcome = await send_now(session, m.id)
    assert outcome.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved"
    assert m.due_at is not None
    assert m.due_at > datetime.now(UTC)
    assert setup.connection is not None
    await session.refresh(setup.connection)
    assert setup.connection.status == "failed"
    assert setup.connection.failure
    needs = (await client.get("/api/needs")).json()
    [group] = [g for g in needs["groups"] if g["key"] == "connections"]
    [item] = group["items"]
    assert item["key"] == "connection:connection:gmail"
    assert item["data"]["status"] == "failed"
    assert item["data"]["name"] == "Gmail"

    url = await start(client)
    assert (await finish(client, url))["outcome"] == "connected"
    fixed = await session.get(Connection, setup.connection.id, populate_existing=True)
    assert fixed is not None
    assert fixed.status == "ok"
    assert fixed.failure is None
    assert (await client.get("/api/needs/count")).json()["total"] == 0
    [signal] = sent.named("reconnected")
    assert signal.workflow_id == f"mailbox:{setup.connection.id}"
    # The held email's sequence is told, so it's tried now rather than when its hold runs out.
    [woken] = sent.named("rules_changed")
    assert woken.workflow_id == f"candidate:{c.id}"
    m.due_at = datetime.now(UTC)
    await session.commit()
    assert (await send_now(session, m.id)).outcome == "ready"
    sent_now = await session.get(Message, m.id, populate_existing=True)
    assert sent_now is not None
    assert sent_now.status == "sent"


async def test_connecting_gmail_starts_its_mailbox_workflow(
    client: AsyncClient, make_user: MakeUser, sent: RecordingClient
) -> None:
    sign_in(client, await make_user())
    url = await start(client)
    assert (await finish(client, url))["outcome"] == "connected"
    [started] = sent.named("MailboxWorkflow")
    assert started.kind == "start"
    assert started.workflow_id.startswith("mailbox:")


async def test_disconnecting_revokes_and_removes_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    r = await client.delete("/api/connections/gmail")
    assert r.status_code == 204
    assert FakeGmail.revoked == ["fake-refresh-ok"]
    assert await session.scalar(select(Connection)) is None


async def test_without_google_set_up_the_start_route_says_so(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, await make_user())
    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", settings.fake_providers - {"gmail"})
    r = await client.get("/api/connections/gmail/start")
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "gmail_unavailable"


async def test_gmail_comes_back_to_the_allowed_web_origin_it_started_on(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    web_origin = "https://parley-web-x.onrender.com"
    monkeypatch.setattr(get_settings(), "trusted_origins", (web_origin,))
    sign_in(client, await make_user())
    r = await client.get("/api/connections/gmail/start", params={"origin": web_origin})
    assert r.json()["url"].startswith(f"{web_origin}/connect/gmail?")
    r = await client.get("/api/connections/gmail/start", params={"origin": "https://evil.example"})
    assert r.json()["url"].startswith(f"{get_settings().app_url}/connect/gmail?")


@respx.mock
async def test_the_google_adapter_end_to_end(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", settings.fake_providers - {"gmail"})
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "csecret")
    monkeypatch.setattr(settings, "trusted_origins", ("https://parley-web-x.onrender.com",))
    sign_in(client, await make_user())
    r = await client.get(
        "/api/connections/gmail/start", params={"origin": "https://parley-web-x.onrender.com"}
    )
    url = r.json()["url"]
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == gmail.AUTH_URL
    query = parse_qs(parts.query)
    assert query["client_id"] == ["cid"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["login_hint"] == ["avery@example.com"]
    assert query["redirect_uri"] == ["https://parley-web-x.onrender.com/connect/gmail"]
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
    assert form["grant_type"] == ["authorization_code"]
    assert form["code"] == ["real-code"]
    # The code is exchanged with the redirect the consent screen was sent with.
    assert form["redirect_uri"] == ["https://parley-web-x.onrender.com/connect/gmail"]
    assert form["client_secret"] == ["csecret"]
    row = await session.scalar(select(Connection))
    assert row is not None
    assert row.handle == "avery.chen@gmail.com"
    assert gmail.refresh_token_of(row.secret) == "rt-1"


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
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "not_found"
    r = await client.delete("/api/connections/pdl")
    assert r.status_code == 422
