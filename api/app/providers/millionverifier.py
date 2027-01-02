"""MillionVerifier: check an address before anything is sent to it (`.docs/integrations.md` section
3). A platform key, `MILLIONVERIFIER_API_KEY`.

`GET /api/v3/?api=<key>&email=<address>&timeout=10` answers `{"result": ..., "error": ""}`.
Parley reads the result as one of three statuses:

| MillionVerifier | Parley | Meaning |
|---|---|---|
| `ok` | `verified` | The mailbox exists |
| `catch_all`, `unknown` | `risky` | The domain accepts everything, or the server wouldn't say |
| `invalid`, `disposable` | `invalid` | Don't send |

A non-empty `error` (a refused key, no credits left), a `result` of `error`, a status at 400 or
above, or a network failure raises `ProviderError`: "couldn't check" never reads as "invalid".

`email_verifier()` returns the adapter, the in-process fake when `FAKE_PROVIDERS=true`, or None
when no key is set.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.providers.people import ProviderError
from app.settings import get_settings

BASE = "https://api.millionverifier.com/api/v3/"
TIMEOUT = 30.0

Result = Literal["verified", "risky", "invalid"]
RESULTS: dict[str, Result] = {
    "ok": "verified",
    "catch_all": "risky",
    "unknown": "risky",
    "invalid": "invalid",
    "disposable": "invalid",
}


@dataclass(frozen=True)
class Verification:
    email: str
    result: Result
    # The provider's own word for it (`ok`, `catch_all`, ...), kept in the log.
    detail: str
    provider: str


class _Answer(BaseModel):
    result: str | None = None
    error: str | None = None


class EmailVerifier(Protocol):
    @property
    def name(self) -> str: ...

    async def verify(self, email: str) -> Verification: ...


class MillionVerifierProvider:
    name = "MillionVerifier"

    def __init__(self, key: str) -> None:
        self._key = key

    async def verify(self, email: str) -> Verification:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.get(
                    BASE, params={"api": self._key, "email": email, "timeout": 10}
                )
        except httpx.HTTPError as e:
            raise ProviderError(
                "millionverifier", f"couldn't be reached ({type(e).__name__})"
            ) from e
        if resp.status_code >= 400:
            raise ProviderError(
                "millionverifier", f"answered {resp.status_code}", status=resp.status_code
            )
        try:
            answer = _Answer.model_validate_json(resp.content)
        except ValidationError as e:
            raise ProviderError("millionverifier", "sent an answer Parley can't read") from e
        error = (answer.error or "").strip()
        if error:
            status = 401 if "key" in error.lower() else None
            raise ProviderError("millionverifier", error, status=status)
        detail = (answer.result or "").lower()
        result = RESULTS.get(detail)
        if result is None:
            raise ProviderError("millionverifier", f"couldn't check the address ({detail or '?'})")
        return Verification(email=email, result=result, detail=detail, provider="millionverifier")


def email_verifier() -> EmailVerifier | None:
    settings = get_settings()
    if settings.fakes("millionverifier"):
        from app.providers.fake_outreach import FakeMillionVerifier

        return FakeMillionVerifier()
    if settings.millionverifier_api_key:
        return MillionVerifierProvider(settings.millionverifier_api_key)
    return None
