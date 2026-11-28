"""An in-process stand-in for People Data Labs and Apollo (`FAKE_PROVIDERS=true`).

Tests and `make e2e` use it in place of the real adapters; it never touches the network. It
holds a fixed pool of invented people (every address is on an `.example` domain, so nothing can
reach a real person) and answers searches from it, most relevant first, a page at a time.

Keys steer it into the states that are otherwise hard to reach:

- a key starting with `bad` or `invalid` is refused (`verify_key` is False, and a search raises
  a 401 `ProviderError`, as a revoked key would);
- a key containing `revoked` is accepted when saved, then refused (401) when a search runs,
  as a key revoked after it was saved would be;
- a key containing `unreachable` is accepted when saved, but every search fails as if the
  provider were down;
- a key containing `empty` finds nobody;
- a key containing `slow` answers every search and lookup after `SLOW_SECONDS`, so the status
  line Parley shows while it waits ("Searching People Data Labs", "Filling in <name>'s
  profile") stays up long enough for a browser test to read it;
- a key containing `short` finds only the `SHORT` most relevant people, so a search runs on to
  the next provider (which, holding the same pool, returns those people again first).

Like People Data Labs (`must_not`) and Apollo (`organization_not_names`), a search leaves out
people at the brief's excluded companies.
"""

import asyncio
import re
from dataclasses import replace

from app.providers.people import (
    PersonHit,
    ProviderError,
    Query,
    SearchPage,
    SearchProvider,
    excluded,
)
from app.shapes import CareerItem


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
    email: bool = True,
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
    return PersonHit(
        provider="pdl",
        provider_id=f"fake-{n:02d}",
        name=name,
        title=title,
        company=company,
        location=location,
        email=f"{slug.split('-')[0]}@{domain}" if email else None,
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
        email=False,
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
        "Engineering Manager, Payments",
        "Fernpay",
        "Remote, Canada",
        13,
        ["payments", "leadership"],
        "Manages the payments platform group; hands-on less than before.",
        email=False,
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


# How many people a `short` key finds.
SHORT = 4
# How long a `slow` key takes to answer.
SLOW_SECONDS = 2.0


class FakePeople:
    def __init__(self, provider: SearchProvider, api_key: str) -> None:
        self.key = provider
        self.name = "People Data Labs" if provider == "pdl" else "Apollo"
        self._api_key = api_key.lower()

    async def _check(self) -> None:
        if "slow" in self._api_key:
            await asyncio.sleep(SLOW_SECONDS)
        if self._api_key.startswith(("bad", "invalid")) or "revoked" in self._api_key:
            raise ProviderError(self.key, "answered 401", status=401)
        if "unreachable" in self._api_key:
            raise ProviderError(self.key, "couldn't be reached (ConnectError)")

    async def search(self, query: Query, *, limit: int, cursor: str | None = None) -> SearchPage:
        await self._check()
        if "empty" in self._api_key:
            return SearchPage(hits=[], total=0)
        pool = [p for p in POOL if not excluded(p, query.exclude)]
        ranked = sorted(pool, key=lambda p: (-_relevance(p, query), p.provider_id or ""))
        relevant = [p for p in ranked if _relevance(p, query) > 0] or ranked
        if "short" in self._api_key:
            relevant = relevant[:SHORT]
        start = int(cursor) if cursor and cursor.isdigit() else 0
        page = [replace(p, provider=self.key) for p in relevant[start : start + limit]]
        end = start + len(page)
        return SearchPage(
            hits=page,
            total=len(relevant),
            cursor=str(end) if end < len(relevant) else None,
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
        await self._check()
        for p in POOL:
            if (
                (provider_id and p.provider_id == provider_id)
                or (linkedin and p.linkedin == linkedin)
                or (email and p.email == email)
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

    async def verify_key(self) -> bool:
        return not self._api_key.startswith(("bad", "invalid"))
