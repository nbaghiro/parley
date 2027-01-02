"""People: everyone across the recruiter's searches, one person's sheet, and the controls on a
person in a search.

- `GET /api/people?stage=&search=&q=&before=` lists people in searches, one row per person in
  a search, newest first. `stage` can repeat; `q` matches the name; `before` (a candidate id)
  pages back. `counts` gives the number at each stage for the same search and name filter, so
  the screen can offer them as tabs, and `everyone` the number of people in all. Two stages
  count the way Today does (`app.stats`): `contacted` is everyone Parley has sent an email, so
  it includes people who replied or declined since, and `handed_off` includes a hand-off still
  waiting in Needs you. Filtering by either lists the same people.
- `GET /api/people/{person_id}` answers the person sheet: the profile, how to reach them,
  never-contact, and each search they're in as a `person` card (fit reasons, stage and the next
  step with its controls). Their messages across searches are at
  `GET /api/people/{person_id}/timeline`.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, scoring, stats, status
from app.auth import CurrentUser
from app.cards import person as person_card
from app.cards.base import key_of
from app.cards.people import Reach, left_out, reach_of
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.people import elsewhere_for
from app.routes.searches import owned_search
from app.shapes import NextStep, Origin, Profile
from app.tables import (
    STAGES,
    Candidate,
    Decision,
    DoNotContact,
    Person,
    Search,
    SearchStatus,
    Stage,
    User,
)

router = APIRouter(prefix="/api", tags=["people"], responses=UNAUTHENTICATED)

PAGE = 50


class PeopleRow(BaseModel):
    candidate_id: str
    person_id: str
    name: str
    title: str
    company: str
    location: str
    search_id: str
    search_title: str
    search_status: SearchStatus
    stage: Stage
    fit: int | None
    next_step: NextStep | None
    next_step_line: str
    # They're paused, their search is, or everything is (`candidates.is_paused`).
    paused: bool
    # Parley handed them to the recruiter and the hand-off waits in Needs you.
    handoff_waiting: bool
    do_not_contact: DoNotContact | None
    card_key: str
    created_at: datetime


class PeoplePage(BaseModel):
    people: list[PeopleRow]
    # People at each stage, for the same search and name filter.
    counts: dict[Stage, int]
    everyone: int
    total: int
    before: str | None


class PersonDetail(BaseModel):
    id: str
    name: str
    profile: Profile
    origin: Origin
    reach: Reach
    do_not_contact: DoNotContact | None
    do_not_contact_at: datetime | None
    last_contacted_at: datetime | None
    created_at: datetime
    # Each search they're in, newest first.
    candidates: list[person_card.PersonCard]


def _proposed(user: User, c: Candidate, p: Person, s: Search) -> bool | None:
    """For someone new: proposed to the recruiter, or scored below the line. None when neither
    applies (not scored yet, or left out by the exclusions)."""
    if c.stage != "new" or c.fit is None:
        return None
    if c.fit < s.brief.line.value:
        return False
    return None if left_out(user.rules, p) else scoring.proposed(c.stage, c.fit, s.brief.line.value)


def _matching(user: User, search: uuid.UUID | None, q: str | None) -> list[ColumnElement[bool]]:
    conds: list[ColumnElement[bool]] = [Candidate.user_id == user.id]
    if search is not None:
        conds.append(Candidate.search_id == search)
    if q and q.strip():
        conds.append(Person.name.icontains(q.strip(), autoescape=True))
    return conds


def _at(stage: Stage) -> ColumnElement[bool]:
    if stage == "contacted":
        return stats.contacted()
    if stage == "handed_off":
        return stats.handed_off()
    return Candidate.stage == stage


async def _count(session: AsyncSession, conds: list[ColumnElement[bool]]) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(Candidate)
        .join(Person, Person.id == Candidate.person_id)
        .where(*conds)
    )
    return int(n or 0)


async def _person(session: AsyncSession, user: User, person_id: uuid.UUID) -> Person:
    found = await session.scalar(
        select(Person).where(Person.id == person_id, Person.user_id == user.id)
    )
    if found is None:
        raise not_found("That person")
    return found


@router.get("/people", response_model=PeoplePage, responses=errors(404, 422))
async def list_people(
    user: CurrentUser,
    session: Session,
    stage: Annotated[list[Stage] | None, Query()] = None,
    search: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> PeoplePage:
    if search is not None:
        await owned_search(session, user, search)
    conds = _matching(user, search, q)
    counted = (
        await session.execute(
            select(Candidate.stage, func.count())
            .join(Person, Person.id == Candidate.person_id)
            .where(*conds)
            .group_by(Candidate.stage)
        )
    ).all()
    by_stage = {s: int(n) for s, n in counted}
    counts: dict[Stage, int] = {s: by_stage.get(s, 0) for s in STAGES}
    for worked_out in ("contacted", "handed_off"):
        counts[worked_out] = await _count(session, [*conds, _at(worked_out)])
    query = (
        select(Candidate, Person, Search)
        .join(Person, Person.id == Candidate.person_id)
        .join(Search, Search.id == Candidate.search_id)
        .where(*conds)
    )
    if stage:
        query = query.where(or_(*(_at(s) for s in stage)))
    if before is not None:
        cursor = await session.scalar(
            select(Candidate.created_at).where(Candidate.id == before, Candidate.user_id == user.id)
        )
        if cursor is None:
            raise problem(422, "bad_cursor", "That page of people couldn't be found.")
        query = query.where(tuple_(Candidate.created_at, Candidate.id) < tuple_(cursor, before))
    rows = (
        await session.execute(
            query.order_by(Candidate.created_at.desc(), Candidate.id.desc()).limit(limit + 1)
        )
    ).all()
    more = len(rows) > limit
    shown = [c.id for c, _, _ in rows[:limit]]
    waiting = (
        set(
            (
                await session.scalars(
                    select(Decision.candidate_id).where(
                        Decision.candidate_id.in_(shown),
                        Decision.kind == "handoff",
                        Decision.status == "open",
                    )
                )
            ).all()
        )
        if shown
        else set()
    )
    tz = user.rules.quiet_hours.tz
    away = await elsewhere_for(
        session, [c for c, _, _ in rows[:limit] if c.stage in ("new", "skipped")], approved=True
    )
    out: list[PeopleRow] = []
    for c, p, s in rows[:limit]:
        profile = p.profile
        step = c.next_step
        held = away.get(c.id)
        out.append(
            PeopleRow(
                candidate_id=str(c.id),
                person_id=str(p.id),
                name=p.name,
                title=profile.title,
                company=profile.company,
                location=profile.location,
                search_id=str(s.id),
                search_title=s.title,
                search_status=s.status,
                stage=c.stage,
                fit=c.fit,
                next_step=step,
                next_step_line=held.note(p.name, tz)
                if held
                else status.step_line(step, p.name, tz, proposed=_proposed(user, c, p, s)),
                paused=candidates.is_paused(user, s, c),
                handoff_waiting=c.id in waiting and c.stage != "declined",
                do_not_contact=p.do_not_contact,
                card_key=key_of(person_card.TYPE, person_card.ref_of(c)),
                created_at=c.created_at,
            )
        )
    everyone = sum(by_stage.values())
    total = await _count(session, [*conds, or_(*(_at(s) for s in stage))]) if stage else everyone
    return PeoplePage(
        people=out,
        counts=counts,
        everyone=everyone,
        total=total,
        before=out[-1].candidate_id if more and out else None,
    )


async def person_detail(session: AsyncSession, user: User, p: Person) -> PersonDetail:
    rows = (
        await session.execute(
            select(Candidate, Search)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.person_id == p.id, Candidate.user_id == user.id)
            .order_by(Candidate.created_at.desc(), Candidate.id.desc())
        )
    ).all()
    return PersonDetail(
        id=str(p.id),
        name=p.name,
        profile=p.profile,
        origin=p.origin,
        reach=reach_of(p),
        do_not_contact=p.do_not_contact,
        do_not_contact_at=p.do_not_contact_at,
        last_contacted_at=p.last_contacted_at,
        created_at=p.created_at,
        candidates=[await person_card.card(session, user, c, p, s) for c, s in rows],
    )


@router.get("/people/{person_id}", response_model=PersonDetail, responses=errors(404))
async def get_person(person_id: uuid.UUID, user: CurrentUser, session: Session) -> PersonDetail:
    return await person_detail(session, user, await _person(session, user, person_id))
