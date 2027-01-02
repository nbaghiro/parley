"""Findymail: find a candidate's email address (`.docs/integrations.md` section 3). A platform key,
`FINDYMAIL_API_KEY`. Whether its terms allow this embedded use is under review: its pricing
page allows embedding on credit plans, but its acceptable use policy bans use for a third
party's benefit (`.docs/research/email-data/`).

- By LinkedIn profile, `POST /api/search/linkedin {linkedin_url}`, when the candidate has one.
- Otherwise by name and company, `POST /api/search/name {name, domain}`. Findymail takes a
  company name in `domain` when the domain isn't known.

Both answer `{"contact": {"email": ...}}` when they find someone. A 404, or an answer with no
email, means nobody was found. A 401 or 403 is a refused key and anything else at 400 or above
raises `ProviderError`, so "Findymail is down" never reads as "no email". The address is kept
whether it's a work or a personal one (`app.imports.email_address`).

`email_finder()` returns the adapter, the in-process fake when `FAKE_PROVIDERS=true`, or None
when no key is set.
"""

from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.imports import email_address
from app.providers.people import ProviderError
from app.settings import get_settings

BASE = "https://app.findymail.com/api"
TIMEOUT = 30.0


@dataclass(frozen=True)
class FoundEmail:
    email: str
    provider: str


class EmailFinder(Protocol):
    @property
    def name(self) -> str: ...

    async def find(self, *, name: str, company: str, linkedin: str | None) -> FoundEmail | None: ...


class _Contact(BaseModel):
    email: str | None = None


class _Found(BaseModel):
    contact: _Contact | None = None


class FindymailProvider:
    name = "Findymail"

    def __init__(self, key: str) -> None:
        self._key = key

    async def _post(self, path: str, body: dict[str, str]) -> _Found | None:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                resp = await client.post(
                    f"{BASE}{path}",
                    json=body,
                    headers={"Authorization": f"Bearer {self._key}", "Accept": "application/json"},
                )
        except httpx.HTTPError as e:
            raise ProviderError("findymail", f"couldn't be reached ({type(e).__name__})") from e
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise ProviderError(
                "findymail", f"answered {resp.status_code}", status=resp.status_code
            )
        try:
            return _Found.model_validate_json(resp.content)
        except ValidationError as e:
            raise ProviderError("findymail", "sent an answer Parley can't read") from e

    async def find(self, *, name: str, company: str, linkedin: str | None) -> FoundEmail | None:
        if linkedin:
            data = await self._post("/search/linkedin", {"linkedin_url": linkedin})
        elif name.strip() and company.strip():
            data = await self._post("/search/name", {"name": name, "domain": company})
        else:
            return None
        email = email_address(data.contact.email if data and data.contact else None)
        return FoundEmail(email, "findymail") if email else None


def email_finder() -> EmailFinder | None:
    settings = get_settings()
    if settings.fakes("findymail"):
        from app.providers.fake_outreach import FakeFindymail

        return FakeFindymail()
    if settings.findymail_api_key:
        return FindymailProvider(settings.findymail_api_key)
    return None
