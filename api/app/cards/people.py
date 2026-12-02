"""The `people` card (plan section 5): a search's candidates as a scored list.

Ref: `search:<id>[:<filter>[:<limit>]]`, for example `search:0193...:proposed`. Filters:

- `proposed` (the default): still `new` and scoring at or above the bar;
- `new`: everyone waiting for a decision, scored or not;
- `approved`, `skipped`, `declined`;
- `contacted`: contacted, replied, interested or handed off;
- `all`.

Rows are sorted by fit, highest first, with people not scored yet last; `limit` (default 20, up
to 100) caps the rows, and `total` counts everyone the filter matches. `counts` gives the total
for every filter, so the card can offer them as tabs.

Actions, each taking `candidate_id` or `candidate_ids` (several selected at once, all or none):
`approve`, `skip`, `undo` (back to waiting), and `open`, which checks the person is in this
search and returns the card unchanged; the web app then opens `person:candidate:<id>` in the
candidate sheet.
"""

import uuid
from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, outreach, scoring
from app.cards.base import Args, BadKey, CardData, CardNotFound, Ref, key_of
from app.outreach import EmailStatus
from app.shapes import Brief, Profile
from app.tables import Candidate, Person, Search, User

TYPE = "people"
Filter = Literal["proposed", "new", "approved", "skipped", "contacted", "declined", "all"]
FILTERS: tuple[str, ...] = get_args(Filter)
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
IN_CONVERSATION = frozenset({"contacted", "replied", "interested", "handed_off"})
Stage = Literal[
    "new", "approved", "skipped", "contacted", "replied", "interested", "declined", "handed_off"
]
SearchStatus = Literal["draft", "running", "paused", "closed"]


class Reach(BaseModel):
    """How the person can be reached. Email is a work address only.

    `email_status` is the person's: `missing` without an address, `found` for one that hasn't
    been checked, then MillionVerifier's `verified`, `risky` or `invalid`."""

    email: str | None
    email_status: EmailStatus
    linkedin: str | None


def reach_of(p: Person) -> Reach:
    return Reach(email=p.email, email_status=outreach.email_status(p), linkedin=p.linkedin)


class PersonRow(BaseModel):
    candidate_id: str
    name: str
    title: str
    company: str
    years: float | None
    location: str
    # 0 to 100, or null when not scored yet.
    fit: int | None
    proposed: bool
    reason: str
    stage: Stage
    reach: Reach
    created_at: datetime


class PeopleCounts(BaseModel):
    proposed: int
    new: int
    approved: int
    skipped: int
    contacted: int
    declined: int
    all: int


class PeopleCard(CardData):
    type: Literal["people"] = "people"
    search_id: str
    search_title: str
    search_status: SearchStatus
    filter: Filter
    limit: int
    # The bar: proposed means a fit at or above it.
    line: int
    total: int
    counts: PeopleCounts
    rows: list[PersonRow]


def ref_of(search: Search | uuid.UUID, filter: str = "proposed", limit: int | None = None) -> str:
    search_id = search.id if isinstance(search, Search) else search
    parts = [f"search:{search_id}", filter]
    if limit is not None:
        parts.append(str(limit))
    return ":".join(parts)


def parse(ref: Ref) -> tuple[uuid.UUID, Filter, int]:
    if ref.kind != "search":
        raise CardNotFound
    try:
        search_id = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    chosen = ref.args[0] if ref.args else "proposed"
    if chosen not in FILTERS:
        raise BadKey(f"{chosen!r} isn't a people filter. Use one of: {', '.join(FILTERS)}.")
    limit = DEFAULT_LIMIT
    if len(ref.args) > 1:
        try:
            limit = max(1, min(MAX_LIMIT, int(ref.args[1])))
        except ValueError:
            raise BadKey(f"{ref.args[1]!r} isn't a number of rows.") from None
    return search_id, chosen, limit  # type: ignore[return-value]


async def _search(session: AsyncSession, user: User, search_id: uuid.UUID) -> Search:
    search = await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )
    if search is None:
        raise CardNotFound
    return search


def matches(filter: str, stage: str, proposed: bool) -> bool:
    if filter == "all":
        return True
    if filter == "proposed":
        return proposed
    if filter == "contacted":
        return stage in IN_CONVERSATION
    return stage == filter


def row(c: Candidate, p: Person, brief: Brief) -> PersonRow:
    scored = scoring.score(c.stage, c.verdicts, brief)
    profile = Profile.model_validate(p.profile)
    return PersonRow(
        candidate_id=str(c.id),
        name=p.name,
        title=profile.title,
        company=profile.company,
        years=profile.years,
        location=profile.location,
        fit=c.fit,
        proposed=scoring.proposed(c.stage, c.fit, brief.line.value),
        reason=scored.reason,
        stage=c.stage,
        reach=reach_of(p),
        created_at=c.created_at,
    )


async def rows_for(session: AsyncSession, search: Search) -> list[PersonRow]:
    """Every candidate in the search as a row, best fit first, people not scored yet last."""
    brief = Brief.model_validate(search.brief)
    found = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id)
            .order_by(Candidate.created_at, Candidate.id)
        )
    ).all()
    rows = [row(c, p, brief) for c, p in found]
    rows.sort(key=lambda r: (r.fit is None, -(r.fit or 0)))
    return rows


def counts(rows: list[PersonRow]) -> PeopleCounts:
    return PeopleCounts(
        **{f: sum(1 for r in rows if matches(f, r.stage, r.proposed)) for f in FILTERS}
    )


async def card(session: AsyncSession, search: Search, filter: Filter, limit: int) -> PeopleCard:
    every = await rows_for(session, search)
    chosen = [r for r in every if matches(filter, r.stage, r.proposed)]
    ref = ref_of(search, filter, limit if limit != DEFAULT_LIMIT else None)
    return PeopleCard(
        key=key_of(TYPE, ref),
        ref=ref,
        search_id=str(search.id),
        search_title=search.title,
        search_status=search.status,
        filter=filter,
        limit=limit,
        line=Brief.model_validate(search.brief).line.value,
        total=len(chosen),
        counts=counts(every),
        rows=chosen[:limit],
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PeopleCard:
    search_id, filter, limit = parse(ref)
    return await card(session, await _search(session, user, search_id), filter, limit)


async def _decide(
    session: AsyncSession, user: User, ref: Ref, args: Args, decision: candidates.Choice
) -> None:
    search_id, _, _ = parse(ref)
    search = await _search(session, user, search_id)
    chosen = await candidates.in_search(session, search, candidates.ids_from(args))
    why = {
        "approve": "Approved from the shortlist",
        "skip": "Skipped from the shortlist",
        "undo": "Moved back from the shortlist",
    }[decision]
    await candidates.decide(session, search, chosen, decision, actor="you", why=why)


async def approve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, args, "approve")


async def skip(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, args, "skip")


async def undo(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, args, "undo")


async def open_person(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    search_id, _, _ = parse(ref)
    search = await _search(session, user, search_id)
    await candidates.in_search(session, search, candidates.ids_from(args))


ACTIONS = {"approve": approve, "skip": skip, "undo": undo, "open": open_person}
