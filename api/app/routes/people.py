"""People: everyone across the recruiter's searches, one person's sheet, and the controls on a
person in a search.

- `GET /api/people?stage=&search=&q=&before=` lists people in searches, one row per person in
  a search, newest first. `stage` can repeat; `q` matches the name; `before` (a candidate id)
  pages back. `counts` gives the number at each stage for the same search and name filter, so
  the screen can offer them as tabs.
- `GET /api/people/{person_id}` answers the person sheet: the profile, how to reach them,
  never-contact, and each search they're in as a `person` card (fit reasons, stage and the next
  step with its controls). Their messages across searches are at
  `GET /api/people/{person_id}/timeline`.
- `POST /api/people/{person_id}/never-contact` puts them on the never-contact list; lifting it
  is `DELETE /api/never-contact/{person_id}`.
- `POST /api/candidates/{candidate_id}/{action}` runs `pause`, `resume`, `send_now`, `cancel`
  (stop an approved email in its wait or grace period) or `take_over` on one person in one
  search, the same as the person card's buttons, and answers the refreshed card.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app import cards, people, status
from app.auth import CurrentUser
from app.cards import person as person_card
from app.cards.base import ActionRefused, BadArgs, CardNotFound, key_of
from app.cards.people import Reach, SearchStatus, Stage, reach_of
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.routes.searches import owned_search
from app.shapes import NextStep, Origin, Profile, Rules
from app.tables import STAGES, Candidate, Person, Search, User

router = APIRouter(prefix="/api", tags=["people"], responses=UNAUTHENTICATED)

PAGE = 50
DoNotContact = Literal["opted_out", "bounced", "complained", "by_you"]
STAGE_NAMES: tuple[Stage, ...] = get_args(Stage)
assert set(STAGE_NAMES) == set(STAGES)
CandidateAction = Literal["pause", "resume", "send_now", "cancel", "take_over"]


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
    paused: bool
    do_not_contact: DoNotContact | None
    # The card for the person sheet.
    card_key: str
    created_at: datetime


class PeoplePage(BaseModel):
    people: list[PeopleRow]
    # People at each stage, for the same search and name filter.
    counts: dict[Stage, int]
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


def _matching(user: User, search: uuid.UUID | None, q: str | None) -> list[ColumnElement[bool]]:
    conds: list[ColumnElement[bool]] = [Candidate.user_id == user.id]
    if search is not None:
        conds.append(Candidate.search_id == search)
    if q and q.strip():
        conds.append(Person.name.ilike(f"%{q.strip()}%"))
    return conds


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
    counts: dict[Stage, int] = {s: by_stage.get(s, 0) for s in STAGE_NAMES}
    query = (
        select(Candidate, Person, Search)
        .join(Person, Person.id == Candidate.person_id)
        .join(Search, Search.id == Candidate.search_id)
        .where(*conds)
    )
    if stage:
        query = query.where(Candidate.stage.in_(stage))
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
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    out: list[PeopleRow] = []
    for c, p, s in rows[:limit]:
        profile = Profile.model_validate(p.profile)
        step = NextStep.model_validate(c.next_step) if c.next_step else None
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
                next_step_line=status.step_line(step, p.name, tz),
                paused=c.paused_at is not None,
                do_not_contact=p.do_not_contact,
                card_key=key_of(person_card.TYPE, person_card.ref_of(c)),
                created_at=c.created_at,
            )
        )
    total = sum(counts[s] for s in stage) if stage else sum(counts.values())
    return PeoplePage(
        people=out,
        counts=counts,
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
        profile=Profile.model_validate(p.profile),
        origin=Origin.model_validate(p.origin),
        reach=reach_of(p),
        do_not_contact=p.do_not_contact,
        do_not_contact_at=p.do_not_contact_at,
        last_contacted_at=p.last_contacted_at,
        created_at=p.created_at,
        candidates=[await person_card.card(session, c, p, s) for c, s in rows],
    )


@router.get("/people/{person_id}", response_model=PersonDetail, responses=errors(404))
async def get_person(person_id: uuid.UUID, user: CurrentUser, session: Session) -> PersonDetail:
    return await person_detail(session, user, await _person(session, user, person_id))


@router.post(
    "/people/{person_id}/never-contact", response_model=PersonDetail, responses=errors(404)
)
async def never_contact(person_id: uuid.UUID, user: CurrentUser, session: Session) -> PersonDetail:
    """Never contact this person again, in any search: everything waiting for them stops."""
    p = await _person(session, user, person_id)
    await people.stop_contact(session, p, "by_you", actor="you", why="On your never-contact list")
    await session.flush()
    return await person_detail(session, user, p)


@router.post(
    "/candidates/{candidate_id}/{action}",
    response_model=person_card.PersonCard,
    responses=errors(404, 409, 422),
)
async def candidate_action(
    candidate_id: uuid.UUID, action: CandidateAction, user: CurrentUser, session: Session
) -> object:
    try:
        return await cards.act(session, user, action, f"person:candidate:{candidate_id}", {})
    except CardNotFound:
        raise not_found("That person") from None
    except BadArgs as e:
        raise problem(422, "bad_args", str(e)) from None
    except ActionRefused as e:
        raise problem(409, "action_refused", str(e)) from None
