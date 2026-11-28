"""People search on the recruiter's own key (plan sections 2 and 9): People Data Labs and Apollo.

Both adapters (`app.providers.pdl`, `app.providers.apollo`, ported from Sourcewell's
`ext/pdl.py` and `ext/apollo.py`) speak the same small contract:

- `search(query, limit, cursor)` returns a page of `PersonHit`s and the cursor for the next one;
- `enrich(linkedin=, email=, name=, company=, provider_id=)` fills in one person, or None;
- `verify_key()` says whether the provider accepts the key, when it's saved in Settings.

A failure raises `ProviderError`, never an empty page: "the provider is down" and "nobody
matched" must not look the same. `rejected` marks a key the provider refused (401 or 403), which
the caller records on the connection so Settings can show it.

`providers_for(session, user)` builds the adapters for the recruiter's working connections, in
a fixed order (People Data Labs, then Apollo). With `FAKE_PROVIDERS=true` (tests and `make e2e`)
the adapters are `app.providers.fake_people.FakePeople`, which never touches the network.
"""

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.settings import get_settings
from app.shapes import Brief, CareerItem
from app.tables import Connection, User

SearchProvider = Literal["pdl", "apollo"]
SEARCH_PROVIDERS: tuple[SearchProvider, ...] = ("pdl", "apollo")
NAMES: dict[str, str] = {
    "pdl": "People Data Labs",
    "apollo": "Apollo",
    "findymail": "Findymail",
    "millionverifier": "MillionVerifier",
    "gmail": "Gmail",
}

# Parley works in Canada and the United States (plan section 1).
COUNTRIES = ("canada", "united states")


@dataclass(frozen=True)
class Query:
    """What to look for, read from the search's brief."""

    titles: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    companies: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)


@dataclass
class PersonHit:
    provider: SearchProvider
    provider_id: str | None
    name: str
    title: str = ""
    company: str = ""
    location: str = ""
    email: str | None = None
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
    def __init__(self, provider: str, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message
        self.status = status

    @property
    def rejected(self) -> bool:
        """The provider refused the key itself, not just this request."""
        return self.status in (401, 403)

    def __str__(self) -> str:
        return f"{NAMES.get(self.provider, self.provider)}: {self.message}"


class PeopleProvider(Protocol):
    @property
    def key(self) -> SearchProvider: ...

    @property
    def name(self) -> str: ...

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

    async def verify_key(self) -> bool: ...


def excluded(hit: PersonHit, exclude: list[str]) -> bool:
    """Whether the hit works at a company the brief excludes, compared case-insensitively and
    ignoring punctuation and spacing ("Lumen Pay" matches "lumen-pay" and "LUMEN PAY")."""
    company = _company_key(hit.company)
    return bool(company) and any(company == _company_key(name) for name in exclude)


def _company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# --- the query -------------------------------------------------------------------------------

_SHORT = 40


def _keyword(must: str) -> str | None:
    """A must-have as a search keyword: short phrases only, minus the years requirement."""
    text = re.sub(r"\b\d+\+?\s*years?\b.*", "", must, flags=re.I).strip(" ,.-")
    text = re.sub(r"\b(experience|in production|background)\b", "", text, flags=re.I).strip(" ,.-")
    if not text or len(text) > _SHORT:
        return None
    return text


def query_from_brief(brief: Brief) -> Query:
    criteria = brief.criteria.value
    role = brief.role.value
    titles = [t for t in criteria.titles if t.strip()] or ([role.title] if role.title else [])
    locations = [loc for loc in criteria.locations if loc.strip()]
    if not locations and role.location:
        locations = [
            part.strip()
            for part in re.split(r"\bor\b|/|;", role.location)
            if part.strip() and "remote" not in part.lower()
        ]
    keywords = [k for m in criteria.must if (k := _keyword(m))][:4]
    return Query(
        titles=titles[:6],
        locations=locations[:6],
        keywords=keywords,
        companies=[c for c in criteria.companies if c.strip()][:10],
        exclude=[e for e in criteria.exclude if e.strip()][:10],
    )


# --- the recruiter's providers ---------------------------------------------------------------


def adapter(provider: SearchProvider, key: str) -> PeopleProvider:
    if get_settings().fake_providers:
        from app.providers.fake_people import FakePeople

        return FakePeople(provider, key)
    if provider == "pdl":
        from app.providers.pdl import PDLProvider

        return PDLProvider(key)
    from app.providers.apollo import ApolloProvider

    return ApolloProvider(key)


async def connections_for(session: AsyncSession, user: User) -> list[Connection]:
    """The recruiter's search connections that are working, People Data Labs first."""
    rows = (
        await session.scalars(
            select(Connection).where(
                Connection.user_id == user.id,
                Connection.provider.in_(SEARCH_PROVIDERS),
                Connection.status == "ok",
            )
        )
    ).all()
    return sorted(rows, key=lambda c: SEARCH_PROVIDERS.index(c.provider))


async def providers_for(
    session: AsyncSession, user: User
) -> list[tuple[Connection, PeopleProvider]]:
    out: list[tuple[Connection, PeopleProvider]] = []
    for connection in await connections_for(session, user):
        try:
            key = crypto.unseal(connection.secret)
        except crypto.Unsealable:
            continue
        out.append((connection, adapter(connection.provider, key)))  # type: ignore[arg-type]
    return out


def hint(key: str) -> str:
    """How a saved key is labelled in Settings: never the key, only its last four characters."""
    return f"Key ending {key[-4:]}" if len(key) >= 8 else "Key saved"
