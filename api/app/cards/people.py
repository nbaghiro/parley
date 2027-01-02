"""The `people` card (`.docs/product.md`, Cards): a search's candidates as a scored list.

Ref: `search:<id>[:<filter>[:<limit>]]`, for example `search:0193...:proposed`. Filters:

- `proposed` (the default): still `new` and scoring at or above the bar;
- `new`: everyone waiting for a decision, scored or not;
- `approved`, `skipped`, `declined`, `bounced` (every address bounced: not a decline);
- `contacted`: everyone Parley has sent an email, whatever their stage now (`app.stats`);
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
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal, get_args

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, candidates, outreach, scoring, stats
from app.cards.base import Args, BadKey, CardData, Ref, card_search, key_of, ref_uuid
from app.outreach import AddressState
from app.people import elsewhere_for, excluded
from app.shapes import Brief, Rules
from app.tables import Candidate, EmailKind, Person, Search, SearchStatus, Stage, User

TYPE = "people"
Filter = Literal[
    "proposed", "new", "approved", "skipped", "contacted", "declined", "bounced", "all"
]
FILTERS: tuple[Filter, ...] = get_args(Filter)
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class ReachEmail(BaseModel):
    """One of the person's addresses. `status` is `found` until it's checked, then
    MillionVerifier's `verified`, `risky` or `invalid`."""

    email: str
    kind: EmailKind
    status: AddressState


class Reach(BaseModel):
    """How the person can be reached. `email` is the address Parley would write to next (see
    `app.addresses`), with its `email_status`: `missing` when there's none to use. `emails` is
    every address the person has, that one first, then personal before work."""

    email: str | None
    email_status: AddressState
    emails: list[ReachEmail]
    linkedin: str | None


def reach_of(p: Person, sent: Sequence[str] = ()) -> Reach:
    """`sent` lists the addresses emails to this candidate went to, so the address shown first
    is the one their conversation is on (`app.addresses.bound_of`)."""
    rows = addresses.ordered(p.emails)
    on = addresses.bound_of(p, sent)
    first = on if on is not None else addresses.first_choice(rows, datetime.now(UTC))
    listed = sorted(rows, key=lambda r: r is not first)
    return Reach(
        email=first.email if first else None,
        email_status=outreach.email_status(first),
        emails=[
            ReachEmail(email=r.email, kind=r.kind, status=outreach.email_status(r)) for r in listed
        ],
        linkedin=p.linkedin,
    )


class PersonRow(BaseModel):
    candidate_id: str
    name: str
    title: str
    company: str
    years: float | None
    location: str
    # 0 to 100, or null when not scored yet.
    fit: int | None
    # At or above the line, still `new`, and someone Parley may contact.
    proposed: bool
    reason: str
    stage: Stage
    # Parley has sent them an email.
    contacted: bool
    reach: Reach
    created_at: datetime
    # False for someone on the never-contact list or ruled out by the account's exclusions,
    # whom approving is refused for.
    can_approve: bool
    # Why Parley won't contact them, for the recruiter, or None.
    left_out: str | None


class PeopleCounts(BaseModel):
    proposed: int
    new: int
    approved: int
    skipped: int
    contacted: int
    declined: int
    bounced: int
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
    search_id = ref_uuid(ref, "search")
    asked = ref.args[0] if ref.args else "proposed"
    chosen = next((f for f in FILTERS if f == asked), None)
    if chosen is None:
        raise BadKey(f"{asked!r} isn't a people filter. Use one of: {', '.join(FILTERS)}.")
    limit = DEFAULT_LIMIT
    if len(ref.args) > 1:
        try:
            limit = max(1, min(MAX_LIMIT, int(ref.args[1])))
        except ValueError:
            raise BadKey(f"{ref.args[1]!r} isn't a number of rows.") from None
    return search_id, chosen, limit


def matches(filter: Filter, r: PersonRow) -> bool:
    if filter == "all":
        return True
    if filter == "proposed":
        return r.proposed
    if filter == "contacted":
        return r.contacted
    return r.stage == filter


def left_out(rules: Rules | None, p: Person) -> bool:
    """Parley may not contact this person: never contact, or the account's exclusions (the
    rule `candidates.propose` and `candidates.decide` apply)."""
    return why_left_out(rules, p) is not None


def why_left_out(rules: Rules | None, p: Person) -> str | None:
    if p.do_not_contact is not None:
        return "On your never-contact list, so Parley won't contact them."
    reason = excluded(rules, p) if rules is not None else None
    if reason is None:
        return None
    return f"{reason.removesuffix('.')}, so Parley won't contact them."


def row(
    c: Candidate,
    p: Person,
    brief: Brief,
    rules: Rules | None = None,
    sent: Sequence[str] = (),
    *,
    contacted: bool = False,
    held: str | None = None,
) -> PersonRow:
    """One person's row. `rules` are the account's, for its exclusions; `sent` the addresses
    emails to them have gone to (`app.addresses.sent_to`); `contacted` whether Parley has sent
    them an email (`app.stats.contacted_among`); `held` why another search has them
    (`app.people.elsewhere_for`)."""
    scored = scoring.score(c.stage, c.verdicts, brief)
    profile = p.profile
    why = why_left_out(rules, p) or held
    out = why is not None
    return PersonRow(
        candidate_id=str(c.id),
        name=p.name,
        title=profile.title,
        company=profile.company,
        years=profile.years,
        location=profile.location,
        fit=c.fit,
        proposed=scoring.proposed(c.stage, c.fit, brief.line.value) and not out,
        reason=scored.reason,
        stage=c.stage,
        contacted=contacted,
        reach=reach_of(p, sent),
        created_at=c.created_at,
        can_approve=c.stage in candidates.FROM["approve"] and not out,
        left_out=why,
    )


async def rows_for(session: AsyncSession, search: Search, rules: Rules) -> list[PersonRow]:
    """Every candidate in the search as a row, best fit first, people not scored yet last."""
    brief = search.brief
    found = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id)
            .order_by(Candidate.created_at, Candidate.id)
        )
    ).all()
    ids = [c.id for c, _ in found]
    sent = await addresses.sent_to(session, ids)
    emailed = await stats.contacted_among(session, ids)
    away = await elsewhere_for(session, [c for c, _ in found], approved=True)
    tz = rules.quiet_hours.tz
    rows = [
        row(
            c,
            p,
            brief,
            rules,
            sent.get(c.id, []),
            contacted=c.id in emailed,
            held=away[c.id].note(p.name, tz) if c.id in away else None,
        )
        for c, p in found
    ]
    rows.sort(key=lambda r: (r.fit is None, -(r.fit or 0)))
    return rows


def counts(rows: list[PersonRow]) -> PeopleCounts:
    return PeopleCounts(**{f: sum(1 for r in rows if matches(f, r)) for f in FILTERS})


async def card(
    session: AsyncSession, user: User, search: Search, filter: Filter, limit: int
) -> PeopleCard:
    every = await rows_for(session, search, user.rules)
    chosen = [r for r in every if matches(filter, r)]
    ref = ref_of(search, filter, limit if limit != DEFAULT_LIMIT else None)
    return PeopleCard(
        key=key_of(TYPE, ref),
        ref=ref,
        search_id=str(search.id),
        search_title=search.title,
        search_status=search.status,
        filter=filter,
        limit=limit,
        line=search.brief.line.value,
        total=len(chosen),
        counts=counts(every),
        rows=chosen[:limit],
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> PeopleCard:
    search_id, filter, limit = parse(ref)
    return await card(session, user, await card_search(session, user, search_id), filter, limit)


async def _decide(
    session: AsyncSession, user: User, ref: Ref, args: Args, decision: candidates.Choice
) -> None:
    search_id, _, _ = parse(ref)
    search = await card_search(session, user, search_id)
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
    search = await card_search(session, user, search_id)
    await candidates.in_search(session, search, candidates.ids_from(args))


ACTIONS = {"approve": approve, "skip": skip, "undo": undo, "open": open_person}
