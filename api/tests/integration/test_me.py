"""`GET /api/me` and auto-provisioning: the first request with a new token creates the
recruiter, and later ones find the same row."""

import asyncio

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, identity, signals
from app.auth import mint_dev_token
from app.providers import storage
from app.settings import get_settings
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Connection, Person, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in

ORIGIN = {"Origin": get_settings().app_url}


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
    assert me["rules"]["autonomy"] == "intros"
    assert me["user"]["billing"]["plan"] == "trial"
    assert me["user"]["paused_at"] is None
    assert me["rules"]["footer"]["name"] == "Riley Morgan"
    assert me["connections"] == []

    user = await session.scalar(select(User))
    assert user is not None
    assert user.auth_id == "dev:riley@example.com"
    # Signing up isn't something the Activity screen shows.
    assert await session.scalar(select(func.count()).select_from(Activity)) == 0


async def test_later_requests_find_the_same_row(client: AsyncClient, session: AsyncSession) -> None:
    first = (await client.get("/api/me", headers=bearer("riley@example.com"))).json()
    second = await client.get("/api/settings", headers=bearer("riley@example.com"))
    assert second.status_code == 200
    third = (await client.get("/api/me", headers=bearer("riley@example.com"))).json()
    assert first["user"]["id"] == third["user"]["id"]
    assert await session.scalar(select(func.count()).select_from(User)) == 1
    assert await session.scalar(select(func.count()).select_from(Activity)) == 0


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
    assert stored is not None
    assert stored.email == "sam.patel@example.com"


async def test_the_photo_follows_the_token(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user(email="sam@example.com", name="Sam Patel")
    r = await client.get("/api/me", headers=bearer("sam@example.com"))
    assert r.json()["user"]["image"] is None
    claims = jwt.decode(mint_dev_token("sam@example.com"), options={"verify_signature": False})
    claims["image"] = "https://lh3.googleusercontent.com/a/sam"
    signed = jwt.encode(
        claims, auth.dev_private_key(), algorithm="EdDSA", headers={"kid": auth.dev_kid()}
    )
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {signed}"})
    assert r.json()["user"]["image"] == "https://lh3.googleusercontent.com/a/sam"
    # A later token without one keeps the stored photo.
    r = await client.get("/api/me", headers=bearer("sam@example.com"))
    assert r.json()["user"]["image"] == "https://lh3.googleusercontent.com/a/sam"
    stored = await session.get(User, user.id)
    assert stored is not None
    assert stored.image == "https://lh3.googleusercontent.com/a/sam"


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


async def test_a_neon_token_sent_as_a_bearer_is_refused(client: AsyncClient) -> None:
    """Neon's JWTs come only through the session cookie now; as a bearer they're refused
    before the key set is even fetched."""
    issuer = auth.neon_issuer()
    token = jwt.encode(
        {"iss": issuer, "aud": issuer, "sub": "neon-1", "exp": 2_000_000_000},
        Ed25519PrivateKey.generate(),
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )
    with respx.mock(assert_all_called=False) as mock:
        jwks = mock.get(auth.neon_jwks().url).mock(return_value=httpx.Response(503))
        r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "unauthenticated"
    assert not jwks.called


async def test_deleting_the_account_removes_everything_and_stops_its_workflows(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    recorder = RecordingClient()
    signals.use_client(recorder)
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    other = await make_user(email="other@example.com")
    stored = storage.put(
        setup.user.id,
        name="jd.txt",
        content_type="text/plain",
        data=b"The role",
        pages=None,
        text="",
        search_id=setup.search.id,
    )
    await session.commit()
    user_id, search_id, candidate_id, other_id = setup.user.id, setup.search.id, c.id, other.id
    assert setup.connection is not None
    connection_id = setup.connection.id
    sign_in(client, setup.user)

    r = await client.delete("/api/me")
    assert r.status_code == 204, r.text
    session.expire_all()
    assert await session.get(User, user_id) is None
    owned = (Search.user_id, Candidate.user_id, Person.user_id, Connection.user_id)
    for column in (*owned, Activity.user_id):
        left = await session.scalar(select(func.count()).where(column == user_id))
        assert left == 0, column
    assert await session.get(User, other_id) is not None
    assert storage.read(user_id, stored.key) is None
    stopped = {(s.kind, s.workflow_id) for s in recorder.sent}
    assert ("terminate", signals.search_workflow(search_id)) in stopped
    assert ("terminate", signals.candidate_workflow(candidate_id)) in stopped
    assert ("terminate", signals.mailbox_workflow(connection_id)) in stopped
    assert ("unschedule", signals.day_workflow(user_id)) in stopped


async def _stand_in_session(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_stand_in", True)
    identity.use_identity(None)
    await client.post("/api/auth/code", json={"email": "casey@example.com"}, headers=ORIGIN)
    r = await client.post(
        "/api/auth/code/sign-in",
        json={"email": "casey@example.com", "code": "000000"},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    assert (await client.get("/api/me")).status_code == 200


async def _accounts(session: AsyncSession) -> int | None:
    session.expire_all()
    return await session.scalar(
        select(func.count()).select_from(User).where(User.email == "casey@example.com")
    )


async def test_a_request_while_the_account_is_deleted_cant_bring_it_back(
    client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _stand_in_session(client, monkeypatch)
    provider = identity.get_identity()
    deleting_identity, finish = asyncio.Event(), asyncio.Event()
    real = provider.delete_user

    async def slow(token: str | None, auth_id: str) -> bool:
        deleting_identity.set()
        await finish.wait()
        return await real(token, auth_id)

    monkeypatch.setattr(provider, "delete_user", slow)
    deleting = asyncio.create_task(client.delete("/api/me", headers=ORIGIN))
    await deleting_identity.wait()
    during = await client.get("/api/settings")
    finish.set()
    assert (await deleting).status_code == 204
    assert during.status_code == 401
    assert during.json()["detail"]["code"] == "unauthenticated"
    assert await _accounts(session) == 0
    assert (await client.get("/api/me")).status_code == 401
    assert await _accounts(session) == 0


async def test_a_deletion_that_fails_before_its_commit_leaves_the_account_usable(
    app: FastAPI, client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as browser:
        await _stand_in_session(browser, monkeypatch)

        files = {"file": ("jd.txt", b"Staff Engineer", "text/plain")}
        key = (await browser.post("/api/files", files=files, headers=ORIGIN)).json()["key"]
        local = storage.backend()
        assert isinstance(local, storage.LocalStorage)
        # A folder its files can't be removed from, as on a read-only disk.
        folder = (local.root / key).parent
        folder.chmod(0o555)
        try:
            r = await browser.delete("/api/me", headers=ORIGIN)
        finally:
            folder.chmod(0o755)
        assert r.status_code == 500
        assert await _accounts(session) == 1
        assert (await browser.get("/api/me")).status_code == 200
        assert (local.root / key).is_file()


async def test_an_account_whose_neon_identity_outlived_its_deletion_isnt_made_again_at_once(
    client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _stand_in_session(client, monkeypatch)
    provider = identity.get_identity()

    async def unreachable(token: str | None, auth_id: str) -> bool:
        raise identity.Unavailable("Neon Auth's database can't be reached")

    monkeypatch.setattr(provider, "delete_user", unreachable)
    assert (await client.delete("/api/me", headers=ORIGIN)).status_code == 204
    assert await _accounts(session) == 0
    await client.post("/api/auth/code", json={"email": "casey@example.com"}, headers=ORIGIN)
    again = await client.post(
        "/api/auth/code/sign-in",
        json={"email": "casey@example.com", "code": "000000"},
        headers=ORIGIN,
    )
    assert again.status_code == 503
    assert again.json()["detail"]["code"] == "auth_unavailable"
    assert await _accounts(session) == 0
