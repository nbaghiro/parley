"""People Data Labs on Parley's key (`PDL_API_KEY`). Ported from Sourcewell's `ext/pdl.py`.

- Person Search, `POST /v5/person/search`, with an Elasticsearch bool query built from the
  brief, limited to Canada and the United States. The next page is PDL's `scroll_token`.
- Person Enrichment, `GET /v5/person/enrich`, by PDL id, LinkedIn URL, email, or name and
  company.

Every address PDL gives is kept: the work email (`work_email`), the recommended personal one
(`recommended_personal_email`) and the rest of `personal_emails` (`.docs/product.md`, Privacy and
compliance). No photo is mapped. A response at 400 or above raises `ProviderError` with its status:
401 and 403 are a refused key, 402 a key out of credits for the month, and 429 PDL's per-minute
limit (10 searches a minute by default), with any wait it gives; PDL documents no `Retry-After`, so
without one the caller waits out `RATE_WINDOW`.

`credits()` reads what the key has left this month, per credit pool (`search`, `enrich`), from
the `x-totallimit-remaining` header PDL puts on every answer. It sends a bare `HEAD` to each
endpoint, which PDL answers with 400 and bills nothing (`x-call-credits-spent: 0`), so the live
suite can check its budget before it spends any (`app.pdl_credits`).
"""

import logging
import re
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Final

import httpx
from pydantic import BaseModel, JsonValue, ValidationError

from app.imports import emails_in, labelled, normalize_linkedin
from app.providers.people import COUNTRIES, PersonHit, ProviderError, Query, SearchPage
from app.shapes import CareerItem
from app.tables import Json

log = logging.getLogger("parley.pdl")

BASE = "https://api.peopledatalabs.com/v5"
TIMEOUT = 20.0
# PDL takes at most 1,000 elements in any array of a query
# (https://docs.peopledatalabs.com/docs/input-parameters-person-search-api).
MAX_TERMS: Final = 1000
# PDL's default limit is 10 searches a minute, and a 429 documents no `Retry-After`
# (https://docs.peopledatalabs.com/docs/errors), so a refused search waits out the minute.
RATE_WINDOW: Final = 60.0


# Every field is read leniently, so one odd value costs that field and never the record or the
# page. Some PDL plans withhold a field: it comes back `true` (there's a value, the plan doesn't
# show it) in place of the value.
class _Record(BaseModel):
    id: JsonValue = None
    full_name: JsonValue = None
    job_title: JsonValue = None
    job_company_name: JsonValue = None
    location_name: JsonValue = None
    location_country: JsonValue = None
    location_locality: JsonValue = None
    work_email: JsonValue = None
    recommended_personal_email: JsonValue = None
    personal_emails: JsonValue = None
    linkedin_url: JsonValue = None
    skills: JsonValue = None
    inferred_years_experience: JsonValue = None
    summary: JsonValue = None
    experience: JsonValue = None


class _Search(BaseModel):
    data: list[JsonValue] = []
    total: int | None = None
    scroll_token: str | None = None


class _Enriched(BaseModel):
    data: _Record | None = None


def _str(value: JsonValue) -> str:
    return value.strip() if isinstance(value, str) else ""


def _name_of(value: JsonValue) -> str:
    # PDL nests names: `{"title": {"name": "staff engineer"}}`.
    if isinstance(value, dict):
        return _str(value.get("name"))
    return _str(value)


def _titled(text: str) -> str:
    # PDL lower-cases most text fields.
    return text.title() if text and text == text.lower() else text


def _personal(rec: _Record) -> list[str]:
    listed = rec.personal_emails if isinstance(rec.personal_emails, list) else []
    return [_str(v) for v in (rec.recommended_personal_email, *listed)]


def _emails(rec: _Record) -> list[str]:
    return emails_in([_str(rec.work_email), *_personal(rec)])


def _career(rec: _Record) -> list[CareerItem]:
    if not isinstance(rec.experience, list):
        return []
    return [
        CareerItem(
            **{
                "from": _str(item.get("start_date")) or None,
                "to": _str(item.get("end_date")) or None,
                "title": _titled(_name_of(item.get("title"))),
                "company": _titled(_name_of(item.get("company"))),
                "detail": _str(item.get("summary"))[:1000],
            }
        )
        for item in rec.experience[:20]
        if isinstance(item, dict)
    ]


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


def _location(rec: _Record, searched_cities: list[str]) -> str:
    """The person's location. Some PDL plans withhold it: the field comes back `true` (the
    person has one, the plan doesn't show it) and only the country is given. A search that
    filtered on one city only returns people PDL places in that city, so then the location is
    that city and the country; with several cities, or none, it's the country alone."""
    name = _str(rec.location_name)
    if name:
        return _titled(name)
    country = _titled(_str(rec.location_country))
    if len(searched_cities) == 1 and rec.location_locality is True:
        city = searched_cities[0].strip().title()
        return f"{city}, {country}" if country else city
    return country


def _normalize(rec: _Record, searched_cities: list[str] | None = None) -> PersonHit:
    years = rec.inferred_years_experience
    skills = [_str(s) for s in rec.skills[:30]] if isinstance(rec.skills, list) else []
    career = _career(rec)
    return PersonHit(
        provider="pdl",
        provider_id=_str(rec.id) or None,
        name=_titled(_str(rec.full_name)),
        title=_titled(_str(rec.job_title)),
        company=_titled(_str(rec.job_company_name)),
        location=_location(rec, searched_cities or []),
        emails=_emails(rec),
        kinds=labelled(work=[_str(rec.work_email)], personal=_personal(rec)),
        linkedin=normalize_linkedin(_str(rec.linkedin_url)),
        skills=[s for s in skills if s],
        years=(
            float(years)
            if isinstance(years, int | float) and not isinstance(years, bool)
            else career_years(career)
        ),
        summary=_str(rec.summary)[:2000],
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
    """The cities a search filters on, each once. None for a remote role, which takes people
    wherever they are."""
    if query.remote:
        return []
    return list(dict.fromkeys(c for loc in query.locations if (c := _city(loc))))


def skipped_ids(query: Query) -> list[str]:
    """The ids a search leaves out: the newest `MAX_TERMS`, as PDL takes no more. Past that, the
    oldest people in the search can come back and are paid for again, and `search_people` drops
    them as already in the search."""
    return list(dict.fromkeys(query.skip_ids))[-MAX_TERMS:]


def es_query(query: Query) -> Json:
    # PDL's search refuses `minimum_should_match`. A bool with only `should` clauses already
    # needs one of them to match, which is what each group here means.
    def any_of(field: str, values: list[str]) -> Json:
        should: list[JsonValue] = [{"match": {field: v}} for v in values]
        return {"bool": {"should": should}}

    countries: list[JsonValue] = list(COUNTRIES)
    must: list[JsonValue] = [{"terms": {"location_country": countries}}]
    if query.titles:
        must.append(any_of("job_title", query.titles))
    cities = searched_cities(query)
    if cities:
        must.append(any_of("location_locality", cities))
    if query.companies:
        must.append(any_of("job_company_name", query.companies))
    if query.keywords:
        skills: list[JsonValue] = [{"match": {"skills": k}} for k in query.keywords]
        summaries: list[JsonValue] = [{"match": {"summary": k}} for k in query.keywords]
        must.append({"bool": {"should": skills + summaries}})
    body: Json = {"must": must}
    must_not: list[JsonValue] = []
    if query.exclude:
        # Whole names only: an analysed match would rule out every company sharing a word.
        names: list[JsonValue] = [{"match_phrase": {"job_company_name": e}} for e in query.exclude]
        must_not.append({"bool": {"should": names}})
    skip: list[JsonValue] = list(skipped_ids(query))
    if skip:
        # People already in the search: PDL charges for every record it returns, so a later
        # round asks only for people it doesn't have.
        must_not.append({"terms": {"id": skip}})
    if must_not:
        body["must_not"] = must_not
    return {"bool": body}


def _parsed[M: BaseModel](shape: type[M], resp: httpx.Response) -> M:
    """The answer read as `shape`. One Parley can't read raises, so it never looks like
    nobody matched."""
    try:
        return shape.model_validate_json(resp.content)
    except ValidationError as e:
        raise ProviderError("pdl", "sent an answer Parley can't read") from e


# Whether this process has logged the headers of a 429 yet.
_logged_429 = False


def rate_wait(headers: httpx.Headers, now: datetime | None = None) -> float | None:
    """The seconds a 429 asks Parley to wait, when it says. PDL documents no such header, so
    this reads `Retry-After` (seconds or an HTTP date) and then `x-ratelimit-reset` (seconds,
    a Unix time or an ISO time), and otherwise gives None and the caller waits out the minute."""
    now = now or datetime.now(UTC)
    retry = headers.get("retry-after", "").strip()
    if retry.isdigit():
        return float(retry)
    if retry:
        try:
            return max(0.0, (parsedate_to_datetime(retry) - now).total_seconds())
        except (TypeError, ValueError):
            pass
    reset = headers.get("x-ratelimit-reset", "").strip()
    try:
        value = float(reset)
    except ValueError:
        try:
            at = datetime.fromisoformat(reset.replace("Z", "+00:00"))
        except ValueError:
            return None
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
        return max(0.0, (at - now).total_seconds())
    # A small number is a count of seconds; a large one is a Unix time.
    return value if value < 10**6 else max(0.0, value - now.timestamp())


def _failed(resp: httpx.Response) -> ProviderError:
    """An answer at 400 or above. A 429 is PDL's per-minute limit, with any wait it gives
    (`rate_wait`); a 402 means the key has used its credits for the month."""
    global _logged_429
    wait: float | None = None
    if resp.status_code == 429:
        wait = rate_wait(resp.headers)
        if not _logged_429:
            # Once per process, so a live run shows which rate-limit headers PDL really sends.
            _logged_429 = True
            names = sorted(
                h for h in resp.headers if h.startswith(("x-ratelimit", "retry-after", "x-total"))
            )
            log.info(
                "People Data Labs answered 429 with %s",
                {h: resp.headers[h] for h in names} or "no rate-limit headers",
            )
    return ProviderError(
        "pdl", f"answered {resp.status_code}", status=resp.status_code, retry_after=wait
    )


# The endpoints whose credit pools `credits()` reads, by the pool PDL names.
POOLS: Final = {"search": "/person/search", "enrich": "/person/enrich"}


class PDLProvider:
    key: Final = "pdl"
    name: Final = "People Data Labs"
    rate_window: Final = RATE_WINDOW

    def __init__(self, api_key: str) -> None:
        self._key = api_key

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Json | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"X-Api-Key": self._key, "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                return await client.request(
                    method, BASE + path, headers=headers, json=json, params=params
                )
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
        body: Json = {"query": es_query(query), "size": max(1, min(limit, 100))}
        if cursor:
            body["scroll_token"] = cursor
        resp = await self._request("POST", "/person/search", json=body)
        if resp.status_code == 404:
            # PDL answers 404 when nothing matches.
            return SearchPage(hits=[], total=0)
        if resp.status_code >= 400:
            raise _failed(resp)
        page = _parsed(_Search, resp)
        cities = searched_cities(query)
        hits = [
            _normalize(_Record.model_validate(r), cities) for r in page.data if isinstance(r, dict)
        ]
        return SearchPage(hits=hits, total=page.total, cursor=page.scroll_token if hits else None)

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
            raise _failed(resp)
        record = _parsed(_Enriched, resp).data
        return _normalize(record) if record is not None and record.model_fields_set else None
