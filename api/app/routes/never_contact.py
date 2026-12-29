"""The never-contact list: people Parley never contacts, in any search.

- `GET /api/never-contact` lists the recruiter's people with `do_not_contact` set, newest
  first, with the reason: `opted_out`, `bounced`, `complained` or `by_you`.
- `POST /api/never-contact {value}` adds an email address or a LinkedIn profile URL (`by_you`).
  Someone Parley hasn't met yet is added as a person, so finding them later still matches.
  Everything waiting for them stops. Adding one that's already there answers that entry.
- `DELETE /api/never-contact/{person_id}` lifts an entry the recruiter added. One from an
  opt-out, a bounce or a complaint answers 409 `action_refused`.

Companies and email domains to leave out are the account's `rules.exclude`, in Settings.
"""

import re
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import addresses, people
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.imports import name_from_slug, normalize_linkedin
from app.shapes import Origin, Profile
from app.tables import DoNotContact, Person

router = APIRouter(prefix="/api", tags=["never_contact"], responses=UNAUTHENTICATED)

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class NeverContactOut(BaseModel):
    person_id: str
    name: str
    # The first of `emails`, personal before work.
    email: str | None
    emails: list[str]
    linkedin: str | None
    reason: DoNotContact
    since: datetime


class NewEntry(BaseModel):
    value: str = Field(min_length=1, max_length=320)


def normalize(value: str) -> tuple[str | None, str | None] | None:
    """(email, linkedin) for an address or a profile URL, or None for anything else."""
    text = value.strip()
    if _EMAIL.match(text):
        return text.lower(), None
    url = normalize_linkedin(text)
    return (None, url) if url else None


def _out(p: Person) -> NeverContactOut:
    assert p.do_not_contact is not None
    assert p.do_not_contact_at is not None
    return NeverContactOut(
        person_id=str(p.id),
        name=p.name,
        email=next(iter(addresses.emails_of(p)), None),
        emails=addresses.emails_of(p),
        linkedin=p.linkedin,
        reason=p.do_not_contact,
        since=p.do_not_contact_at,
    )


@router.get("/never-contact", response_model=list[NeverContactOut])
async def list_entries(user: CurrentUser, session: Session) -> list[NeverContactOut]:
    rows = await session.scalars(
        select(Person)
        .where(Person.user_id == user.id, Person.do_not_contact.is_not(None))
        .order_by(Person.do_not_contact_at.desc(), Person.id.desc())
    )
    return [_out(p) for p in rows.all()]


@router.post(
    "/never-contact", status_code=201, response_model=NeverContactOut, responses=errors(422)
)
async def add_entry(body: NewEntry, user: CurrentUser, session: Session) -> NeverContactOut:
    found = normalize(body.value)
    if found is None:
        raise problem(
            422,
            "bad_value",
            "That isn't an email address or a LinkedIn profile URL (linkedin.com/in/...).",
        )
    email, linkedin = found
    person = await people.by_address(session, user.id, email=email, linkedin=linkedin)
    if person is None:
        name = email.split("@")[0] if email else name_from_slug(linkedin or "")
        person = Person(
            user_id=user.id,
            name=name,
            linkedin=linkedin,
            profile=Profile(),
            origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
        )
        session.add(person)
        await session.flush()
        await addresses.add(session, person, email, source="you")
    await people.stop_contact(
        session, person, "by_you", actor="you", why="On your never-contact list"
    )
    return _out(person)


@router.delete("/never-contact/{person_id}", status_code=204, responses=errors(404, 409))
async def remove_entry(person_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    person = await session.scalar(
        select(Person).where(
            Person.id == person_id,
            Person.user_id == user.id,
            Person.do_not_contact.is_not(None),
        )
    )
    if person is None:
        raise not_found("That entry")
    if not await people.allow_contact(session, person):
        raise problem(
            409,
            "action_refused",
            "This person asked not to be contacted, or their address bounced, so they stay on "
            "the list.",
        )
    return Response(status_code=204)
