"""People search on Parley's own People Data Labs key (`.docs/integrations.md` section 3).

The adapter (`app.providers.pdl`, ported from Sourcewell's `ext/pdl.py`) speaks a small
contract:

- `search(query, limit, cursor)` returns a page of `PersonHit`s and the cursor for the next one;
- `enrich(linkedin=, email=, name=, company=, provider_id=)` fills in one person, or None.

A failure raises `ProviderError`, never an empty page: "the provider is down" and "nobody
matched" must not look the same. `rejected` marks a key PDL refused (401 or 403), which is
Parley's problem to fix, not the recruiter's, so it's logged as an error and the round treats
it like an outage.

`people_search(user)` is the adapter every search uses, or None when `PDL_API_KEY` isn't set
(then sourcing only scores the people a recruiter imports). With `FAKE_PROVIDERS=true` (tests
and `make e2e`) it's `app.providers.fake_people.FakePeople`, switched on per account through
`/api/dev/people-search`, which never touches the network.
"""

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.settings import get_settings
from app.shapes import Brief, CareerItem
from app.tables import EmailKind, User

SearchProvider = Literal["pdl"]
NAMES: dict[str, str] = {
    "pdl": "People Data Labs",
    "findymail": "Findymail",
    "millionverifier": "MillionVerifier",
    "gmail": "Gmail",
}

# Parley works in Canada and the United States (`.docs/product.md`, Decisions).
COUNTRIES = ("canada", "united states")


@dataclass(frozen=True)
class Query:
    """What to look for, read from the search's brief."""

    titles: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    companies: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    # The role takes people working remotely, so `locations` rank people rather than limit them.
    remote: bool = False
    # The provider ids of people the search already has, oldest first, so a later round doesn't
    # pay for them again (`app.providers.pdl.skipped_ids` keeps the newest the provider takes).
    skip_ids: list[str] = field(default_factory=list)


@dataclass
class PersonHit:
    provider: SearchProvider
    provider_id: str | None
    name: str
    title: str = ""
    company: str = ""
    location: str = ""
    # Every address the provider gave, personal and work, and the kind it gives each.
    emails: list[str] = field(default_factory=list)
    kinds: dict[str, EmailKind] = field(default_factory=dict)
    linkedin: str | None = None
    skills: list[str] = field(default_factory=list)
    years: float | None = None
    summary: str = ""
    career: list[CareerItem] = field(default_factory=list)


@dataclass(frozen=True)
class SearchPage:
    hits: list[PersonHit]
    total: int | None = None
    # Pass back as `cursor` for the next page; None when there isn't one.
    cursor: str | None = None


class ProviderError(Exception):
    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message
        self.status = status
        self.retry_after = retry_after

    @property
    def rejected(self) -> bool:
        """The provider refused the key itself, not just this request."""
        return self.status in (401, 403)

    @property
    def out_of_credits(self) -> bool:
        """The key has used its credits for the month (PDL's 402)."""
        return self.status == 402

    @property
    def rate_limited(self) -> bool:
        """Too many requests for now (429): the same request works once `retry_after` passes."""
        return self.status == 429

    def __str__(self) -> str:
        return f"{NAMES.get(self.provider, self.provider)}: {self.message}"


class PeopleProvider(Protocol):
    @property
    def key(self) -> SearchProvider: ...

    @property
    def name(self) -> str: ...

    # The seconds a rate limit lasts when the provider doesn't say (PDL's is a minute).
    @property
    def rate_window(self) -> float: ...

    async def search(
        self, query: Query, *, limit: int, cursor: str | None = None
    ) -> SearchPage: ...

    async def enrich(
        self,
        *,
        linkedin: str | None = None,
        email: str | None = None,
        name: str | None = None,
        company: str | None = None,
        provider_id: str | None = None,
    ) -> PersonHit | None: ...


def excluded(hit: PersonHit, exclude: list[str]) -> bool:
    """Whether the hit works at a company the brief excludes, compared case-insensitively and
    ignoring punctuation and spacing ("Lumen Pay" matches "lumen-pay" and "LUMEN PAY")."""
    company = _company_key(hit.company)
    return bool(company) and any(company == _company_key(name) for name in exclude)


def excluded_domain(hit: PersonHit, domains: list[str]) -> bool:
    """Whether any of the hit's addresses is on one of the account's excluded email domains, or
    a subdomain of one, the same comparison `app.people.excluded` makes before a send."""
    return any(domain_excluded(e, domains) for e in hit.emails)


def domain_excluded(email: str, domains: list[str]) -> str | None:
    """The address's domain when it's one of `domains` or a subdomain of one, else None."""
    if "@" not in email:
        return None
    domain = email.rsplit("@", 1)[1].lower()
    for d in domains:
        wanted = d.lower().lstrip("@").strip()
        if wanted and (domain == wanted or domain.endswith("." + wanted)):
            return domain
    return None


def _company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_SHORT = 40


def _keyword(must: str) -> str | None:
    """A must-have as a search keyword: short phrases only, minus the years requirement."""
    text = re.sub(r"\b\d+\+?\s*years?\b.*", "", must, flags=re.I).strip(" ,.-")
    text = re.sub(r"\b(experience|in production|at scale|background)\b", "", text, flags=re.I)
    text = text.strip(" ,.-")
    if not text or len(text) > _SHORT:
        return None
    return text


def query_from_brief(brief: Brief) -> Query:
    criteria = brief.criteria.value
    role = brief.role.value
    titles = [t for t in criteria.titles if t.strip()] or ([role.title] if role.title else [])
    places = [loc.strip() for loc in criteria.locations if loc.strip()]
    if not places and role.location:
        places = [p.strip() for p in re.split(r"\bor\b|/|;", role.location) if p.strip()]
    remote = [p for p in [*places, role.location] if re.search(r"\bremote\b", p, re.I)]
    locations = [p for p in places if p not in remote]
    keywords = [k for m in criteria.must if (k := _keyword(m))][:4]
    return Query(
        titles=titles[:6],
        locations=locations[:6],
        keywords=keywords,
        companies=[c for c in criteria.companies if c.strip()][:10],
        exclude=[e for e in criteria.exclude if e.strip()][:10],
        remote=bool(remote),
    )


def people_search(user: User) -> PeopleProvider | None:
    """The people search for this recruiter's searches: People Data Labs on Parley's key, or
    None when it isn't configured."""
    settings = get_settings()
    if settings.fakes("pdl"):
        from app.providers.fake_people import FakePeople, mode_for

        mode = mode_for(user.id)
        return None if mode == "off" else FakePeople(mode, user.id)
    if not settings.pdl_api_key:
        return None
    from app.providers.pdl import PDLProvider

    return PDLProvider(settings.pdl_api_key)
