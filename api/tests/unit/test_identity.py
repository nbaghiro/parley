"""The Neon provider (`app.identity.Neon`) against a faked Neon Auth server, and the stand-in.

The fake (`tests/neon.py`) answers with the statuses, error codes and cookies the protocol
check recorded on `dev`, so these tests pin what the provider sends (the Origin, the session
cookie on its own, the bodies) and how it reads each answer, without calling Neon.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from app import identity
from app.identity import NEON_CHALLENGES, NEON_SESSION, Neon, StandIn
from app.settings import get_settings
from tests.neon import CODE, SESSION_SECONDS, FakeNeon


@pytest.fixture
def fake() -> Iterator[FakeNeon]:
    server = FakeNeon()
    with respx.mock(assert_all_called=False) as mock:
        server.mount(mock)
        yield server


def provider() -> Neon:
    return Neon(get_settings().neon_auth_url, identity.app_origin())


def cookie_names(request: httpx.Request) -> list[str]:
    raw = request.headers.get("cookie", "")
    return [part.strip().partition("=")[0] for part in raw.split(";") if part.strip()]


async def test_every_call_sends_the_app_origin(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    await provider().sign_in("avery@example.com", "correct horse")
    await provider().send_code("avery@example.com", "sign-in")
    assert {r.headers["origin"] for r in fake.requests} == {identity.app_origin()}


async def test_a_foreign_origin_is_unavailable_not_a_wrong_password(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    with pytest.raises(identity.Unavailable):
        await Neon(get_settings().neon_auth_url, "https://elsewhere.example").sign_in(
            "avery@example.com", "correct horse"
        )


async def test_sign_in_keeps_the_signed_cookie_value_and_its_expiry(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    new = await provider().sign_in("avery@example.com", "correct horse")
    assert new.token in fake.sessions
    assert "." in new.token  # the signed value, not the bare token from the JSON
    left = new.expires_at - datetime.now(UTC)
    assert timedelta(seconds=SESSION_SECONDS - 60) < left <= timedelta(seconds=SESSION_SECONDS)


async def test_one_persons_cookies_never_reach_anothers_request(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    fake.add("blake@example.com")
    await provider().sign_in("avery@example.com", "correct horse")
    await provider().sign_in("blake@example.com", "correct horse")
    assert all("cookie" not in r.headers for r in fake.requests)


async def test_a_wrong_password_and_an_unknown_address_raise_the_same(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    with pytest.raises(identity.WrongPassword):
        await provider().sign_in("avery@example.com", "wrong password")
    with pytest.raises(identity.WrongPassword):
        await provider().sign_in("nobody@example.com", "wrong password")


async def test_an_unverified_address_raises_not_verified(fake: FakeNeon) -> None:
    fake.add("avery@example.com", verified=False)
    with pytest.raises(identity.EmailNotVerified):
        await provider().sign_in("avery@example.com", "correct horse")


async def test_codes_verify_and_are_spent_after_three_wrong_tries(fake: FakeNeon) -> None:
    await provider().sign_up("Riley", "riley@example.com", "a fine password")
    for _ in range(3):
        with pytest.raises(identity.WrongCode):
            await provider().verify_email("riley@example.com", "000000")
    with pytest.raises(identity.TooManyAttempts):
        await provider().verify_email("riley@example.com", "000000")
    await provider().send_code("riley@example.com", "email-verification")
    new = await provider().verify_email("riley@example.com", CODE)
    assert new.token in fake.sessions


async def test_code_sign_in_and_reset(fake: FakeNeon) -> None:
    fake.add("avery@example.com")
    await provider().send_code("avery@example.com", "sign-in")
    assert (await provider().sign_in_with_code("avery@example.com", CODE)).token
    await provider().send_code("avery@example.com", "forget-password")
    await provider().reset_password("avery@example.com", CODE, "a new password")
    assert (await provider().sign_in("avery@example.com", "a new password")).token


@pytest.mark.parametrize(
    ("status", "code", "raised"),
    [
        (400, "OTP_EXPIRED", identity.CodeExpired),
        (400, "PASSWORD_TOO_LONG", identity.WeakPassword),
        (429, "", identity.Throttled),
        (400, "SOMETHING_NEW", identity.Unavailable),
        (500, "", identity.Unavailable),
        (502, "", identity.Unavailable),
    ],
)
async def test_other_answers_map_to_a_reason(
    status: int, code: str, raised: type[Exception]
) -> None:
    with respx.mock() as mock:
        mock.post(url__startswith=get_settings().neon_auth_url).mock(
            return_value=httpx.Response(status, json={"code": code} if code else None)
        )
        with pytest.raises(raised):
            await provider().reset_password("avery@example.com", "123456", "a new password")


async def test_an_unreachable_neon_is_unavailable() -> None:
    with respx.mock() as mock:
        mock.route(url__startswith=get_settings().neon_auth_url).mock(
            side_effect=httpx.ConnectError("refused")
        )
        with pytest.raises(identity.Unavailable):
            await provider().session("abc.def")


async def test_the_session_sends_only_neons_cookie_and_reads_the_jwt(fake: FakeNeon) -> None:
    account = fake.add("avery@example.com")
    cookie = fake.open(account)
    state = await provider().session(cookie)
    assert state is not None and not state.renewed
    assert state.jwt.count(".") == 2
    [request] = fake.requests
    assert cookie_names(request) == [NEON_SESSION]
    assert request.url.params["disableCookieCache"] == "true"


async def test_an_ended_session_is_none(fake: FakeNeon) -> None:
    assert await provider().session("gone.token") is None


async def test_a_renewal_is_reported_with_the_new_expiry(fake: FakeNeon) -> None:
    account = fake.add("avery@example.com")
    cookie = fake.open(account)
    fake.renew = True
    state = await provider().session(cookie)
    assert state is not None and state.renewed
    assert state.expires_at - datetime.now(UTC) > timedelta(days=6, hours=23)


async def test_without_a_jwt_header_the_token_endpoint_is_asked() -> None:
    base = get_settings().neon_auth_url
    with respx.mock() as mock:
        mock.get(f"{base}/get-session").mock(
            return_value=httpx.Response(
                200, json={"session": {"expiresAt": "2030-01-01T00:00:00.000Z"}, "user": {}}
            )
        )
        token = mock.get(f"{base}/token").mock(
            return_value=httpx.Response(200, json={"token": "a.b.c"})
        )
        state = await provider().session("abc.def")
    assert token.called and state is not None and state.jwt == "a.b.c"


async def test_sign_out_ends_the_session(fake: FakeNeon) -> None:
    cookie = fake.open(fake.add("avery@example.com"))
    await provider().sign_out(cookie)
    assert cookie not in fake.sessions
    assert fake.requests[-1].content == b"{}"


@pytest.mark.parametrize("name", NEON_CHALLENGES)
async def test_google_keeps_whichever_challenge_neon_sets(name: str) -> None:
    base = get_settings().neon_auth_url
    with respx.mock() as mock:
        route = mock.post(f"{base}/sign-in/social").mock(
            return_value=httpx.Response(
                200,
                json={"url": f"{base}/sign-in/social/init?token=t", "redirect": True},
                headers={"set-cookie": f"{name}=the-challenge; Max-Age=600; Path=/"},
            )
        )
        started = await provider().google_start("http://localhost:8030/api/auth/google/callback")
    assert started.challenge == "the-challenge"
    assert started.url.startswith(base)
    sent = route.calls.last.request
    assert b'"callbackURL"' in sent.content and b'"google"' in sent.content


async def test_google_trades_the_verifier_and_challenge_for_a_session(fake: FakeNeon) -> None:
    started = await provider().google_start("http://localhost:8030/api/auth/google/callback")
    [verifier] = fake.verifiers
    new = await provider().google_finish(verifier, started.challenge)
    assert new.token in fake.sessions
    request = fake.requests[-1]
    assert request.url.params["neon_auth_session_verifier"] == verifier
    assert set(cookie_names(request)) == set(NEON_CHALLENGES)


async def test_google_with_the_wrong_challenge_fails(fake: FakeNeon) -> None:
    await provider().google_start("http://localhost:8030/api/auth/google/callback")
    [verifier] = fake.verifiers
    with pytest.raises(identity.GoogleFailed):
        await provider().google_finish(verifier, "not-the-challenge")


async def test_google_with_a_stale_verifier_fails_rather_than_looking_unavailable(
    fake: FakeNeon,
) -> None:
    started = await provider().google_start("http://localhost:8030/api/auth/google/callback")
    with pytest.raises(identity.GoogleFailed):
        await provider().google_finish("not-a-verifier", started.challenge)


async def test_delete_user_reports_neons_refusal(fake: FakeNeon) -> None:
    account = fake.add("avery@example.com")
    cookie = fake.open(account)
    assert await provider().delete_user(cookie, account.id) is False
    fake.delete_enabled = True
    assert await provider().delete_user(cookie, account.id) is True
    assert "avery@example.com" not in fake.accounts


# --- the stand-in -------------------------------------------------------------------------------


async def test_the_stand_in_hashes_passwords() -> None:
    s = StandIn()
    await s.sign_up("Riley", "riley@example.com", "a fine password")
    stored = s.accounts["riley@example.com"].password
    assert stored is not None and "a fine password" not in stored


async def test_the_stand_in_leaves_an_existing_account_alone_on_sign_up() -> None:
    s = StandIn()
    await s.sign_up("Riley", "riley@example.com", "a fine password")
    s.accounts["riley@example.com"].verified = True
    sent = len(s.sent)
    await s.sign_up("Someone", "riley@example.com", "another password")
    assert len(s.sent) == sent
    assert (await s.sign_in("riley@example.com", "a fine password")).token
    with pytest.raises(identity.WrongPassword):
        await s.sign_in("riley@example.com", "another password")


async def test_the_stand_in_spends_a_code_after_three_wrong_tries() -> None:
    s = StandIn()
    await s.send_code("riley@example.com", "sign-in")
    for _ in range(3):
        with pytest.raises(identity.WrongCode):
            await s.sign_in_with_code("riley@example.com", "111111")
    with pytest.raises(identity.TooManyAttempts):
        await s.sign_in_with_code("riley@example.com", "111111")
    with pytest.raises(identity.WrongCode):
        await s.sign_in_with_code("riley@example.com", identity.STAND_IN_CODE)


async def test_the_stand_in_renews_a_session_a_day_in() -> None:
    s = StandIn()
    await s.send_code("riley@example.com", "sign-in")
    new = await s.sign_in_with_code("riley@example.com", identity.STAND_IN_CODE)
    state = await s.session(new.token)
    assert state is not None and not state.renewed
    s.sessions[new.token].expires_at -= timedelta(days=1, minutes=1)
    state = await s.session(new.token)
    assert state is not None and state.renewed
