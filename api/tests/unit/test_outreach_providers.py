"""The Findymail, MillionVerifier and Gmail adapters against `respx`, and the in-process fakes
tests and `make e2e` use. Nothing calls a provider."""

import base64
import json

import httpx
import pytest
import respx
from httpx import Response

from app.providers import findymail, gmail, millionverifier
from app.providers.fake_outreach import FakeFindymail, FakeGmail, FakeMillionVerifier
from app.providers.people import ProviderError

FIND_LINKEDIN = f"{findymail.BASE}/search/linkedin"
FIND_NAME = f"{findymail.BASE}/search/name"


@respx.mock
async def test_findymail_by_profile_then_by_name() -> None:
    by_profile = respx.post(FIND_LINKEDIN).mock(
        return_value=Response(200, json={"contact": {"email": "Maya@LumenPay.example"}})
    )
    found = await findymail.FindymailProvider("fm-key").find(
        name="Maya Okafor", company="Lumen Pay", linkedin="https://www.linkedin.com/in/maya"
    )
    assert found == findymail.FoundEmail("maya@lumenpay.example", "findymail")
    request = by_profile.calls[0].request
    assert request.headers["authorization"] == "Bearer fm-key"
    assert json.loads(request.content) == {"linkedin_url": "https://www.linkedin.com/in/maya"}

    by_name = respx.post(FIND_NAME).mock(return_value=Response(200, json={"contact": {}}))
    assert (
        await findymail.FindymailProvider("k").find(
            name="Dan Ray", company="Brightledger", linkedin=None
        )
        is None
    )
    assert json.loads(by_name.calls[0].request.content) == {
        "name": "Dan Ray",
        "domain": "Brightledger",
    }
    # Nothing to search with: no request.
    assert await findymail.FindymailProvider("k").find(name="", company="", linkedin=None) is None


@respx.mock
async def test_findymail_keeps_any_address_and_reports_failures() -> None:
    adapter = findymail.FindymailProvider("k")
    respx.post(FIND_NAME).mock(
        return_value=Response(200, json={"contact": {"email": "Maya@Gmail.com"}})
    )
    found = await adapter.find(name="Maya Okafor", company="Lumen", linkedin=None)
    assert found == findymail.FoundEmail("maya@gmail.com", "findymail")
    respx.post(FIND_NAME).mock(return_value=Response(404, json={"error": "not found"}))
    assert await adapter.find(name="Maya Okafor", company="Lumen", linkedin=None) is None
    respx.post(FIND_NAME).mock(return_value=Response(401))
    with pytest.raises(ProviderError) as refused:
        await adapter.find(name="Maya Okafor", company="Lumen", linkedin=None)
    assert refused.value.rejected
    assert str(refused.value) == "Findymail: answered 401"
    respx.post(FIND_NAME).mock(return_value=Response(503))
    with pytest.raises(ProviderError) as down:
        await adapter.find(name="Maya Okafor", company="Lumen", linkedin=None)
    assert not down.value.rejected
    # An answer Findymail charged for but Parley can't read isn't "no email".
    for unreadable in (Response(200, text="<html>"), Response(200, json=["maya@lumen.example"])):
        respx.post(FIND_NAME).mock(return_value=unreadable)
        with pytest.raises(ProviderError):
            await adapter.find(name="Maya Okafor", company="Lumen", linkedin=None)


@pytest.mark.parametrize(
    ("answer", "result"),
    [
        ("ok", "verified"),
        ("catch_all", "risky"),
        ("unknown", "risky"),
        ("invalid", "invalid"),
        ("disposable", "invalid"),
    ],
)
@respx.mock
async def test_millionverifier_results(answer: str, result: str) -> None:
    route = respx.get(millionverifier.BASE).mock(
        return_value=Response(200, json={"email": "a@b.example", "result": answer, "error": ""})
    )
    found = await millionverifier.MillionVerifierProvider("mv").verify("a@b.example")
    assert (found.result, found.detail) == (result, answer)
    params = route.calls[0].request.url.params
    assert params["api"] == "mv"
    assert params["email"] == "a@b.example"


@respx.mock
async def test_millionverifier_failures_never_read_as_invalid() -> None:
    adapter = millionverifier.MillionVerifierProvider("mv")
    for response in (
        Response(200, json={"result": "error", "error": ""}),
        Response(200, json={"result": "", "error": "Invalid API key"}),
        Response(500),
    ):
        respx.get(millionverifier.BASE).mock(return_value=response)
        with pytest.raises(ProviderError):
            await adapter.verify("a@b.example")


@respx.mock
async def test_gmail_sends_with_a_refreshed_token_and_caches_it() -> None:
    token = respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "at", "expires_in": 3600})
    )
    send = respx.post(f"{gmail.API}/messages/send").mock(
        return_value=Response(200, json={"id": "m1", "threadId": "t1"})
    )
    client = gmail.GoogleGmail("cid", "secret")
    sent = await client.send("rt", b"Subject: hi\r\n\r\nbody", thread_id="t0")
    assert sent == gmail.Sent("m1", "t1")
    body = json.loads(send.calls[0].request.content)
    assert body["threadId"] == "t0"
    assert base64.urlsafe_b64decode(body["raw"]) == b"Subject: hi\r\n\r\nbody"
    assert send.calls[0].request.headers["authorization"] == "Bearer at"
    await client.send("rt", b"x", thread_id=None)
    assert token.call_count == 1  # the access token was reused


@pytest.mark.parametrize(
    ("status", "body", "auth", "transient", "unconfirmed"),
    [
        (401, {"error": {"status": "UNAUTHENTICATED"}}, True, False, False),
        (403, {"error": {"status": "PERMISSION_DENIED"}}, True, False, False),
        (429, {"error": {"status": "RESOURCE_EXHAUSTED"}}, False, True, False),
        # A 5xx after the request reached Gmail doesn't say it wasn't sent: never retried.
        (503, {}, False, False, True),
        (500, {}, False, False, True),
        (400, {"error": {"status": "INVALID_ARGUMENT"}}, False, False, False),
    ],
)
@respx.mock
async def test_gmail_send_errors(
    status: int, body: dict[str, object], auth: bool, transient: bool, unconfirmed: bool
) -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, json={"access_token": "at"}))
    respx.post(f"{gmail.API}/messages/send").mock(return_value=Response(status, json=body))
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert (e.value.auth, e.value.transient, e.value.unconfirmed) == (auth, transient, unconfirmed)


def _google_error(code: int, reason: str, message: str, status: str | None) -> dict[str, object]:
    """An error body the way Gmail's API writes one."""
    error: dict[str, object] = {
        "code": code,
        "message": message,
        "errors": [{"message": message, "domain": "usageLimits", "reason": reason}],
    }
    if status is not None:
        error["status"] = status
    return {"error": error}


USER_RATE = "User-rate limit exceeded.  Retry after 2026-11-28T18:00:00.000Z"
DAILY = "Daily Limit Exceeded. The quota will be reset at midnight Pacific Time (PT)."


@pytest.mark.parametrize(
    ("body", "auth", "limit"),
    [
        # Gmail sends a quota as a 403, often with `status: PERMISSION_DENIED`. Reconnecting
        # wouldn't fix it, so it's a limit to wait out, never a lost permission.
        (
            _google_error(403, "userRateLimitExceeded", USER_RATE, "PERMISSION_DENIED"),
            False,
            "rate",
        ),
        (_google_error(403, "userRateLimitExceeded", USER_RATE, None), False, "rate"),
        (_google_error(403, "rateLimitExceeded", "Rate Limit Exceeded", None), False, "rate"),
        (_google_error(403, "dailyLimitExceeded", DAILY, "PERMISSION_DENIED"), False, "daily"),
        (_google_error(403, "dailyLimitExceeded", DAILY, None), False, "daily"),
        (_google_error(403, "quotaExceeded", "Quota exceeded", None), False, "daily"),
        # A real missing permission is still one.
        (
            {
                "error": {
                    "code": 403,
                    "message": "Request had insufficient authentication scopes.",
                    "errors": [
                        {
                            "message": "Insufficient Permission",
                            "domain": "global",
                            "reason": "insufficientPermissions",
                        }
                    ],
                    "status": "PERMISSION_DENIED",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                            "reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
                            "domain": "googleapis.com",
                        }
                    ],
                }
            },
            True,
            None,
        ),
        (
            {"error": {"code": 403, "message": "Forbidden", "status": "PERMISSION_DENIED"}},
            True,
            None,
        ),
    ],
)
@respx.mock
async def test_gmail_403s_tell_a_quota_from_a_lost_permission(
    body: dict[str, object], auth: bool, limit: str | None
) -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, json={"access_token": "at"}))
    respx.post(f"{gmail.API}/messages/send").mock(return_value=Response(403, json=body))
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert (e.value.auth, e.value.limit) == (auth, limit)
    assert e.value.transient is (limit is not None)
    assert not e.value.unconfirmed


@respx.mock
async def test_a_429_is_a_rate_limit() -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, json={"access_token": "at"}))
    respx.post(f"{gmail.API}/messages/send").mock(
        return_value=Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})
    )
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert (e.value.limit, e.value.transient, e.value.auth) == ("rate", True, False)


@pytest.mark.parametrize(
    ("error", "transient", "unconfirmed"),
    [
        # Never got a connection: Gmail can't have seen it, so it's safe to try again.
        (httpx.ConnectError("refused"), True, False),
        (httpx.ConnectTimeout("slow"), True, False),
        (httpx.PoolTimeout("busy"), True, False),
        # The request may have reached Gmail: never sent again.
        (httpx.ReadTimeout("no answer"), False, True),
        (httpx.WriteTimeout("stalled"), False, True),
        (httpx.RemoteProtocolError("dropped"), False, True),
        (httpx.ReadError("reset"), False, True),
    ],
)
@respx.mock
async def test_gmail_send_network_failures(
    error: Exception, transient: bool, unconfirmed: bool
) -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, json={"access_token": "at"}))
    respx.post(f"{gmail.API}/messages/send").mock(side_effect=error)
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert (e.value.transient, e.value.unconfirmed) == (transient, unconfirmed)


@respx.mock
async def test_a_send_answer_gmail_cant_read_is_unconfirmed() -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, json={"access_token": "at"}))
    respx.post(f"{gmail.API}/messages/send").mock(return_value=Response(200, text="<html>"))
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert e.value.unconfirmed
    assert not e.value.transient


@respx.mock
async def test_a_token_endpoint_timeout_is_retried() -> None:
    respx.post(gmail.TOKEN_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    send = respx.post(f"{gmail.API}/messages/send")
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt", b"x", thread_id=None)
    assert e.value.transient
    assert not e.value.unconfirmed
    assert send.call_count == 0


@respx.mock
async def test_a_revoked_refresh_token_is_an_auth_error() -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(gmail.GmailError) as e:
        await gmail.GoogleGmail("cid", "secret").send("rt-gone", b"x", thread_id=None)
    assert e.value.auth


@respx.mock
async def test_token_and_profile_answers_gmail_cant_read_are_gmail_errors() -> None:
    respx.post(gmail.TOKEN_URL).mock(return_value=Response(200, text="<html>"))
    with pytest.raises(gmail.GmailError):
        await gmail.GoogleGmail("cid", "secret").exchange("code", hint="a@b.example")
    respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "at", "refresh_token": "rt"})
    )
    respx.get(f"{gmail.API}/profile").mock(return_value=Response(200, text="<html>"))
    with pytest.raises(gmail.GmailError):
        await gmail.GoogleGmail("cid", "secret").exchange("code", hint="a@b.example")


@respx.mock
async def test_an_exchange_without_a_refresh_token_fails() -> None:
    respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "at", "scope": gmail.SEND_SCOPE})
    )
    with pytest.raises(gmail.GmailError):
        await gmail.GoogleGmail("cid", "secret").exchange("code", hint="a@b.example")


def test_a_grant_round_trips_sealed() -> None:
    grant = gmail.Grant(refresh_token="rt", scopes=gmail.SCOPES, email="a@b.example")
    assert grant.complete
    assert not gmail.Grant("rt", (gmail.READ_SCOPE,), "a@b.example").complete
    assert gmail.refresh_token_of(gmail.secret_for(grant)) == "rt"


async def test_the_fakes() -> None:
    finder = FakeFindymail()
    found = await finder.find(name="Tomás Álvarez", company="Harbour Bank", linkedin=None)
    assert found is not None
    assert found.email == "tomas.alvarez@harbourbank.example"
    assert await finder.find(name="Owen Grant", company="Stealth Startup", linkedin="x") is None
    verifier = FakeMillionVerifier()
    assert (await verifier.verify("a@b.example")).result == "verified"
    assert (await verifier.verify("a@catchall.example")).result == "risky"
    assert (await verifier.verify("a@invalid.example")).result == "invalid"
    with pytest.raises(ProviderError):
        await verifier.verify("unverifiable@x.example")
    fake = FakeGmail()
    grant = await fake.exchange("fake-gmail-ok", hint="Avery@Example.com")
    assert grant.email == "avery@example.com"
    assert grant.complete
    with pytest.raises(gmail.GmailError) as e:
        await fake.send("fake-refresh-revoked", b"To: a@b.example\r\n\r\nx", thread_id=None)
    assert e.value.auth
