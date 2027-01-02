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
the balance headers PDL puts on every answer (`BALANCES`), taking the smallest. It sends a bare
`HEAD` to each endpoint, which PDL answers with 400 and bills nothing (`x-call-credits-spent: 0`),
so the live suite can check its budget before it spends any (`app.pdl_credits`).
"""

import logging
import re
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Final, NamedTuple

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


class Place(NamedTuple):
    """A city as PDL files people under it: `location_locality`, an exact match, and for the
    cities of a metro the `location_region` too, as "richmond" or "cambridge" alone also finds
    people in Texas or Massachusetts."""

    locality: str
    region: str | None = None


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


def _location(rec: _Record, places: list[Place]) -> str:
    """The person's location. Some PDL plans withhold it: the field comes back `true` (the
    person has one, the plan doesn't show it) and only the country is given. A search that
    filtered on one city only returns people PDL places in that city, so then the location is
    that city and the country; with several cities, or none, it's the country alone."""
    name = _str(rec.location_name)
    if name:
        return _titled(name)
    country = _titled(_str(rec.location_country))
    if len(places) == 1 and rec.location_locality is True:
        city = places[0].locality.title()
        return f"{city}, {country}" if country else city
    return country


def _normalize(rec: _Record, places: list[Place] | None = None) -> PersonHit:
    years = rec.inferred_years_experience
    skills = [_str(s) for s in rec.skills[:30]] if isinstance(rec.skills, list) else []
    career = _career(rec)
    return PersonHit(
        provider="pdl",
        provider_id=_str(rec.id) or None,
        name=_titled(_str(rec.full_name)),
        title=_titled(_str(rec.job_title)),
        company=_titled(_str(rec.job_company_name)),
        location=_location(rec, places or []),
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


# Metro names people write: the region and the localities they cover.
_METROS: Final = {
    "toronto": (
        "ontario",
        ("toronto", "mississauga", "brampton", "markham", "vaughan", "richmond hill", "oakville"),
    ),
    "san francisco": (
        "california",
        (
            "san francisco",
            "oakland",
            "san jose",
            "palo alto",
            "mountain view",
            "sunnyvale",
            "santa clara",
            "redwood city",
            "berkeley",
        ),
    ),
    "new york": ("new york", ("new york", "brooklyn")),
    "kitchener": ("ontario", ("kitchener", "waterloo", "cambridge")),
    "vancouver": (
        "british columbia",
        ("vancouver", "burnaby", "surrey", "richmond", "north vancouver"),
    ),
    "montreal": ("quebec", ("montreal", "laval", "longueuil")),
    "seattle": ("washington", ("seattle", "bellevue", "redmond")),
}
# Names that always mean the whole metro, as they read once "greater", "metro" or "area" is off.
_METRO_NAMES: Final = {
    "gta": "toronto",
    "bay": "san francisco",
    "sf bay": "san francisco",
    "san francisco bay": "san francisco",
    "nyc": "new york",
    "new york city": "new york",
    "kitchener-waterloo": "kitchener",
    "kitchener waterloo": "kitchener",
}
# A country is already in the query (`COUNTRIES`), so naming one filters no city.
_COUNTRY_NAMES: Final = frozenset(
    {"canada", "us", "u.s.", "usa", "u.s.a.", "united states", "united states of america"}
)


def _places(location: str) -> list[Place]:
    """The places a location as people write it covers ("Toronto, ON" is toronto, the "Greater
    Toronto Area" is toronto and the cities around it in Ontario). PDL's `location_name` is the
    full normalised name ("toronto, ontario, canada") and matches nothing shorter, so the search
    matches the city on `location_locality` instead."""
    place = location.split(",")[0].strip().lower()
    city = re.sub(r"^(greater|metro)\s+|\s+(area|region|metro)$", "", place).strip()
    metro = city != place
    if city in _METRO_NAMES:
        city, metro = _METRO_NAMES[city], True
    if not city or city in _COUNTRY_NAMES:
        return []
    if metro and city in _METROS:
        region, localities = _METROS[city]
        return [Place(locality, region) for locality in localities]
    return [Place(city)]


def searched_places(query: Query) -> list[Place]:
    """The places a search filters on, lower-cased as PDL keeps them, each once. None for a
    remote role, which takes people wherever they are."""
    if query.remote:
        return []
    return list(dict.fromkeys(p for loc in query.locations for p in _places(loc)))


# Seniority words, left out of a title's match because people's titles vary on them, unless
# that would leave one word: "Staff Engineer" as "engineer" found 105,141 people in Toronto
# (2027-01-02). PDL's `job_title_levels` has no staff, principal or lead level
# (https://docs.peopledatalabs.com/docs/job-title-levels), so they aren't mapped to it.
_LEVELS: Final = frozenset(
    {"senior", "sr", "staff", "principal", "lead", "junior", "jr", "mid", "i", "ii", "iii"}
)
_FILLER: Final = frozenset({"of", "and", "the", "for", "a", "an"})
# Each word's other spellings, any of which matches it.
_SPELLINGS: Final = {
    "engineer": ("engineer", "developer"),
    "developer": ("developer", "engineer"),
    "backend": ("backend", "back end", "back-end"),
    "frontend": ("frontend", "front end", "front-end"),
    "fullstack": ("fullstack", "full stack", "full-stack"),
    "senior": ("senior", "sr"),
    "sr": ("sr", "senior"),
    "junior": ("junior", "jr"),
    "jr": ("jr", "junior"),
}


def _wildcards(word: str) -> list[str]:
    # A short word ("ai", "ml", "qa") only matches as a whole word: "*ml*" would match "html".
    if len(word) <= 3:
        return [word, f"{word} *", f"* {word}", f"* {word} *"]
    return [f"*{word}*"]


def title_patterns(title: str) -> list[list[str]]:
    """How a title from a brief matches PDL's `job_title`, which is the whole title, lower-cased,
    matched exactly ("senior backend engineer" finds no "senior backend engineer ii"). The title
    loses what follows a comma, a dash or a bracket, and its seniority words when two or more
    words are left. Each word left is a group of `wildcard` patterns: a person's title matches
    when it matches a pattern in every group. "Senior Backend Engineer, Payments" is
    [["*backend*", ...], ["*engineer*", "*developer*"]]."""
    head = re.split(r",|\s[-\u2013\u2014]\s|\(|\|", title.lower())[0]
    head = re.sub(r"\b(back|front|full)[\s-]?(end|stack)\b", r"\1\2", head)
    words = [w for w in re.findall(r"[a-z0-9+#]+", head) if w not in _FILLER]
    core = [w for w in words if w not in _LEVELS]
    core = core if len(core) > 1 else words
    return [
        [p for spelling in _SPELLINGS.get(w, (w,)) for p in _wildcards(spelling)]
        for w in dict.fromkeys(core)
    ]


_STOP_WORDS: Final = frozenset(
    {"a", "an", "and", "at", "for", "in", "of", "on", "the", "to", "with"}
)


def keyword_terms(keyword: str) -> list[str]:
    """The terms a must-have keyword searches for, any of which will do: "Go or Java" is "go"
    and "java", and "Payments, billing or ledger systems" is "payments", "billing" and "ledger
    systems". Small words go, as PDL's `match` would otherwise find them on their own."""
    terms = []
    for part in re.split(r"\s+or\s+|,|/", keyword.lower()):
        words = [w for w in part.split() if w not in _STOP_WORDS]
        if words:
            terms.append(" ".join(words))
    return list(dict.fromkeys(terms))


def skipped_ids(query: Query) -> list[str]:
    """The ids a search leaves out: the newest `MAX_TERMS`, as PDL takes no more. Past that, the
    oldest people in the search can come back and are paid for again, and `search_people` drops
    them as already in the search."""
    return list(dict.fromkeys(query.skip_ids))[-MAX_TERMS:]


def es_query(query: Query) -> Json:
    # PDL's search refuses `minimum_should_match`. A bool with only `should` clauses already
    # needs one of them to match, which is what each group here means.
    def any_of(clauses: list[JsonValue]) -> Json:
        return {"bool": {"should": clauses}}

    def title(groups: list[list[str]]) -> Json:
        every: list[JsonValue] = [
            any_of([{"wildcard": {"job_title": p}} for p in group]) for group in groups
        ]
        return {"bool": {"must": every}}

    countries: list[JsonValue] = list(COUNTRIES)
    must: list[JsonValue] = [{"terms": {"location_country": countries}}]
    titles: list[list[list[str]]] = []
    for t in query.titles:
        groups = title_patterns(t)
        if groups and groups not in titles:
            titles.append(groups)
    if titles:
        must.append(any_of([title(groups) for groups in titles]))
    places: list[JsonValue] = [
        {
            "bool": {
                "must": [
                    {"match": {"location_locality": p.locality}},
                    {"match": {"location_region": p.region}},
                ]
            }
        }
        if p.region
        else {"match": {"location_locality": p.locality}}
        for p in searched_places(query)
    ]
    if places:
        must.append(any_of(places))
    if query.companies:
        must.append(any_of([{"match": {"job_company_name": c}} for c in query.companies]))
    terms = [t for k in query.keywords for t in keyword_terms(k)]
    if terms:
        # `skills` holds whole skills, so a term matches one exactly. In the `summary`, every word
        # of it has to appear: PDL refuses `match`'s `operator`, so each word is its own `match`.
        skills: list[JsonValue] = [{"match": {"skills": t}} for t in terms]
        summaries: list[JsonValue] = [
            {"bool": {"must": [{"match": {"summary": w}} for w in t.split()]}} for t in terms
        ]
        must.append(any_of(skills + summaries))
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
# The headers that say what a pool has left. Neither is exact: on 2027-01-02 a bare HEAD to
# /person/enrich raised `x-totallimit-remaining` by one, and over 20 billed search records it
# fell by 20 while `x-totallimit-purchased-remaining` fell by 17. `credits()` takes the smaller,
# so the live suite's floor errs low. `x-totallimit-overages-remaining` is a separate allowance
# (0 on the trial), not credits left.
BALANCES: Final = ("x-totallimit-remaining", "x-totallimit-purchased-remaining")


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
            raws = (resp.headers.get(h, "").strip() for h in BALANCES)
            balances = [int(raw) for raw in raws if raw.lstrip("-").isdigit()]
            if not balances:
                raise ProviderError("pdl", f"didn't say how many {pool} credits are left")
            spent = resp.headers.get("x-call-credits-spent", "0").strip()
            if spent not in ("", "0"):
                # A probe that cost something means PDL changed how HEAD is billed: say so
                # rather than keep spending on every check.
                raise ProviderError("pdl", f"billed {spent} credits for the {pool} check")
            left[pool] = min(balances)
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
        places = searched_places(query)
        hits = [
            _normalize(_Record.model_validate(r), places) for r in page.data if isinstance(r, dict)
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
