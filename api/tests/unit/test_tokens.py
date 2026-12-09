"""Bearer token checks (`app.auth.verify_token`).

Neon tokens are signed here with a throwaway Ed25519 key whose key set is served by `respx` at
the Neon Auth URL, so these tests exercise the real verification path without calling Neon.
"""

import asyncio
import base64
import time
from collections.abc import Iterator
from typing import Any

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import auth
from app.settings import Settings, get_settings

ISSUER = auth.neon_issuer()
JWKS_URL = get_settings().neon_auth_url.rstrip("/") + "/.well-known/jwks.json"


def jwk(key: Ed25519PrivateKey, kid: str) -> dict[str, str]:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    x = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return {"kty": "OKP", "crv": "Ed25519", "x": x, "kid": kid, "alg": "EdDSA"}


class Neon:
    """A stand-in for Neon Auth: one signing key, and the key set it publishes."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.kid = "neon-key-1"
        self.published = [jwk(self.key, self.kid)]

    def rotate(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.kid = "neon-key-2"
        self.published = [jwk(self.key, self.kid)]

    def token(self, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": ISSUER,
            "sub": "0b0d6a2c-5d1e-4b7a-9a43-6f2f0e7c1a11",
            "email": "Avery@Northwind.example",
            "name": "Avery Chen",
            "emailVerified": True,
            "iat": now,
            "exp": now + 900,
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.key, algorithm="EdDSA", headers={"kid": self.kid})


@pytest.fixture
def neon() -> Iterator[tuple[Neon, respx.Route]]:
    fake = Neon()
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(JWKS_URL).mock(
            side_effect=lambda _: httpx.Response(200, json={"keys": fake.published})
        )
        yield fake, route


async def test_a_neon_token_is_accepted(neon: tuple[Neon, respx.Route]) -> None:
    fake, _ = neon
    claims = await auth.verify_token(fake.token())
    assert claims == auth.Claims(
        sub="0b0d6a2c-5d1e-4b7a-9a43-6f2f0e7c1a11",
        email="avery@northwind.example",
        name="Avery Chen",
    )


async def test_the_key_set_is_cached(neon: tuple[Neon, respx.Route]) -> None:
    fake, route = neon
    await auth.verify_token(fake.token())
    await auth.verify_token(fake.token())
    assert route.call_count == 1


async def test_an_unknown_kid_fetches_the_key_set_again(
    neon: tuple[Neon, respx.Route], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, route = neon
    await auth.verify_token(fake.token())
    fake.rotate()
    monkeypatch.setattr(auth, "REFRESH_FLOOR", 0.0)
    await auth.verify_token(fake.token())
    assert route.call_count == 2


async def test_an_unknown_kid_does_not_refetch_inside_the_floor(
    neon: tuple[Neon, respx.Route],
) -> None:
    fake, route = neon
    await auth.verify_token(fake.token())
    fake.rotate()
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(fake.token())
    assert route.call_count == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://elsewhere.example"},
        {"aud": "https://elsewhere.example"},
        {"exp": int(time.time()) - 120},
        {"sub": None},
        {"email": None},
        {"sub": "dev:avery@northwind.example"},
    ],
    ids=["issuer", "audience", "expired", "no-sub", "no-email", "dev-subject"],
)
async def test_bad_claims_are_refused(
    neon: tuple[Neon, respx.Route], overrides: dict[str, Any]
) -> None:
    fake, _ = neon
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(fake.token(**overrides))


async def test_an_unverified_email_is_refused(neon: tuple[Neon, respx.Route]) -> None:
    fake, _ = neon
    with pytest.raises(auth.UnverifiedEmail):
        await auth.verify_token(fake.token(emailVerified=False))
    with pytest.raises(auth.UnverifiedEmail):
        await auth.verify_token(fake.token(emailVerified=None))


async def test_a_token_signed_by_another_key_is_refused(neon: tuple[Neon, respx.Route]) -> None:
    fake, _ = neon
    forged = jwt.encode(
        jwt.decode(fake.token(), options={"verify_signature": False}),
        Ed25519PrivateKey.generate(),
        algorithm="EdDSA",
        headers={"kid": fake.kid},
    )
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(forged)


async def test_other_algorithms_are_refused(neon: tuple[Neon, respx.Route]) -> None:
    fake, _ = neon
    claims = jwt.decode(fake.token(), options={"verify_signature": False})
    hs = jwt.encode(claims, "x" * 32, algorithm="HS256", headers={"kid": fake.kid})
    unsigned = jwt.encode(claims, "", algorithm="none")
    for token in (hs, unsigned, "not-a-jwt"):
        with pytest.raises(auth.InvalidToken):
            await auth.verify_token(token)


async def test_an_unreachable_key_set_is_unavailable_not_invalid() -> None:
    with respx.mock() as mock:
        mock.get(JWKS_URL).mock(return_value=httpx.Response(502))
        token = Neon().token()
        with pytest.raises(auth.AuthUnavailable):
            await auth.verify_token(token)


def age_key_set(seconds: float) -> None:
    """Make the cached key set, and the last attempt to fetch it, `seconds` older."""
    jwks = auth.neon_jwks()
    jwks._fetched -= seconds
    jwks._attempted -= seconds


async def test_a_failed_hourly_refresh_keeps_the_cached_key(
    neon: tuple[Neon, respx.Route],
) -> None:
    fake, route = neon
    await auth.verify_token(fake.token())
    age_key_set(auth.JWKS_TTL + 1)
    route.mock(return_value=httpx.Response(502))
    claims = await auth.verify_token(fake.token())
    assert claims.email == "avery@northwind.example"
    assert route.call_count == 2


async def test_failed_fetches_back_off_instead_of_running_on_every_request(
    neon: tuple[Neon, respx.Route],
) -> None:
    fake, route = neon
    await auth.verify_token(fake.token())
    age_key_set(auth.JWKS_TTL + 1)
    route.mock(return_value=httpx.Response(502))
    for _ in range(5):
        await auth.verify_token(fake.token())
    assert route.call_count == 2

    # A cold start while Neon is down: one fetch, then 503s without a fetch per request.
    auth.reset_jwks()
    for _ in range(3):
        with pytest.raises(auth.AuthUnavailable):
            await auth.verify_token(fake.token())
    assert route.call_count == 3

    # After the floor it tries again, and recovers once Neon answers.
    age_key_set(auth.REFRESH_FLOOR + 1)
    route.mock(side_effect=lambda _: httpx.Response(200, json={"keys": fake.published}))
    await auth.verify_token(fake.token())
    assert route.call_count == 4


async def test_concurrent_requests_share_one_fetch(neon: tuple[Neon, respx.Route]) -> None:
    fake, route = neon

    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"keys": fake.published})

    route.mock(side_effect=slow)
    token = fake.token()
    results = await asyncio.gather(*(auth.verify_token(token) for _ in range(10)))
    assert len(results) == 10
    assert route.call_count == 1


async def test_dev_tokens_are_accepted_only_with_the_dev_issuer_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = auth.mint_dev_token("Sam@Example.com", "Sam Patel")
    claims = await auth.verify_token(token)
    assert claims == auth.Claims(
        sub="dev:sam@example.com", email="sam@example.com", name="Sam Patel"
    )

    off = Settings(auth_dev_issuer=False)
    monkeypatch.setattr(auth, "get_settings", lambda: off)
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(token)


async def test_two_dev_tokens_minted_in_the_same_second_differ() -> None:
    # EdDSA is deterministic, so only the jti keeps a refresh from repeating the old token.
    first = auth.mint_dev_token("sam@example.com", "Sam Patel")
    second = auth.mint_dev_token("sam@example.com", "Sam Patel")
    assert first != second
    assert (await auth.verify_token(first)) == (await auth.verify_token(second))


async def test_a_dev_signed_token_must_carry_a_dev_subject() -> None:
    now = int(time.time())
    claims = {
        "iss": auth.DEV_ISSUER,
        "aud": auth.DEV_ISSUER,
        "sub": "0b0d6a2c-5d1e-4b7a-9a43-6f2f0e7c1a11",
        "email": "avery@example.com",
        "emailVerified": True,
        "exp": now + 60,
    }
    token = jwt.encode(
        claims, auth.dev_private_key(), algorithm="EdDSA", headers={"kid": auth.dev_kid()}
    )
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(token)


async def test_the_profile_photo_comes_from_the_token(neon: tuple[Neon, respx.Route]) -> None:
    fake, _ = neon
    photo = "https://lh3.googleusercontent.com/a/photo"
    assert (await auth.verify_token(fake.token(image=photo))).image == photo
    # Google's OIDC name for it, and anything that isn't an https URL is dropped.
    assert (await auth.verify_token(fake.token(picture=photo))).image == photo
    assert (await auth.verify_token(fake.token(image="javascript:alert(1)"))).image is None
    assert (await auth.verify_token(fake.token())).image is None


async def test_a_missing_name_falls_back_to_the_address() -> None:
    claims = await auth.verify_token(auth.mint_dev_token("riley@example.com"))
    assert claims.name == "riley"


def test_the_dev_key_is_stable_and_published_as_a_jwk() -> None:
    key = auth.dev_jwk()
    assert key == auth.dev_jwk()
    assert (key["kty"], key["crv"], key["alg"]) == ("OKP", "Ed25519", "EdDSA")
    found = jwt.PyJWK.from_dict(key)
    token = auth.mint_dev_token("sam@example.com")
    jwt.decode(token, found.key, algorithms=["EdDSA"], audience=auth.DEV_ISSUER)


async def test_stand_in_tokens_are_accepted_only_with_the_stand_in_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import identity

    stand_in = identity.StandIn()
    await stand_in.send_code("jo@example.com", "sign-in")
    new = await stand_in.sign_in_with_code("jo@example.com", identity.STAND_IN_CODE)
    state = await stand_in.session(new.token)
    assert state is not None

    monkeypatch.setattr(get_settings(), "auth_stand_in", False)
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(state.jwt)
    monkeypatch.setattr(get_settings(), "auth_stand_in", True)
    claims = await auth.verify_token(state.jwt)
    assert claims.sub.startswith(identity.STAND_IN_PREFIX)
    assert claims.email == "jo@example.com"


async def test_a_neon_token_can_not_speak_for_a_stand_in_user(
    neon: tuple[Neon, respx.Route],
) -> None:
    fake, _ = neon
    with pytest.raises(auth.InvalidToken):
        await auth.verify_token(fake.token(sub="stand-in:0b0d6a2c"))


async def test_only_development_tokens_are_accepted_as_a_bearer(
    neon: tuple[Neon, respx.Route],
) -> None:
    fake, _ = neon
    with pytest.raises(auth.InvalidToken):
        await auth.verify_bearer(fake.token())
    claims = await auth.verify_bearer(auth.mint_dev_token("sam@example.com"))
    assert claims.sub == "dev:sam@example.com"
