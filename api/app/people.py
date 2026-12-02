"""People (`.docs/data-model.md` sections 2.4 and 6): someone the recruiter might contact, once
per recruiter, and the never-contact rules that hold across every search.

- **Finding someone again** matches the recruiter's existing row by LinkedIn URL, then email
  (both unique per recruiter), then the provider's id, then name and current company when
  neither URL nor email contradicts. A match fills in the URL or email the row lacks, so a
  verified email is checked once and an opt-out holds in every search.
- **Never contact** is `person.do_not_contact` (`opted_out`, `bounced`, `complained`, `by_you`)
  and the account's `rules.exclude` (companies and email domains). `stop_contact` sets it and
  stops everything waiting: the person is declined in every search, drafts and approved
  messages are cancelled and their open decisions withdrawn. Only `by_you` can be lifted.
- **Retention**: a person sourced from a provider gets `delete_after` 90 days ahead, cleared
  when they're approved in any search. `sweep` deletes the expired, and reduces an opted-out
  person to name, email and LinkedIn instead, so finding them again still matches.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions
from app.activity import Actor, record
from app.imports import person_key
from app.shapes import FileRef, Origin, OriginKind, Profile, Rules, dump
from app.tables import Candidate, Message, Person, Search

DoNotContact = Literal["opted_out", "bounced", "complained", "by_you"]
UNENGAGED_DAYS = 90
CLOSED_DAYS = 30
PROVIDER_KINDS = ("pdl", "apollo")
WAITING = ("draft", "approved")


@dataclass
class Incoming:
    """Someone found or imported, before they're matched to a person row."""

    name: str
    email: str | None
    linkedin: str | None
    profile: Profile
    kind: OriginKind
    provider_id: str | None = None
    file: FileRef | None = None


@dataclass
class Merged:
    person: Person
    created: bool
    # Fields a matched row gained from this sighting.
    filled: list[str] = field(default_factory=list)


def _clean_email(email: str | None) -> str | None:
    return email.strip().lower() if email and email.strip() else None


async def find(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    email: str | None = None,
    linkedin: str | None = None,
    provider_id: str | None = None,
    name: str = "",
    company: str = "",
) -> Person | None:
    """The recruiter's existing row for this human, or None."""
    email = _clean_email(email)
    if linkedin:
        found = await session.scalar(
            select(Person).where(Person.user_id == user_id, Person.linkedin == linkedin)
        )
        if found is not None:
            return found
    if email:
        found = await session.scalar(
            select(Person).where(Person.user_id == user_id, Person.email == email)
        )
        if found is not None:
            return found
    if provider_id:
        found = await session.scalar(
            select(Person)
            .where(Person.user_id == user_id, Person.origin["provider_id"].astext == provider_id)
            .limit(1)
        )
        if found is not None:
            return found
    key = person_key(name, company)
    if key is None:
        return None
    rows = (
        await session.scalars(
            select(Person).where(
                Person.user_id == user_id,
                func.lower(Person.name) == " ".join(name.lower().split()),
                func.lower(Person.profile["company"].astext) == " ".join(company.lower().split()),
            )
        )
    ).all()
    for row in rows:
        if linkedin and row.linkedin and row.linkedin != linkedin:
            continue
        if email and row.email and row.email.lower() != email:
            continue
        return row
    return None


async def _taken(
    session: AsyncSession, user_id: uuid.UUID, column: str, value: str, besides: uuid.UUID
) -> bool:
    col = Person.email if column == "email" else Person.linkedin
    found = await session.scalar(
        select(Person.id).where(Person.user_id == user_id, col == value, Person.id != besides)
    )
    return found is not None


def merge_profile(current: Profile, found: Profile) -> Profile:
    """Fill the empty fields of `current` from `found`; what's already there is kept."""
    data = current.model_dump(by_alias=True)
    for key, value in found.model_dump(by_alias=True).items():
        if data.get(key) in ("", None, []) and value not in ("", None, []):
            data[key] = value
    return Profile.model_validate(data)


async def upsert(
    session: AsyncSession, user_id: uuid.UUID, incoming: Incoming, *, now: datetime | None = None
) -> Merged:
    """The person row for `incoming`: the existing one (filled in) or a new one."""
    at = now or datetime.now(UTC)
    email = _clean_email(incoming.email)
    existing = await find(
        session,
        user_id,
        email=email,
        linkedin=incoming.linkedin,
        provider_id=incoming.provider_id,
        name=incoming.name,
        company=incoming.profile.company,
    )
    if existing is not None:
        filled: list[str] = []
        if (
            incoming.linkedin
            and not existing.linkedin
            and not await _taken(session, user_id, "linkedin", incoming.linkedin, existing.id)
        ):
            existing.linkedin = incoming.linkedin
            filled.append("linkedin")
        if (
            email
            and not existing.email
            and not await _taken(session, user_id, "email", email, existing.id)
        ):
            existing.email = email
            filled.append("email")
        merged = merge_profile(Profile.model_validate(existing.profile), incoming.profile)
        if dump(merged) != existing.profile:
            existing.profile = dump(merged)
        await session.flush()
        return Merged(existing, False, filled)
    person = Person(
        user_id=user_id,
        name=incoming.name.strip() or "Unnamed",
        email=email,
        linkedin=incoming.linkedin,
        profile=dump(incoming.profile),
        origin=dump(
            Origin(
                kind=incoming.kind,
                fetched_at=at,
                provider_id=incoming.provider_id,
                key_owner="recruiter" if incoming.kind in PROVIDER_KINDS else None,
                file=incoming.file,
            )
        ),
        delete_after=at + timedelta(days=UNENGAGED_DAYS)
        if incoming.kind in PROVIDER_KINDS
        else None,
    )
    session.add(person)
    await session.flush()
    return Merged(person, True)


@dataclass
class Added:
    candidates: list[Candidate] = field(default_factory=list)
    # People who were already in the search.
    already: int = 0
    matched: list[Merged] = field(default_factory=list)


async def add_to_search(
    session: AsyncSession,
    search: Search,
    people: Sequence[Incoming],
    *,
    actor: Actor,
    run_id: uuid.UUID | None = None,
) -> Added:
    """Merge `people` into the recruiter's person rows and add each to the search as a `new`
    candidate, skipping anyone already in it. Writes one `people.added` activity row."""
    out = Added()
    seen: set[uuid.UUID] = set()
    for incoming in people:
        merged = await upsert(session, search.user_id, incoming)
        person = merged.person
        if person.id in seen:
            out.already += 1
            continue
        seen.add(person.id)
        existing = await session.scalar(
            select(Candidate).where(
                Candidate.search_id == search.id, Candidate.person_id == person.id
            )
        )
        if existing is not None:
            out.already += 1
            if merged.filled:
                out.matched.append(merged)
            continue
        candidate = Candidate(
            user_id=search.user_id, search_id=search.id, person_id=person.id, verdicts=[]
        )
        session.add(candidate)
        out.candidates.append(candidate)
    await session.flush()
    if out.candidates:
        kinds = sorted({p.kind for p in people})
        await record(
            session,
            user_id=search.user_id,
            actor=actor,
            verb="people.added",
            search_id=search.id,
            data={"count": len(out.candidates), "kinds": kinds},
            run_id=run_id,
        )
    return out


# --- never contact ---------------------------------------------------------------------------


def excluded(rules: Rules, person: Person) -> str | None:
    """Why the account's exclusions rule this person out, or None."""
    profile = Profile.model_validate(person.profile)
    company = " ".join(profile.company.lower().split())
    for name in rules.exclude.companies:
        if company and company == " ".join(name.lower().split()):
            return f"{profile.company} is on your excluded companies."
    if person.email and "@" in person.email:
        domain = person.email.rsplit("@", 1)[1].lower()
        for d in rules.exclude.domains:
            wanted = d.lower().lstrip("@").strip()
            if domain == wanted or domain.endswith("." + wanted):
                return f"{domain} is on your excluded domains."
    return None


@dataclass
class Stopped:
    declined: list[Candidate] = field(default_factory=list)
    cancelled: list[uuid.UUID] = field(default_factory=list)
    # The workflows to tell.
    candidates: list[uuid.UUID] = field(default_factory=list)


async def stop_contact(
    session: AsyncSession,
    person: Person,
    reason: DoNotContact,
    *,
    actor: Actor,
    why: str,
) -> Stopped:
    """Never contact this person again, and stop everything waiting for them (see the module
    docstring). Idempotent: a second call changes nothing. A `by_you` entry takes the stronger
    reason when one arrives."""
    from app import signals
    from app.stage import set_stage

    out = Stopped()
    now = datetime.now(UTC)
    if person.do_not_contact is None or (person.do_not_contact == "by_you" and reason != "by_you"):
        newly = person.do_not_contact is None
        person.do_not_contact = reason
        person.do_not_contact_at = now
        person.delete_after = None
        if newly:
            await record(
                session,
                user_id=person.user_id,
                actor=actor,
                verb="person.do_not_contact",
                data={"reason": reason, "name": person.name, "person_id": str(person.id)},
            )
    rows = (
        await session.scalars(
            select(Candidate).where(Candidate.person_id == person.id).order_by(Candidate.created_at)
        )
    ).all()
    for c in rows:
        waiting = (
            await session.scalars(
                select(Message)
                .where(
                    Message.candidate_id == c.id,
                    Message.direction == "out",
                    Message.status.in_(WAITING),
                )
                .with_for_update()
            )
        ).all()
        for m in waiting:
            m.status = "cancelled"
            out.cancelled.append(m.id)
        await decisions.withdraw_for(session, user_id=person.user_id, candidate_id=c.id)
        if c.stage != "declined":
            await set_stage(session, c, "declined", actor=actor, why=why, name=person.name)
            out.declined.append(c)
            out.candidates.append(c.id)
            signals.queue(session, signals.candidate_workflow(c.id), "stop", {"why": why})
    return out


async def allow_contact(session: AsyncSession, person: Person) -> bool:
    """Lift a `by_you` entry. Other reasons stay: the person asked, or the address doesn't
    work. Returns False when there was nothing the recruiter can lift."""
    if person.do_not_contact != "by_you":
        return False
    person.do_not_contact = None
    person.do_not_contact_at = None
    await record(
        session,
        user_id=person.user_id,
        actor="you",
        verb="person.contactable",
        data={"name": person.name, "person_id": str(person.id)},
    )
    return True


async def by_address(
    session: AsyncSession, user_id: uuid.UUID, *, email: str | None, linkedin: str | None
) -> Person | None:
    conds = []
    if email:
        conds.append(Person.email == email.lower())
    if linkedin:
        conds.append(Person.linkedin == linkedin)
    if not conds:
        return None
    return await session.scalar(
        select(Person).where(Person.user_id == user_id, or_(*conds)).limit(1)
    )


# --- engagement and retention ----------------------------------------------------------------


def engaged(person: Person) -> None:
    """The person was approved or wrote back: the retention clock stops."""
    person.delete_after = None


async def close_search_clock(session: AsyncSession, search: Search, now: datetime) -> int:
    """A search closed: its people who were never contacted get 30 days, unless they're in
    another open search. Returns how many."""
    rows = (
        await session.scalars(
            select(Person)
            .join(Candidate, Candidate.person_id == Person.id)
            .where(
                Candidate.search_id == search.id,
                Candidate.stage.in_(("new", "approved", "skipped")),
                Person.last_contacted_at.is_(None),
                Person.do_not_contact.is_(None),
            )
        )
    ).all()
    changed = 0
    for person in rows:
        elsewhere = await session.scalar(
            select(Candidate.id)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Candidate.person_id == person.id,
                Candidate.search_id != search.id,
                Search.status != "closed",
            )
            .limit(1)
        )
        if elsewhere is None:
            person.delete_after = now + timedelta(days=CLOSED_DAYS)
            changed += 1
    return changed


async def sweep(session: AsyncSession, user_id: uuid.UUID, now: datetime | None = None) -> int:
    """Delete the recruiter's people whose retention has passed (and their files). An
    opted-out person is reduced to name, email and LinkedIn instead. Returns how many went."""
    from app.providers import storage

    at = now or datetime.now(UTC)
    due = (
        await session.scalars(
            select(Person).where(
                Person.user_id == user_id,
                Person.delete_after.is_not(None),
                Person.delete_after <= at,
            )
        )
    ).all()
    gone: list[uuid.UUID] = []
    for person in due:
        if person.do_not_contact is not None:
            person.profile = {}
            person.delete_after = None
            continue
        gone.append(person.id)
    if gone:
        await session.execute(delete(Person).where(Person.id.in_(gone)))
        for person_id in gone:
            storage.delete_person(user_id, person_id)
    await sweep_search_files(session, user_id, at)
    return len(gone)


SEARCH_FILES_REMOVED = "search.files_removed"


async def sweep_search_files(session: AsyncSession, user_id: uuid.UUID, at: datetime) -> int:
    """Remove the files of searches closed more than 30 days ago (the job description and
    anything uploaded to the search), once per search. Returns how many searches."""
    from app.providers import storage
    from app.tables import Activity

    done = select(Activity.id).where(
        Activity.user_id == user_id,
        Activity.verb == SEARCH_FILES_REMOVED,
        Activity.search_id == Search.id,
    )
    due = (
        await session.scalars(
            select(Search.id).where(
                Search.user_id == user_id,
                Search.status == "closed",
                Search.closed_at <= at - timedelta(days=CLOSED_DAYS),
                ~done.exists(),
            )
        )
    ).all()
    for search_id in due:
        storage.delete_search(user_id, search_id)
        await record(
            session,
            user_id=user_id,
            actor="system",
            verb=SEARCH_FILES_REMOVED,
            search_id=search_id,
        )
    return len(due)
