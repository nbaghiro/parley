"""Apollo on the recruiter's key. Ported from Sourcewell's `ext/apollo.py`.

- People search, `POST /api/v1/mixed_people/api_search` (the API search endpoint; Apollo
  retired API access to `mixed_people/search`). Results can carry a shortened last name and no
  email or LinkedIn URL, so a hit like that is enriched before it's useful.
- Enrichment, `POST /api/v1/people/match`, by Apollo id, LinkedIn URL, email, or name and
  company.
- The key check is `GET /api/v1/auth/health`.

The key goes in the `x-api-key` header (Apollo stopped accepting it in the body in 2024). A
response at 400 or above raises `ProviderError` with its status.
"""

from typing import Any, Final

import httpx

from app.imports import normalize_linkedin, work_email
from app.providers.people import PersonHit, ProviderError, Query, SearchPage
from app.shapes import CareerItem

BASE = "https://api.apollo.io/api/v1"
TIMEOUT = 25.0
JsonObject = dict[str, Any]


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _obj(value: Any) -> JsonObject:
    return value if isinstance(value, dict) else {}


def _career(person: JsonObject) -> list[CareerItem]:
    history = person.get("employment_history")
    if not isinstance(history, list):
        return []
    return [
        CareerItem(
            **{
                "from": _str(item.get("start_date")) or None,
                "to": _str(item.get("end_date")) or None,
                "title": _str(item.get("title")),
                "company": _str(item.get("organization_name")),
                "detail": _str(item.get("description"))[:1000],
            }
        )
        for item in history[:20]
        if isinstance(item, dict)
    ]


def normalize(person: JsonObject) -> PersonHit:
    org = _obj(person.get("organization"))
    last = _str(person.get("last_name")) or _str(person.get("last_name_obfuscated"))
    name = _str(person.get("name")) or " ".join(
        p for p in (_str(person.get("first_name")), last) if p
    )
    location = ", ".join(
        p
        for p in (_str(person.get("city")), _str(person.get("state")), _str(person.get("country")))
        if p
    )
    return PersonHit(
        provider="apollo",
        provider_id=_str(person.get("id")) or None,
        name=name,
        title=_str(person.get("title")),
        company=_str(org.get("name")) or _str(person.get("organization_name")),
        location=location,
        email=work_email(_str(person.get("email"))),
        linkedin=normalize_linkedin(_str(person.get("linkedin_url"))),
        summary=_str(person.get("headline"))[:2000],
        career=_career(person),
    )


def payload(query: Query, *, limit: int, page: int) -> JsonObject:
    body: JsonObject = {"page": page, "per_page": max(1, min(limit, 100))}
    if query.titles:
        body["person_titles"] = query.titles
    locations = query.locations or ["Canada", "United States"]
    body["person_locations"] = locations
    if query.companies:
        body["q_organization_name"] = " OR ".join(query.companies)
    if query.exclude:
        # Clients and no-poach companies the brief rules out (Sourcewell sent the same field).
        body["organization_not_names"] = query.exclude
    if query.keywords:
        body["q_keywords"] = " ".join(query.keywords)
    return body


def _json(resp: httpx.Response) -> JsonObject:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class ApolloProvider:
    key: Final = "apollo"
    name: Final = "Apollo"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._key = api_key
        self._client = client

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {
            "x-api-key": self._key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-cache",
        }
        try:
            if self._client is not None:
                return await self._client.request(method, BASE + path, headers=headers, **kwargs)
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                return await client.request(method, BASE + path, headers=headers, **kwargs)
        except httpx.HTTPError as e:
            raise ProviderError("apollo", f"couldn't be reached ({type(e).__name__})") from e

    async def search(self, query: Query, *, limit: int, cursor: str | None = None) -> SearchPage:
        page = int(cursor) if cursor and cursor.isdigit() else 1
        resp = await self._request(
            "POST", "/mixed_people/api_search", json=payload(query, limit=limit, page=page)
        )
        if resp.status_code >= 400:
            raise ProviderError("apollo", f"answered {resp.status_code}", status=resp.status_code)
        data = _json(resp)
        people = data.get("people")
        hits = (
            [normalize(p) for p in people if isinstance(p, dict)]
            if isinstance(people, list)
            else []
        )
        pagination = _obj(data.get("pagination"))
        total = pagination.get("total_entries", data.get("total_entries"))
        pages = pagination.get("total_pages")
        more = isinstance(pages, int) and page < pages
        return SearchPage(
            hits=hits,
            total=total if isinstance(total, int) else None,
            cursor=str(page + 1) if hits and more else None,
        )

    async def enrich(
        self,
        *,
        linkedin: str | None = None,
        email: str | None = None,
        name: str | None = None,
        company: str | None = None,
        provider_id: str | None = None,
    ) -> PersonHit | None:
        body: JsonObject = {}
        if provider_id:
            body["id"] = provider_id
        if linkedin:
            body["linkedin_url"] = linkedin
        if email:
            body["email"] = email
        if name and company:
            body["name"], body["organization_name"] = name, company
        if not body:
            return None
        resp = await self._request("POST", "/people/match", json=body)
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise ProviderError("apollo", f"answered {resp.status_code}", status=resp.status_code)
        person = _obj(_json(resp).get("person"))
        return normalize(person) if person else None

    async def verify_key(self) -> bool:
        resp = await self._request("GET", "/auth/health")
        if resp.status_code in (401, 403):
            return False
        if resp.status_code >= 400:
            raise ProviderError("apollo", f"answered {resp.status_code}", status=resp.status_code)
        data = _json(resp)
        return data.get("is_logged_in") is not False
