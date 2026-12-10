"""People Data Labs on Parley's key (`PDL_API_KEY`). Ported from Sourcewell's `ext/pdl.py`.

- Person Search, `POST /v5/person/search`, with an Elasticsearch bool query built from the
  brief, limited to Canada and the United States. The next page is PDL's `scroll_token`.
- Person Enrichment, `GET /v5/person/enrich`, by PDL id, LinkedIn URL, email, or name and
  company.

Only the work email is mapped (`work_email`); personal addresses PDL may hold are ignored, and
no photo is mapped. A response at 400 or above raises `ProviderError` with its status.

`credits()` reads what the key has left this month, per credit pool (`search`, `enrich`), from
the `x-totallimit-remaining` header PDL puts on every answer. It sends a bare `HEAD` to each
endpoint, which PDL answers with 400 and bills nothing (`x-call-credits-spent: 0`), so the live
suite can check its budget before it spends any (`app.pdl_credits`).
"""

import re
from datetime import UTC, date, datetime
from typing import Any, Final

import httpx

from app.imports import normalize_linkedin, work_email
from app.providers.people import COUNTRIES, PersonHit, ProviderError, Query, SearchPage
from app.shapes import CareerItem

BASE = "https://api.peopledatalabs.com/v5"
TIMEOUT = 20.0
JsonObject = dict[str, Any]


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _name_of(value: Any) -> str:
    """PDL nests names: `{"title": {"name": "staff engineer"}}`."""
    if isinstance(value, dict):
        return _str(value.get("name"))
    return _str(value)


def _titled(text: str) -> str:
    # PDL lower-cases most text fields.
    return text.title() if text and text == text.lower() else text


def _career(rec: JsonObject) -> list[CareerItem]:
    out: list[CareerItem] = []
    experience = rec.get("experience")
    if not isinstance(experience, list):
        return out
    for item in experience[:20]:
        if not isinstance(item, dict):
            continue
        out.append(
            CareerItem(
                **{
                    "from": _str(item.get("start_date")) or None,
                    "to": _str(item.get("end_date")) or None,
                    "title": _titled(_name_of(item.get("title"))),
                    "company": _titled(_name_of(item.get("company"))),
                    "detail": _str(item.get("summary"))[:1000],
                }
            )
        )
    return out


def career_years(career: list[CareerItem], today: date | None = None) -> float | None:
    """Years since the first job in a career, for a record without `inferred_years_experience`.
    It counts from the earliest start date PDL gives (YYYY, YYYY-MM or YYYY-MM-DD) to today, so
    gaps between jobs count as experience and a career PDL only knows part of counts short."""
    starts: list[date] = []
    for item in career:
        raw = (item.from_ or "").strip()
        if not raw:
            continue
        parts = raw.split("-")
        try:
            starts.append(date(int(parts[0]), int(parts[1]) if len(parts) > 1 else 1, 1))
        except ValueError:
            continue
    if not starts:
        return None
    today = today or datetime.now(UTC).date()
    months = (today.year - min(starts).year) * 12 + today.month - min(starts).month
    return round(max(months, 0) / 12, 1)


def _location(rec: JsonObject, searched_cities: list[str]) -> str:
    """The person's location. Some PDL plans withhold it: the field comes back `true` (the
    person has one, the plan doesn't show it) and only the country is given. A search that
    filtered on one city only returns people PDL places in that city, so then the location is
    that city and the country; with several cities, or none, it's the country alone."""
    name = _str(rec.get("location_name"))
    if name:
        return _titled(name)
    country = _titled(_str(rec.get("location_country")))
    if len(searched_cities) == 1 and rec.get("location_locality") is True:
        city = searched_cities[0].strip().title()
        return f"{city}, {country}" if country else city
    return country


def normalize(rec: JsonObject, searched_cities: list[str] | None = None) -> PersonHit:
    years = rec.get("inferred_years_experience")
    skills = rec.get("skills")
    career = _career(rec)
    return PersonHit(
        provider="pdl",
        provider_id=_str(rec.get("id")) or None,
        name=_titled(_str(rec.get("full_name"))),
        title=_titled(_str(rec.get("job_title"))),
        company=_titled(_str(rec.get("job_company_name"))),
        location=_location(rec, searched_cities or []),
        email=work_email(_str(rec.get("work_email"))),
        linkedin=normalize_linkedin(_str(rec.get("linkedin_url"))),
        skills=[_str(s) for s in skills[:30] if _str(s)] if isinstance(skills, list) else [],
        years=float(years) if isinstance(years, int | float) else career_years(career),
        summary=_str(rec.get("summary"))[:2000],
        career=career,
    )


def _city(location: str) -> str:
    """The city in a location as people write it ("Toronto, ON", "Greater Toronto Area"):
    PDL's `location_name` is the full normalised name ("toronto, ontario, canada") and matches
    nothing shorter, so the search matches the city on `location_locality` instead."""
    city = location.split(",")[0].strip()
    city = re.sub(r"^(greater|metro)\s+|\s+(area|region|metro)$", "", city, flags=re.IGNORECASE)
    return city.strip()


def searched_cities(query: Query) -> list[str]:
    """The cities a search filters on, each once."""
    return list(dict.fromkeys(c for loc in query.locations if (c := _city(loc))))


def es_query(query: Query) -> JsonObject:
    # PDL's search refuses `minimum_should_match`. A bool with only `should` clauses already
    # needs one of them to match, which is what each group here means.
    def any_of(field: str, values: list[str]) -> JsonObject:
        return {"bool": {"should": [{"match": {field: v}} for v in values]}}

    must: list[JsonObject] = [{"terms": {"location_country": list(COUNTRIES)}}]
    if query.titles:
        must.append(any_of("job_title", query.titles))
    cities = searched_cities(query)
    if cities:
        must.append(any_of("location_locality", cities))
    if query.companies:
        must.append(any_of("job_company_name", query.companies))
    if query.keywords:
        must.append(
            {
                "bool": {
                    "should": [{"match": {"skills": k}} for k in query.keywords]
                    + [{"match": {"summary": k}} for k in query.keywords],
                }
            }
        )
    body: JsonObject = {"must": must}
    if query.exclude:
        # Whole names only: an analysed match would rule out every company sharing a word.
        body["must_not"] = [
            {"bool": {"should": [{"match_phrase": {"job_company_name": e}} for e in query.exclude]}}
        ]
    return {"bool": body}


def _json(resp: httpx.Response) -> JsonObject:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# The endpoints whose credit pools `credits()` reads, by the pool PDL names.
POOLS: Final = {"search": "/person/search", "enrich": "/person/enrich"}


class PDLProvider:
    key: Final = "pdl"
    name: Final = "People Data Labs"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._key = api_key
        self._client = client

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"X-Api-Key": self._key, "Accept": "application/json"}
        try:
            if self._client is not None:
                return await self._client.request(method, BASE + path, headers=headers, **kwargs)
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                return await client.request(method, BASE + path, headers=headers, **kwargs)
        except httpx.HTTPError as e:
            raise ProviderError("pdl", f"couldn't be reached ({type(e).__name__})") from e

    async def credits(self) -> dict[str, int]:
        """The credits left this month in each pool. Raises `ProviderError` when PDL refuses
        the key or doesn't say."""
        left: dict[str, int] = {}
        for pool, path in POOLS.items():
            resp = await self._request("HEAD", path)
            if resp.status_code in (401, 403):
                raise ProviderError("pdl", f"answered {resp.status_code}", status=resp.status_code)
            raw = resp.headers.get("x-totallimit-remaining", "").strip()
            if not raw.lstrip("-").isdigit():
                raise ProviderError("pdl", f"didn't say how many {pool} credits are left")
            spent = resp.headers.get("x-call-credits-spent", "0").strip()
            if spent not in ("", "0"):
                # A probe that cost something means PDL changed how HEAD is billed: say so
                # rather than keep spending on every check.
                raise ProviderError("pdl", f"billed {spent} credits for the {pool} check")
            left[pool] = int(raw)
        return left

    async def search(self, query: Query, *, limit: int, cursor: str | None = None) -> SearchPage:
        body: JsonObject = {"query": es_query(query), "size": max(1, min(limit, 100))}
        if cursor:
            body["scroll_token"] = cursor
        resp = await self._request("POST", "/person/search", json=body)
        if resp.status_code == 404:
            # PDL answers 404 when nothing matches.
            return SearchPage(hits=[], total=0)
        if resp.status_code >= 400:
            raise ProviderError("pdl", f"answered {resp.status_code}", status=resp.status_code)
        data = _json(resp)
        records = data.get("data")
        cities = searched_cities(query)
        hits = (
            [normalize(r, cities) for r in records if isinstance(r, dict)]
            if isinstance(records, list)
            else []
        )
        total = data.get("total")
        token = data.get("scroll_token")
        return SearchPage(
            hits=hits,
            total=total if isinstance(total, int) else None,
            cursor=token if isinstance(token, str) and token and hits else None,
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
        params: dict[str, str] = {}
        if provider_id:
            params["pdl_id"] = provider_id
        if linkedin:
            params["profile"] = linkedin
        if email:
            params["email"] = email
        if name and company:
            params["name"], params["company"] = name, company
        if not params:
            return None
        resp = await self._request("GET", "/person/enrich", params=params)
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise ProviderError("pdl", f"answered {resp.status_code}", status=resp.status_code)
        record = _json(resp).get("data")
        return normalize(record) if isinstance(record, dict) and record else None
