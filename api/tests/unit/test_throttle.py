import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import throttle
from app.settings import get_settings


@pytest.fixture(autouse=True)
def throttles_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_throttles", True)
    throttle.reset()


def request(ip: str) -> Request:
    return Request({"type": "http", "client": (ip, 1234), "headers": []})


async def test_per_ip_limit_then_window_reset() -> None:
    now = [0.0]
    limit = throttle.PerIp("t", limit=2, window=60, clock=lambda: now[0])
    await limit(request("1.1.1.1"))
    await limit(request("1.1.1.1"))
    with pytest.raises(HTTPException) as e:
        await limit(request("1.1.1.1"))
    assert e.value.status_code == 429
    assert e.value.headers is not None and int(e.value.headers["Retry-After"]) > 0
    await limit(request("2.2.2.2"))  # another client has its own budget
    now[0] = 61
    await limit(request("1.1.1.1"))


def test_per_address_ignores_case_and_spaces() -> None:
    throttle.per_address("reset", "Avery@Example.com")
    with pytest.raises(HTTPException):
        throttle.per_address("reset", " avery@example.com ")
    throttle.per_address("verify", "avery@example.com")  # scopes are separate


async def test_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_throttles", False)
    limit = throttle.PerIp("off", limit=1, window=60)
    for _ in range(5):
        await limit(request("1.1.1.1"))
        throttle.per_address("off", "a@b.co")
