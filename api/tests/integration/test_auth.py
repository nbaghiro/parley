"""Sign-up, verification, sign-in, lockout, reset and sign-out, end to end over HTTP."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.db import get_sessionmaker
from app.log import subject
from app.mail import MemoryMailer
from app.settings import get_settings
from app.tables import Log, User
from tests.conftest import MakeUser
from tests.helpers import PASSWORD, sign_in


def link_token(outbox: MemoryMailer, path: str) -> str:
    _, email = outbox.sent[-1]
    match = re.search(rf"{path}\?token=(\S+)", email.text)
    assert match, email.text
    return match.group(1)


async def verbs(user_id: object) -> list[str]:
    async with get_sessionmaker()() as s:
        rows = await s.scalars(
            select(Log.verb).where(Log.subject == f"user:{user_id}").order_by(Log.created_at)
        )
        return list(rows)


async def test_signup_verify_and_land_signed_in(client: AsyncClient, outbox: MemoryMailer) -> None:
    r = await client.post(
        "/api/signup",
        json={"email": " Avery@Example.com ", "name": " Avery Chen ", "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    assert r.json() == {"email": "avery@example.com", "email_sent": True}
    assert "set-cookie" not in r.headers  # no session before the email is confirmed

    to, email = outbox.sent[0]
    assert to == "avery@example.com"
    assert f"{get_settings().app_url}/verify?token=" in email.text

    r = await client.post("/api/login", json={"email": "avery@example.com", "password": PASSWORD})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "email_not_verified"

    r = await client.post(
        "/api/verify", json={"token": link_token(outbox, "verify"), "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user"]["verified"] is True
    assert me["user"]["name"] == "Avery Chen"
    assert me["rules"]["footer"]["name"] == "Avery Chen"
    assert me["connections"] == []

    r = await client.get("/api/me")
    assert r.status_code == 200
    assert r.json()["user"]["email"] == "avery@example.com"
    assert await verbs(me["user"]["id"]) == ["user.signed_up", "email.verified"]


async def test_verifying_needs_the_password_the_account_was_created_with(
    client: AsyncClient, outbox: MemoryMailer
) -> None:
    """Someone signs up an address they don't own with a password they chose. The owner gets the
    email and clicks the link, but can't confirm the account without that password, so it never
    becomes theirs while the other person can still sign in."""
    r = await client.post(
        "/api/signup",
        json={"email": "victim@corp.example", "name": "Not Them", "password": "attacker-pass"},
    )
    assert r.status_code == 201
    token = link_token(outbox, "verify")

    # The link on its own is refused.
    r = await client.post("/api/verify", json={"token": token})
    assert r.status_code == 422

    # The owner doesn't know the password, so the link doesn't confirm or sign in.
    r = await client.post("/api/verify", json={"token": token, "password": "a-guess-at-it"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "wrong_password"
    assert "set-cookie" not in r.headers
    async with get_sessionmaker()() as s:
        user = await auth.user_by_email(s, "victim@corp.example")
        assert user is not None
        assert user.verified_at is None
    # The wrong password is logged, so it counts toward the lockout.
    assert await verbs(user.id) == ["user.signed_up", "login.failed"]

    # The attacker still can't sign in: the address was never confirmed.
    r = await client.post(
        "/api/login", json={"email": "victim@corp.example", "password": "attacker-pass"}
    )
    assert r.status_code == 403

    # The owner takes the address with a reset, which also confirms it and replaces the password.
    r = await client.post("/api/reset", json={"email": "victim@corp.example"})
    assert r.status_code == 202
    r = await client.post(
        "/api/reset", json={"token": link_token(outbox, "reset"), "password": "owners-own-pass"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["user"]["verified"] is True

    client.cookies.clear()
    r = await client.post(
        "/api/login", json={"email": "victim@corp.example", "password": "attacker-pass"}
    )
    assert r.status_code == 401
    # And the attacker's link is dead now that the password changed.
    r = await client.post("/api/verify", json={"token": token, "password": "attacker-pass"})
    assert r.status_code == 400
    assert "set-cookie" not in r.headers


async def test_wrong_passwords_on_the_verify_page_lock_the_address(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user(verified=False)
    token = auth.verify_token(user)
    for _ in range(auth.LOCKOUT_FAILURES):
        r = await client.post("/api/verify", json={"token": token, "password": "wrong-password"})
        assert r.status_code == 401
    r = await client.post("/api/verify", json={"token": token, "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["detail"]["code"] == "locked"
    assert "set-cookie" not in r.headers


async def test_signup_refuses_a_taken_address(client: AsyncClient, make_user: MakeUser) -> None:
    await make_user(email="avery@example.com")
    r = await client.post(
        "/api/signup", json={"email": "AVERY@example.com", "name": "A", "password": PASSWORD}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "email_taken"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "name": "A", "password": PASSWORD},
        {"email": "a@b.co", "name": "  ", "password": PASSWORD},
        {"email": "a@b.co", "name": "A", "password": "short"},
    ],
)
async def test_signup_validates(client: AsyncClient, body: dict[str, str]) -> None:
    assert (await client.post("/api/signup", json=body)).status_code == 422


async def test_signup_reports_when_the_mail_failed(
    client: AsyncClient, outbox: MemoryMailer
) -> None:
    outbox.fail = True
    r = await client.post(
        "/api/signup", json={"email": "a@b.co", "name": "A", "password": PASSWORD}
    )
    assert r.status_code == 201
    assert r.json()["email_sent"] is False


async def test_resend_verification_is_silent_about_accounts(
    client: AsyncClient, outbox: MemoryMailer, make_user: MakeUser
) -> None:
    await make_user(email="pending@x.co", verified=False)
    await make_user(email="done@x.co")
    for email in ("pending@x.co", "done@x.co", "nobody@x.co"):
        r = await client.post("/api/verify", json={"email": email})
        assert r.status_code == 202
        assert r.json() == {"status": "sent"}
    assert [to for to, _ in outbox.sent] == ["pending@x.co"]


async def test_bad_verify_token(client: AsyncClient) -> None:
    r = await client.post("/api/verify", json={"token": "nope", "password": PASSWORD})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "link_invalid"


async def test_verify_link_signs_in_only_on_the_click_that_confirms(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user(verified=False)
    token = auth.verify_token(user)
    r = await client.post("/api/verify", json={"token": token, "password": PASSWORD})
    assert r.status_code == 200
    assert auth.SESSION_COOKIE in r.headers.get("set-cookie", "")

    client.cookies.clear()
    r = await client.post("/api/verify", json={"token": token, "password": PASSWORD})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "already_verified"
    assert "set-cookie" not in r.headers
    assert (await client.get("/api/me")).status_code == 401
    assert await verbs(user.id) == ["email.verified"]


async def test_a_password_reset_retires_a_verify_link(
    client: AsyncClient, make_user: MakeUser
) -> None:
    """Verify, reset the password, then replay the old verify link: no session."""
    user = await make_user(verified=False)
    verify = auth.verify_token(user)
    assert (
        await client.post("/api/verify", json={"token": verify, "password": PASSWORD})
    ).status_code == 200

    r = await client.post(
        "/api/reset", json={"token": auth.reset_token(user), "password": "a-new-password"}
    )
    assert r.status_code == 200, r.text

    client.cookies.clear()
    r = await client.post("/api/verify", json={"token": verify, "password": PASSWORD})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "link_invalid"
    assert "set-cookie" not in r.headers


async def test_a_reset_before_verifying_retires_the_verify_link(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user(verified=False)
    verify = auth.verify_token(user)
    r = await client.post(
        "/api/reset", json={"token": auth.reset_token(user), "password": "a-new-password"}
    )
    assert r.status_code == 200, r.text
    client.cookies.clear()
    r = await client.post("/api/verify", json={"token": verify, "password": PASSWORD})
    assert r.status_code == 400
    assert "set-cookie" not in r.headers


async def test_ending_sessions_retires_a_verify_link(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user(verified=False)
    verify = auth.verify_token(user)
    async with get_sessionmaker()() as s:
        await s.execute(
            update(User).where(User.id == user.id).values(session_epoch=User.session_epoch + 1)
        )
        await s.commit()
    r = await client.post("/api/verify", json={"token": verify, "password": PASSWORD})
    assert r.status_code == 400
    assert "set-cookie" not in r.headers


async def test_expired_verify_token(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await make_user(verified=False)
    monkeypatch.setattr(get_settings(), "verify_ttl_minutes", -1)
    token = auth.verify_token(user)
    assert (
        await client.post("/api/verify", json={"token": token, "password": PASSWORD})
    ).status_code == 400


async def test_a_reset_token_is_not_a_verify_token(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user(verified=False)
    r = await client.post(
        "/api/verify", json={"token": auth.reset_token(user), "password": PASSWORD}
    )
    assert r.status_code == 400


async def test_login_sets_a_session_and_logout_clears_it(
    client: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    r = await client.post("/api/login", json={"email": "AVERY@example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{auth.SESSION_COOKIE}=")
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert r.json()["user"]["id"] == str(user.id)
    assert (await client.get("/api/me")).status_code == 200

    r = await client.post("/api/logout")
    assert r.status_code == 204
    assert (await client.get("/api/me")).status_code == 401
    assert "login.succeeded" in await verbs(user.id)


async def test_wrong_password_and_unknown_address_look_the_same(
    client: AsyncClient, make_user: MakeUser
) -> None:
    await make_user()
    wrong = await client.post(
        "/api/login", json={"email": "avery@example.com", "password": "nope-nope"}
    )
    unknown = await client.post("/api/login", json={"email": "who@x.co", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["detail"]["code"] == "invalid_credentials"


async def test_five_failures_lock_the_address(client: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    bad = {"email": "avery@example.com", "password": "wrong-password"}
    for _ in range(5):
        assert (await client.post("/api/login", json=bad)).status_code == 401

    r = await client.post("/api/login", json={"email": "avery@example.com", "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["detail"]["code"] == "locked"
    assert 0 < int(r.headers["Retry-After"]) <= 15 * 60
    # Locked attempts aren't counted, so they can't extend the lock.
    assert (await verbs(user.id)).count("login.failed") == 5


async def test_lock_expires_after_15_minutes(client: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    bad = {"email": "avery@example.com", "password": "wrong-password"}
    for _ in range(5):
        await client.post("/api/login", json=bad)
    async with get_sessionmaker()() as s:
        await s.execute(
            update(Log)
            .where(Log.subject == subject("user", user.id))
            .values(created_at=datetime.now(UTC) - timedelta(minutes=16))
        )
        await s.commit()
    r = await client.post("/api/login", json={"email": "avery@example.com", "password": PASSWORD})
    assert r.status_code == 200


async def test_a_successful_login_resets_the_count(
    client: AsyncClient, make_user: MakeUser
) -> None:
    await make_user()
    bad = {"email": "avery@example.com", "password": "wrong-password"}
    good = {"email": "avery@example.com", "password": PASSWORD}
    for _ in range(4):
        await client.post("/api/login", json=bad)
    assert (await client.post("/api/login", json=good)).status_code == 200
    for _ in range(4):
        await client.post("/api/login", json=bad)
    assert (await client.post("/api/login", json=good)).status_code == 200


async def test_password_reset_ends_other_sessions(
    client: AsyncClient, app: object, outbox: MemoryMailer, make_user: MakeUser
) -> None:
    user = await make_user()
    sign_in(client, user)
    old_cookie = client.cookies[auth.SESSION_COOKIE]

    r = await client.post("/api/reset", json={"email": "Avery@example.com"})
    assert r.status_code == 202
    token = link_token(outbox, "reset")
    assert outbox.sent[-1][1].subject == "Reset your Parley password"

    client.cookies.clear()
    r = await client.post("/api/reset", json={"token": token, "password": "a brand new password"})
    assert r.status_code == 200, r.text
    assert (await client.get("/api/me")).status_code == 200  # this session is signed in

    client.cookies.clear()
    client.cookies.set(auth.SESSION_COOKIE, old_cookie)
    assert (await client.get("/api/me")).status_code == 401  # the old one isn't

    client.cookies.clear()
    r = await client.post(
        "/api/login", json={"email": "avery@example.com", "password": "a brand new password"}
    )
    assert r.status_code == 200
    # The link only works once.
    again = await client.post("/api/reset", json={"token": token, "password": "another one!!"})
    assert again.status_code == 400
    assert "password.reset" in await verbs(user.id)


async def test_reset_request_is_silent_about_accounts(
    client: AsyncClient, outbox: MemoryMailer
) -> None:
    r = await client.post("/api/reset", json={"email": "nobody@x.co"})
    assert r.status_code == 202
    assert outbox.sent == []


async def test_reset_also_confirms_an_unverified_address(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user(verified=False)
    r = await client.post(
        "/api/reset", json={"token": auth.reset_token(user), "password": "new password 1"}
    )
    assert r.status_code == 200
    refreshed = await session.get(User, user.id)
    assert refreshed is not None and refreshed.verified_at is not None


async def test_tampered_cookie_is_refused(client: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    sign_in(client, user)
    value = client.cookies[auth.SESSION_COOKIE]
    client.cookies.set(auth.SESSION_COOKIE, value[:-4] + "AAAA")
    r = await client.get("/api/me")
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "unauthenticated"


async def test_throttles_per_ip_and_per_address(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "auth_throttles", True)
    first = await client.post("/api/reset", json={"email": "a@x.co"})
    second = await client.post("/api/reset", json={"email": "A@x.co"})
    assert first.status_code == 202
    assert second.status_code == 429
    assert second.json()["detail"]["code"] == "too_many_requests"

    codes = [
        (await client.post("/api/login", json={"email": "x@x.co", "password": "p"})).status_code
        for _ in range(31)
    ]
    assert codes[:30] == [401] * 30
    assert codes[30] == 429


async def test_signup_race_on_one_address_is_a_409_not_a_500(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    await make_user(email="avery@example.com")

    async def nobody(*args: object) -> None:
        return None  # as if the other sign-up hadn't committed when we looked

    monkeypatch.setattr(auth, "user_by_email", nobody)
    with pytest.raises(auth.EmailTaken):
        await auth.signup(session, email="avery@example.com", name="A", password=PASSWORD)
    # The session is still usable after the refused insert.
    assert await session.scalar(select(User.email)) == "avery@example.com"
