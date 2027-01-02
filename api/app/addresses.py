"""A person's email addresses (`.docs/data-model.md` section 2.4, `.docs/product.md`, Privacy and
compliance).

A person can hold several addresses (`person.emails`, `person_email` rows loaded with the
person), each unique per recruiter, with its kind (`personal` when it's at a personal mail
provider, `work` otherwise), where it came from, and its own verification.

- **Which one Parley uses.** Personal addresses come before work ones, in the order they were
  found. Parley sends to the first verified address in that order, verifying lazily as it goes
  (`walk`), and to a risky one only when none is verified. One that failed verification is
  never used. Once an email to the person has gone, the rest of that conversation stays on the
  address it went to (`bound`), even if another is found later. If that address bounces, the
  conversation moves to the next usable one, on a new thread.
- **Adding** never replaces: an address found later is added beside the others (`add`). One
  another of the recruiter's people already holds is left with them.
- **Never contact** belongs to the person, so an opt-out, a complaint or an entry from any of
  their addresses reaches them (`owner`), and redacting or reducing someone covers every address
  they have (`emails_of`). A bounce only marks its address invalid, until none is left usable
  (`app.mail.record_bounce`).
"""

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.imports import email_address, is_free_mail
from app.tables import EmailKind, EmailSource, Message, Person, PersonEmail

# A verification older than this is done again before a send.
VERIFY_MAX_AGE = timedelta(days=30)


def kind_of(email: str) -> EmailKind:
    return "personal" if is_free_mail(email) else "work"


def ordered(rows: Iterable[PersonEmail]) -> list[PersonEmail]:
    """Personal addresses first, then work ones, each in the order they were added."""
    listed = list(rows)
    return sorted(listed, key=lambda r: (r.kind != "personal", listed.index(r)))


def emails_of(person: Person) -> list[str]:
    return [r.email for r in ordered(person.emails)]


def needs_verifying(row: PersonEmail, now: datetime) -> bool:
    """The address hasn't been checked, or the last check is older than 30 days."""
    return row.checked_at is None or now - row.checked_at > VERIFY_MAX_AGE


def first_choice(rows: Sequence[PersonEmail], now: datetime) -> PersonEmail | None:
    """The address Parley would use next without checking anything: the first, personal before
    work, that is verified or still to be checked, else the first risky one."""
    usable = [r for r in ordered(rows) if r.status != "invalid"]
    for r in usable:
        if r.status == "verified" and not needs_verifying(r, now):
            return r
        if r.status == "unknown" or needs_verifying(r, now):
            return r
    return next((r for r in usable if r.status == "risky"), None)


def find(person: Person, email: str) -> PersonEmail | None:
    wanted = email.strip().lower()
    return next((r for r in person.emails if r.email.lower() == wanted), None)


async def owner(session: AsyncSession, user_id: uuid.UUID, email: str) -> Person | None:
    """The recruiter's person who holds this address, or None."""
    return await session.scalar(
        select(Person)
        .join(PersonEmail, PersonEmail.person_id == Person.id)
        .where(PersonEmail.user_id == user_id, PersonEmail.email == email.strip().lower())
    )


async def taken(session: AsyncSession, user_id: uuid.UUID, email: str, besides: uuid.UUID) -> bool:
    """Another of the recruiter's people holds this address."""
    found = await session.scalar(
        select(PersonEmail.id).where(
            PersonEmail.user_id == user_id,
            PersonEmail.email == email.strip().lower(),
            PersonEmail.person_id != besides,
        )
    )
    return found is not None


async def add(
    session: AsyncSession,
    person: Person,
    value: str | None,
    *,
    source: EmailSource,
    kind: EmailKind | None = None,
) -> PersonEmail | None:
    """Add an address to the person, beside any they have. Returns its row (theirs already,
    or new), or None when it isn't an address or another of the recruiter's people holds it.
    `kind` is what the source labels it; without one it's guessed from the domain, and a
    label that comes later corrects a guess."""
    email = email_address(value)
    if email is None:
        return None
    mine = find(person, email)
    if mine is not None:
        if kind is not None:
            mine.kind = kind
        return mine
    if person.id is not None and await taken(session, person.user_id, email, person.id):
        return None
    row = PersonEmail(
        user_id=person.user_id, email=email, kind=kind or kind_of(email), source=source
    )
    person.emails.append(row)
    await session.flush()
    return row


async def sent_to(
    session: AsyncSession, candidate_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """The addresses emails to each candidate have gone to (or are going to), oldest first."""
    wanted = list(candidate_ids)
    if not wanted:
        return {}
    found = await session.execute(
        select(Message.candidate_id, Message.address)
        .where(
            Message.candidate_id.in_(wanted),
            Message.channel == "email",
            Message.direction == "out",
            Message.status.in_(("sending", "sent")),
            Message.address.is_not(None),
        )
        .order_by(Message.created_at, Message.id)
    )
    out: dict[uuid.UUID, list[str]] = {}
    for candidate_id, address in found.all():
        listed = out.setdefault(candidate_id, [])
        if address and address.lower() not in listed:
            listed.append(address.lower())
    return out


def bound_of(person: Person, sent: Sequence[str]) -> PersonEmail | None:
    """The address the conversation is on: the first it went to that hasn't bounced or failed
    verification since. None before anything has gone, or once every one of them is invalid."""
    for email in sent:
        row = find(person, email)
        if row is not None and row.status != "invalid":
            return row
    return None


async def bound(
    session: AsyncSession, candidate_id: uuid.UUID, person: Person
) -> PersonEmail | None:
    return bound_of(person, (await sent_to(session, [candidate_id])).get(candidate_id, []))


async def choices(
    session: AsyncSession, candidate_id: uuid.UUID, person: Person
) -> list[PersonEmail]:
    """The addresses an email to this candidate may go to, in the order Parley tries them: the
    one the conversation is on, once it has started, else every address that isn't invalid."""
    on = await bound(session, candidate_id, person)
    if on is not None:
        return [on]
    return [r for r in ordered(person.emails) if r.status != "invalid"]


async def next_for(
    session: AsyncSession, candidate_id: uuid.UUID, person: Person, now: datetime
) -> PersonEmail | None:
    """The address an email to this candidate would go to next (`first_choice` of `choices`)."""
    return first_choice(await choices(session, candidate_id, person), now)
