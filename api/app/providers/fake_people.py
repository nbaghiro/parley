"""An in-process stand-in for People Data Labs (`FAKE_PROVIDERS=true`).

Tests and `make e2e` use it in place of the real adapter; it never touches the network. It
holds a fixed pool of invented people (every address is on an `.example` domain, so nothing can
reach a real person) and answers searches from it, most relevant first, a page at a time. Most
have a work address at their company's domain. Theo Novak has only a personal one, at
`personal.example`, as when PDL has `personal_emails` and no `work_email`, and Lucas Bergeron has
both.

Parley's PDL key is one for everyone, so the fake is switched per account instead, with a mode
kept in a file under the storage folder (`<STORAGE_URL>/fake-people/`), which the API and the
worker share. `PUT /api/dev/people-search {mode}` sets it, and the demo seed turns it on for the
accounts that search. The modes steer it into the states that are otherwise hard to reach:

- `off` (the default): no people search, as when `PDL_API_KEY` isn't set;
- `on`: searches and lookups answer from the pool;
- `refused`: every search and lookup is refused (401), as if PDL had revoked Parley's key;
- `unreachable`: every search and lookup fails as if PDL were down;
- `out-of-credits`: every search and lookup answers 402, as when Parley's PDL account has used
  its credits for the month;
- `rate-limited`: searches and lookups answer 429 with no `Retry-After`, as PDL's do, until
  `RATE_WINDOW` seconds after the first one, and then the mode turns `on`: Parley has gone past
  PDL's per-minute limit and the minute runs out. The fake's minute is `RATE_WINDOW` (a few
  seconds, so a browser test can wait it out); it tells Parley so through its `rate_window`,
  as `PDLProvider.rate_window` is PDL's 60 seconds;
- `empty`: searches find nobody;
- `slow`: every search and lookup answers after `SLOW_SECONDS`, so the status line Parley shows
  while it waits ("Searching People Data Labs", "Filling in <name>'s profile") stays up long
  enough for a browser test to read it.

A search matches like the real query (`app.providers.pdl.es_query`): every group the brief
gives (titles, cities, companies, keywords) must match at least one word, and a remote role
searches every city. When nobody matches, the answer is an empty page, as PDL's 404 is read.
Like PDL, the last page of results still carries a scroll token, and asking with it gives that
empty page. Like People Data Labs (`must_not`), it leaves out people at the brief's excluded
companies and the people whose ids the query skips (`Query.skip_ids`, capped as PDL caps them).
"""

import asyncio
import re
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Final, Literal, get_args

from app.providers import storage
from app.providers.pdl import searched_cities, skipped_ids
from app.providers.people import PersonHit, ProviderError, Query, SearchPage, excluded
from app.shapes import CareerItem

Mode = Literal[
    "off", "on", "refused", "unreachable", "out-of-credits", "rate-limited", "empty", "slow"
]
MODES: tuple[Mode, ...] = get_args(Mode)


def _mode_path(user_id: uuid.UUID) -> Path:
    return storage.local_root() / "fake-people" / str(user_id)


def mode_for(user_id: uuid.UUID) -> Mode:
    try:
        value = _mode_path(user_id).read_text(encoding="utf-8").strip()
    except OSError:
        return "off"
    return value if value in MODES else "off"


def set_mode(user_id: uuid.UUID, mode: Mode) -> None:
    path = _mode_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mode, encoding="utf-8")
    _limited_since.pop(user_id, None)


def _person(
    n: int,
    name: str,
    title: str,
    company: str,
    location: str,
    years: float,
    skills: list[str],
    summary: str,
    *,
    work: bool = True,
    personal: bool = False,
    previous: tuple[str, str] | None = None,
) -> PersonHit:
    slug = name.lower().replace(" ", "-").replace("é", "e").replace("á", "a")
    domain = re.sub(r"[^a-z]", "", company.lower()) + ".example"
    start = 2025 - int(years)
    career = [
        CareerItem(**{"from": str(start + 3), "to": None, "title": title, "company": company})
    ]
    if previous:
        career.append(
            CareerItem(
                **{
                    "from": str(start),
                    "to": str(start + 3),
                    "title": previous[0],
                    "company": previous[1],
                }
            )
        )
    work_email = f"{slug.split('-')[0]}@{domain}"
    personal_email = f"{slug.replace('-', '.')}@personal.example"
    return PersonHit(
        provider="pdl",
        provider_id=f"fake-{n:02d}",
        name=name,
        title=title,
        company=company,
        location=location,
        emails=[*([work_email] if work else []), *([personal_email] if personal else [])],
        kinds={
            **({work_email: "work"} if work else {}),
            **({personal_email: "personal"} if personal else {}),
        },
        linkedin=f"https://www.linkedin.com/in/{slug}-fake",
        skills=skills,
        years=years,
        summary=summary,
        career=career,
    )


POOL: list[PersonHit] = [
    _person(
        1,
        "Amara Osei",
        "Staff Engineer, Payments",
        "Lumen Pay",
        "Toronto, Ontario, Canada",
        11,
        ["Go", "Postgres", "Kafka", "payments", "ledger"],
        "Leads the ledger and payouts team. Built idempotent payment flows in Go.",
        previous=("Senior Backend Engineer", "Harbour Bank"),
    ),
    _person(
        2,
        "Lucas Bergeron",
        "Senior Backend Engineer",
        "Brightledger",
        "Montreal, Quebec, Canada",
        8,
        ["Java", "Postgres", "payments", "Kubernetes"],
        "Java services for card settlement and reconciliation at scale.",
        personal=True,
    ),
    _person(
        3,
        "Mei Lin",
        "Senior Software Engineer, Payments",
        "Fernpay",
        "Vancouver, British Columbia, Canada",
        7,
        ["Go", "payments", "AWS", "SQL"],
        "Owns payout scheduling and the payments API.",
        previous=("Software Engineer", "Coastline"),
    ),
    _person(
        4,
        "Jonah Whitfield",
        "Backend Lead",
        "Trellis Payments",
        "Toronto, Ontario, Canada",
        12,
        ["Go", "Java", "ledger", "payments", "mentoring"],
        "Leads five backend engineers on the ledger; mentors new hires.",
    ),
    _person(
        5,
        "Isabel Cruz",
        "Senior Backend Engineer",
        "Northbeam",
        "Ottawa, Ontario, Canada",
        6,
        ["Python", "Django", "Postgres"],
        "Backend work on a B2B analytics product.",
        work=False,
    ),
    _person(
        6,
        "Ravi Shankar",
        "Software Engineer",
        "Pinecrest",
        "Calgary, Alberta, Canada",
        3,
        ["Python", "React"],
        "Full-stack engineer on internal tools.",
    ),
    _person(
        7,
        "Chloé Martin",
        "Staff Software Engineer",
        "Quill",
        "Montreal, Quebec, Canada",
        10,
        ["Go", "Kafka", "billing", "payments"],
        "Built the billing pipeline and usage metering in Go.",
        previous=("Senior Software Engineer", "Lumen Pay"),
    ),
    _person(
        8,
        "Owen Fraser",
        "Senior Backend Engineer, Ledger",
        "Harbour Bank",
        "Toronto, Ontario, Canada",
        9,
        ["Java", "ledger", "payments", "Postgres"],
        "Double-entry ledger services for retail banking.",
    ),
    _person(
        9,
        "Nadia Haddad",
        "Engineering Lead, Payments",
        "Fernpay",
        "Remote, Canada",
        13,
        ["payments", "leadership"],
        "Leads the payments platform group; hands-on less than before.",
        work=False,
    ),
    _person(
        10,
        "Theo Novak",
        "Backend Engineer",
        "Coastline",
        "Seattle, Washington, United States",
        4,
        ["Go", "AWS"],
        "Backend services for a lending product.",
        work=False,
        personal=True,
    ),
    _person(
        11,
        "Priyanka Rao",
        "Senior Product Designer",
        "Northwind",
        "Toronto, Ontario, Canada",
        8,
        ["Figma", "design systems", "B2B SaaS"],
        "Owns the design system for a B2B SaaS suite.",
    ),
    _person(
        12,
        "Diego Fernández",
        "Staff Product Designer",
        "Lumen Pay",
        "Remote, Canada",
        11,
        ["Figma", "design systems", "research"],
        "Led the redesign of merchant onboarding.",
    ),
    _person(
        13,
        "Hana Sato",
        "Data Engineer",
        "Coastline",
        "Vancouver, British Columbia, Canada",
        5,
        ["dbt", "Airflow", "Snowflake", "SQL"],
        "Builds the warehouse models and the Airflow DAGs that feed them.",
    ),
    _person(
        14,
        "Marcus Bell",
        "Senior Data Engineer",
        "Brightledger",
        "Austin, Texas, United States",
        7,
        ["dbt", "Snowflake", "Python"],
        "Owns the finance data marts.",
    ),
    _person(
        15,
        "Elena Petrova",
        "Principal Engineer",
        "Trellis Payments",
        "New York, New York, United States",
        15,
        ["Go", "Rust", "payments", "ledger", "Kafka"],
        "Designed the event-sourced ledger behind card issuing.",
    ),
    _person(
        16,
        "Sam Okoye",
        "Senior Software Engineer",
        "Northbeam",
        "Waterloo, Ontario, Canada",
        6,
        ["TypeScript", "Go", "Postgres"],
        "Backend and API work on a reporting product.",
    ),
]


def _words(*texts: str) -> set[str]:
    # Elasticsearch's standard analyser: lower-cased runs of letters and digits.
    return {w for t in texts for w in re.findall(r"[a-z0-9]+", t.lower())}


def _matches(person: PersonHit, query: Query) -> bool:
    """Whether the person meets every `must` group of PDL's query: a `match` in each group
    needs any one of its words in the field."""
    if person.provider_id in skipped_ids(query):
        return False
    groups = [
        (query.titles, _words(person.title)),
        (searched_cities(query), _words(person.location.split(",")[0])),
        (query.companies, _words(person.company)),
        (query.keywords, _words(person.summary, *person.skills)),
    ]
    return all(not wanted or _words(*wanted) & found for wanted, found in groups)


def _relevance(person: PersonHit, query: Query) -> int:
    text = " ".join([person.title, person.summary, *person.skills]).lower()
    score = 0
    for title in query.titles:
        words = [w for w in re.findall(r"[a-z]+", title.lower()) if len(w) > 2]
        score += 3 * sum(1 for w in words if w in person.title.lower())
    for keyword in query.keywords:
        words = [w for w in re.findall(r"[a-z]+", keyword.lower()) if len(w) > 1]
        score += 2 * sum(1 for w in words if w in text)
    for location in query.locations:
        city = location.split(",")[0].strip().lower()
        if city and city in person.location.lower():
            score += 1
    return score


# How long a `slow` search takes to answer, and the fake's stand-in for PDL's rate-limit minute.
SLOW_SECONDS = 2.0
RATE_WINDOW = 3.0
# When each `rate-limited` account's current window opened (time.monotonic()), in this process.
_limited_since: dict[uuid.UUID | None, float] = {}


class FakePeople:
    key: Final = "pdl"
    name: Final = "People Data Labs"

    def __init__(self, mode: Mode = "on", user_id: uuid.UUID | None = None) -> None:
        self.mode = mode
        self.user_id = user_id

    @property
    def rate_window(self) -> float:
        return RATE_WINDOW

    async def _check(self) -> None:
        if self.mode == "slow":
            await asyncio.sleep(SLOW_SECONDS)
        if self.mode == "refused":
            raise ProviderError(self.key, "answered 401", status=401)
        if self.mode == "unreachable":
            raise ProviderError(self.key, "couldn't be reached (ConnectError)")
        if self.mode == "out-of-credits":
            raise ProviderError(self.key, "answered 402", status=402)
        if self.mode == "rate-limited":
            now = time.monotonic()
            since = _limited_since.setdefault(self.user_id, now)
            if now - since < RATE_WINDOW:
                # PDL's 429 carries no wait (https://docs.peopledatalabs.com/docs/errors).
                raise ProviderError(self.key, "answered 429", status=429)
            del _limited_since[self.user_id]
            self.mode = "on"
            if self.user_id is not None:
                set_mode(self.user_id, "on")

    async def search(self, query: Query, *, limit: int, cursor: str | None = None) -> SearchPage:
        await self._check()
        if self.mode == "empty":
            return SearchPage(hits=[], total=0)
        pool = [p for p in POOL if not excluded(p, query.exclude) and _matches(p, query)]
        relevant = sorted(pool, key=lambda p: (-_relevance(p, query), p.provider_id or ""))
        start = int(cursor) if cursor and cursor.isdigit() else 0
        page = [replace(p, provider=self.key) for p in relevant[start : start + limit]]
        if not page:
            # PDL's 404 once the records run out, read as an empty page with no cursor.
            return SearchPage(hits=[], total=0)
        # Like PDL, the last page still has a scroll token.
        return SearchPage(hits=page, total=len(relevant), cursor=str(start + len(page)))

    async def enrich(
        self,
        *,
        linkedin: str | None = None,
        email: str | None = None,
        name: str | None = None,
        company: str | None = None,
        provider_id: str | None = None,
    ) -> PersonHit | None:
        await self._check()
        for p in POOL:
            if (
                (provider_id and p.provider_id == provider_id)
                or (linkedin and p.linkedin == linkedin)
                or (email and email.lower() in p.emails)
                or (name and p.name.lower() == name.lower())
            ):
                return replace(p, provider=self.key)
        if linkedin:
            # Anyone else gets a plausible profile, so enriching a pasted URL works in e2e.
            slug = linkedin.rstrip("/").rsplit("/", 1)[-1]
            words = [w for w in slug.split("-") if w.isalpha()]
            return PersonHit(
                provider=self.key,
                provider_id=f"fake-{slug}",
                name=" ".join(w.capitalize() for w in words) or slug,
                title="Senior Software Engineer",
                company="Example Systems",
                location="Toronto, Ontario, Canada",
                linkedin=linkedin,
                skills=["Go", "Postgres"],
                years=7,
                summary="Backend engineer.",
            )
        return None
