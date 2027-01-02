"""People (`.docs/data-model.md` sections 2.4 and 6): someone the recruiter might contact, once
per recruiter, and the never-contact rules that hold across every search.

- **Finding someone again** matches the recruiter's existing row by LinkedIn URL, then any of
  their email addresses (both unique per recruiter), then the provider's id, then name and
  current company when neither URL nor email contradicts. A match fills in the URL the row
  lacks and adds addresses it doesn't hold (`app.addresses.add`), so a verified email is
  checked once and an opt-out holds in every search.
- **Never contact** is `person.do_not_contact` (`opted_out`, `bounced`, `complained`, `by_you`)
  and the account's `rules.exclude` (companies, and email domains matched against every address
  the person has). `stop_contact` sets it and stops everything waiting: the person is declined
  in every search (`bounced` when every address they have bounced), messages that haven't gone
  are cancelled and their open decisions withdrawn. Only `by_you` can be lifted.
  `excluded` is the exclusions test, and `leave_out` applies a change to them: for everyone
  they now rule out in an open search, open decisions are withdrawn and what hasn't gone is
  cancelled. Their stage stays. Lifting an exclusion lists the people it had stopped on one
  `resume` decision (`ask_to_resume`), and Resume on that card picks them up again.
- **One search at a time**: `elsewhere` says when another of the recruiter's searches is writing
  to the person, or wrote to them less than 90 days ago, so this one leaves them be.
- **Retention**: a person sourced from a provider gets `delete_after` 90 days ahead, cleared
  when they're approved in any search. `sweep` deletes the expired (with every address they
  have), and reduces someone on the never-contact list to name, email addresses and LinkedIn
  instead (dropping their files and the evidence their scores quoted), so finding them again by
  any address still matches. A bounce is reduced the moment it puts them on the list (their
  last usable address bounced); someone who opted out or complained is reduced by the next
  sweep; a `by_you` entry 90 days after the recruiter added it. Deleting or reducing someone
  also replaces their name, every email address and their LinkedIn URL with "someone" in the
  recruiter's chat. Sending to someone stops the clock only while they may be contacted.
- **Files**: a search's files go 30 days after it closes (`sweep_search_files`), Today files 30
  days after upload (`sweep_today_files`). A Today file that becomes a search's file (its job
  description, or sent in its thread) is moved into the search's folder (`move_today_file`).
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Text, cast, delete, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, decisions, signals, turns
from app.activity import record
from app.imports import emails_in, person_key
from app.outreach import PENDING
from app.providers import storage
from app.providers.people import domain_excluded
from app.shapes import FileRef, Origin, OriginKind, Profile, ResumePayload, Rules
from app.stage import ENDED, set_stage
from app.status import first_name
from app.tables import (
    Activity,
    Actor,
    Candidate,
    Decision,
    DoNotContact,
    EmailKind,
    Message,
    Person,
    Search,
    Stage,
    Turn,
    User,
)

UNENGAGED_DAYS = 90
CLOSED_DAYS = 30
PROVIDER_KINDS = ("pdl",)
# The stages where Parley still asks about, writes to or answers someone.
WORKING = ("new", "approved", "contacted", "replied", "interested")
# The stages a lifted exclusion can pick someone up from: a review, their sequence, or the
# reply it left unanswered.
RESUMABLE = ("new", "approved", "contacted", "replied", "interested")


@dataclass
class Incoming:
    """Someone found or imported, before they're matched to a person row."""

    name: str
    emails: list[str]
    linkedin: str | None
    profile: Profile
    kind: OriginKind
    provider_id: str | None = None
    file: FileRef | None = None
    # The kind the source labels each address with (`app.addresses.add`).
    kinds: dict[str, EmailKind] = field(default_factory=dict)


@dataclass
class Merged:
    person: Person
    created: bool
    # Fields a matched row gained from this sighting.
    filled: list[str] = field(default_factory=list)


async def find(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    emails: Sequence[str] = (),
    linkedin: str | None = None,
    provider_id: str | None = None,
    name: str = "",
    company: str = "",
) -> Person | None:
    """The recruiter's existing row for this human, or None."""
    wanted = emails_in(emails)
    if linkedin:
        found = await session.scalar(
            select(Person).where(Person.user_id == user_id, Person.linkedin == linkedin)
        )
        if found is not None:
            return found
    for email in wanted:
        found = await addresses.owner(session, user_id, email)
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
        held = addresses.emails_of(row)
        if wanted and held and not set(wanted) & set(held):
            continue
        return row
    return None


async def _linkedin_taken(
    session: AsyncSession, user_id: uuid.UUID, value: str, besides: uuid.UUID
) -> bool:
    found = await session.scalar(
        select(Person.id).where(
            Person.user_id == user_id, Person.linkedin == value, Person.id != besides
        )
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
    source = incoming.kind
    existing = await find(
        session,
        user_id,
        emails=incoming.emails,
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
            and not await _linkedin_taken(session, user_id, incoming.linkedin, existing.id)
        ):
            existing.linkedin = incoming.linkedin
            filled.append("linkedin")
        held = set(addresses.emails_of(existing))
        added = [
            await addresses.add(session, existing, e, source=source, kind=incoming.kinds.get(e))
            for e in emails_in(incoming.emails)
            if e not in held
        ]
        if any(added):
            filled.append("email")
        merged = merge_profile(existing.profile, incoming.profile)
        if merged != existing.profile:
            existing.profile = merged
        await session.flush()
        return Merged(existing, False, filled)
    person = Person(
        user_id=user_id,
        name=incoming.name.strip() or "Unnamed",
        linkedin=incoming.linkedin,
        profile=incoming.profile,
        origin=Origin(
            kind=incoming.kind,
            fetched_at=at,
            provider_id=incoming.provider_id,
            key_owner="parley" if incoming.kind in PROVIDER_KINDS else None,
            file=incoming.file,
        ),
        delete_after=at + timedelta(days=UNENGAGED_DAYS)
        if incoming.kind in PROVIDER_KINDS
        else None,
    )
    session.add(person)
    await session.flush()
    for email in emails_in(incoming.emails):
        await addresses.add(session, person, email, source=source, kind=incoming.kinds.get(email))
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
    # Two searches finding the same new person at once would both insert a row for them.
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"people:{search.user_id}", 0)))
    )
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
            data={"count": len(out.candidates), "kinds": list(kinds)},
            run_id=run_id,
        )
    return out


def excluded(rules: Rules, person: Person) -> str | None:
    """Why the account's exclusions rule this person out, or None."""
    profile = person.profile
    company = " ".join(profile.company.lower().split())
    for name in rules.exclude.companies:
        if company and company == " ".join(name.lower().split()):
            return f"{profile.company} is on your excluded companies."
    for email in addresses.emails_of(person):
        domain = domain_excluded(email, rules.exclude.domains)
        if domain is not None:
            return f"{domain} is on your excluded domains."
    return None


# After a search's conversation with someone, how long before another search may write to them.
ANOTHER_SEARCH_DAYS = 90
# A search in these stages is writing to or talking with the person.
WRITING: tuple[Stage, ...] = ("contacted", "replied", "interested", "handed_off")
# Someone in these stages hasn't been written to from their search.
UNWRITTEN: tuple[Stage, ...] = ("new", "approved", "skipped")


@dataclass(frozen=True)
class Elsewhere:
    """Another of the recruiter's searches has this person: it's writing to them, or wrote to
    them less than `ANOTHER_SEARCH_DAYS` ago. Parley writes to a person from one search at a
    time."""

    search_title: str
    # When another search may write to them; None while that search is still talking to them.
    until: datetime | None

    def note(self, name: str, tz: str) -> str:
        first = first_name(name)
        if self.until is None:
            return (
                f"{first} is in your {self.search_title} search, so Parley won't write to them "
                "from this one."
            )
        local = self.until.astimezone(ZoneInfo(tz))
        return (
            f"Parley wrote to {first} for your {self.search_title} search. Another search can "
            f"write to them from {local.strftime('%b')} {local.day}."
        )


async def elsewhere_for(
    session: AsyncSession,
    candidates: Sequence[Candidate],
    *,
    now: datetime | None = None,
    approved: bool = False,
) -> dict[uuid.UUID, Elsewhere]:
    """For each candidate not written to yet, the other search that has the person, if one
    does. `approved` counts someone approved in another open search too, which holds when
    proposing or approving; a send counts only another search's email under way or sent, so of
    two searches that approved someone at once the first to send goes (`checks.send_checks`
    runs under the recruiter's lock)."""
    at = now or datetime.now(UTC)
    asking = [c for c in candidates if c.stage in UNWRITTEN]
    if not asking:
        return {}
    others = (
        await session.execute(
            select(Candidate.id, Candidate.person_id, Candidate.search_id, Candidate.stage)
            .add_columns(Search.title, Search.status)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.person_id.in_({c.person_id for c in asking}))
        )
    ).all()
    written = await session.execute(
        select(
            Message.candidate_id,
            func.max(func.coalesce(Message.sent_at, Message.due_at, Message.created_at)),
        )
        .where(
            Message.candidate_id.in_([o.id for o in others]),
            or_(Message.direction == "in", Message.status.in_(("sending", "sent"))),
        )
        .group_by(Message.candidate_id)
    )
    last: dict[uuid.UUID, datetime] = dict(written.all())
    gap = timedelta(days=ANOTHER_SEARCH_DAYS)
    holding = (*WRITING, "approved") if approved else WRITING
    out: dict[uuid.UUID, Elsewhere] = {}
    for c in asking:
        found: Elsewhere | None = None
        for o in others:
            if o.person_id != c.person_id or o.search_id == c.search_id:
                continue
            if o.status != "closed" and o.stage in holding:
                found = Elsewhere(o.title, None)
                break
            wrote = last.get(o.id)
            if wrote is not None and wrote + gap > at:
                until = wrote + gap
                if found is None or (found.until is not None and until > found.until):
                    found = Elsewhere(o.title, until)
        if found is not None:
            out[c.id] = found
    return out


async def elsewhere(
    session: AsyncSession,
    candidate: Candidate,
    *,
    now: datetime | None = None,
    approved: bool = False,
) -> Elsewhere | None:
    """`elsewhere_for` for one candidate."""
    found = await elsewhere_for(session, [candidate], now=now, approved=approved)
    return found.get(candidate.id)


async def leave_out(session: AsyncSession, user: User) -> list[uuid.UUID]:
    """The account's exclusions changed: everyone they now rule out in an open search has their
    open person, message and reply decisions withdrawn and their messages that haven't gone
    cancelled, and their workflow is told to stop. A hand-off stays the recruiter's. Returns
    the candidates that changed."""
    rules = user.rules
    if not rules.exclude.companies and not rules.exclude.domains:
        return []
    rows = (
        await session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Candidate.user_id == user.id,
                Candidate.stage.in_(WORKING),
                Search.status != "closed",
                Person.do_not_contact.is_(None),
            )
            .order_by(Candidate.created_at, Candidate.id)
        )
    ).all()
    changed: list[uuid.UUID] = []
    for c, p in rows:
        why = excluded(rules, p)
        if why is None:
            continue
        waiting = (
            await session.scalars(
                select(Message)
                .where(
                    Message.candidate_id == c.id,
                    Message.direction == "out",
                    Message.status.in_(PENDING),
                )
                .with_for_update()
            )
        ).all()
        for m in waiting:
            m.status = "cancelled"
        withdrawn = await decisions.withdraw_for(
            session, user_id=user.id, candidate_id=c.id, kinds=("person", "message", "reply")
        )
        if not waiting and not withdrawn:
            continue
        changed.append(c.id)
        if c.stage != "new":
            c.next_step = None
            signals.queue(session, signals.candidate_workflow(c.id), "stop", {"why": why})
    return changed


async def held_back(
    session: AsyncSession,
    user: User,
    *,
    before: Rules | None = None,
    ids: Sequence[uuid.UUID] | None = None,
) -> list[tuple[Candidate, Person, Search]]:
    """The people the exclusions stopped who could be picked up again now: in an open search,
    waiting for review at or above the fit line, approved or contacted, or in conversation with
    a reply whose decision was withdrawn (`withdrawn_reply`); not on the never-contact list or
    ruled out by the exclusions as they stand, and with nothing going on for them (no open
    decision, nothing waiting to go, no next step). `before` keeps those the old exclusions
    ruled out; `ids` keeps those candidates."""
    query = (
        select(Candidate, Person, Search)
        .join(Person, Person.id == Candidate.person_id)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Candidate.user_id == user.id,
            Candidate.stage.in_(RESUMABLE),
            Search.status != "closed",
            Person.do_not_contact.is_(None),
            ~select(Decision.id)
            .where(Decision.candidate_id == Candidate.id, Decision.status == "open")
            .exists(),
            ~select(Message.id)
            .where(
                Message.candidate_id == Candidate.id,
                Message.direction == "out",
                Message.status.in_(PENDING),
            )
            .exists(),
        )
        .order_by(Candidate.created_at, Candidate.id)
    )
    if ids is not None:
        query = query.where(Candidate.id.in_(ids))
    out: list[tuple[Candidate, Person, Search]] = []
    for c, p, s in (await session.execute(query)).all():
        if excluded(user.rules, p) is not None:
            continue
        if before is not None and excluded(before, p) is None:
            continue
        if c.stage == "new":
            if c.fit is None or c.fit < s.brief.line.value:
                continue
        elif c.next_step is not None and c.next_step.kind != "none":
            continue
        if c.stage in ("replied", "interested") and await withdrawn_reply(session, c) is None:
            continue
        out.append((c, p, s))
    return out


async def withdrawn_reply(session: AsyncSession, c: Candidate) -> Decision | None:
    """The decision about the person's newest reply, when it was withdrawn (an exclusion
    stopped it) rather than answered."""
    latest = (
        select(Message.id)
        .where(Message.candidate_id == c.id, Message.direction == "in")
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    found = await session.scalar(
        select(Decision)
        .where(
            Decision.candidate_id == c.id,
            Decision.kind == "reply",
            Decision.payload["reply_id"].astext == cast(latest, Text),
        )
        .order_by(Decision.created_at.desc())
        .limit(1)
    )
    return found if found is not None and found.status == "withdrawn" else None


async def ask_to_resume(session: AsyncSession, user: User, before: Rules) -> Decision | None:
    """The exclusions changed. The people a lifted company or domain had stopped are listed on
    one `resume` decision in Needs you, to pick up again or leave. While one is open, a later
    change adds to it and drops anyone it now rules out again, and the decision is withdrawn
    once nobody is left. Returns the open decision, if any."""
    open_ = await session.scalar(
        select(Decision)
        .where(Decision.user_id == user.id, Decision.kind == "resume", Decision.status == "open")
        .with_for_update()
    )
    listed = (
        [uuid.UUID(i) for i in ResumePayload.model_validate(open_.payload).candidate_ids]
        if open_ is not None
        else []
    )
    kept = await held_back(session, user, ids=listed) if listed else []
    lifted = await held_back(session, user, before=before)
    ids = list(dict.fromkeys(str(c.id) for c, _, _ in [*kept, *lifted]))
    if open_ is not None:
        if not ids:
            await decisions.withdraw(session, open_)
            return None
        open_.payload = decisions.payload_of("resume", {"candidate_ids": ids})
        await session.flush()
        return open_
    if not ids:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    return await decisions.ask(
        session,
        user_id=user.id,
        kind="resume",
        workflow_id=signals.day_workflow(user.id),
        key=f"resume:{stamp}",
        payload={"candidate_ids": ids},
    )


@dataclass
class Stopped:
    # Moved to `bounced` for a bounce, `declined` otherwise.
    ended: list[Candidate] = field(default_factory=list)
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
    out = Stopped()
    ended: Stage = "bounced" if reason == "bounced" else "declined"
    now = datetime.now(UTC)
    if person.do_not_contact is None or (person.do_not_contact == "by_you" and reason != "by_you"):
        newly = person.do_not_contact is None
        person.do_not_contact = reason
        person.do_not_contact_at = now
        if reason != "by_you":
            person.delete_after = now
        if newly:
            await record(
                session,
                user_id=person.user_id,
                actor=actor,
                verb="person.do_not_contact",
                data={"reason": reason, "name": person.name, "person_id": str(person.id)},
            )
        if reason == "bounced":
            await reduce(session, person)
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
                    Message.status.in_(PENDING),
                )
                .with_for_update()
            )
        ).all()
        for m in waiting:
            m.status = "cancelled"
            out.cancelled.append(m.id)
        await decisions.withdraw_for(session, user_id=person.user_id, candidate_id=c.id)
        if c.stage not in ENDED:
            await set_stage(session, c, ended, actor=actor, why=why, name=person.name)
            out.ended.append(c)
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
    """The recruiter's person with this address (any of theirs) or LinkedIn URL, or None."""
    if email:
        found = await addresses.owner(session, user_id, email)
        if found is not None:
            return found
    if not linkedin:
        return None
    return await session.scalar(
        select(Person).where(Person.user_id == user_id, Person.linkedin == linkedin).limit(1)
    )


def engaged(person: Person) -> None:
    """The person was approved or wrote back: the retention clock stops. Someone who opted out,
    bounced or complained stays due for reducing whatever they write next."""
    if person.do_not_contact in (None, "by_you"):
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
                # The others are due for reducing already.
                or_(Person.do_not_contact.is_(None), Person.do_not_contact == "by_you"),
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


# A candidate whose verdicts still quote the person's profile.
_QUOTES_PROFILE = func.jsonb_path_exists(
    Candidate.verdicts, literal_column("""'$[*] ? (@.evidence != "")'::jsonpath""")
)


async def _blank_evidence(session: AsyncSession, person: Person) -> None:
    """The verdicts keep their line and result (so the fit stays), not the profile they quoted."""
    rows = (await session.scalars(select(Candidate).where(Candidate.person_id == person.id))).all()
    for c in rows:
        if any(v.evidence for v in c.verdicts):
            c.verdicts = [v.model_copy(update={"evidence": ""}) for v in c.verdicts]


async def _redact(session: AsyncSession, person: Person) -> None:
    await turns.redact(
        session,
        person.user_id,
        name=person.name,
        emails=addresses.emails_of(person),
        linkedin=person.linkedin,
    )


async def reduce(session: AsyncSession, person: Person) -> None:
    """Cut someone on the never-contact list down to name, email addresses and LinkedIn, so
    finding them again by any of these still matches: their profile, files and the evidence
    their scores quoted go, and the recruiter's chat no longer names them."""
    person.profile = Profile()
    person.origin = person.origin.model_copy(update={"file": None})
    person.delete_after = None
    await _blank_evidence(session, person)
    await _redact(session, person)
    await asyncio.to_thread(storage.delete_person, person.user_id, person.id)


async def sweep(session: AsyncSession, user_id: uuid.UUID, now: datetime | None = None) -> int:
    """Delete the recruiter's people whose retention has passed (and their files), and redact
    them from the chat. Someone on the never-contact list is reduced instead (`reduce`): one
    who opted out, bounced or complained at once, a `by_you` entry 90 days after it was added.
    Returns how many went."""
    at = now or datetime.now(UTC)
    unreduced = or_(
        Person.profile != Profile(),
        Person.origin["file"].astext.is_not(None),
        select(Candidate.id).where(Candidate.person_id == Person.id, _QUOTES_PROFILE).exists(),
    )
    to_reduce = (
        Person.do_not_contact.in_(("opted_out", "bounced", "complained"))
        | (
            (Person.do_not_contact == "by_you")
            & (Person.do_not_contact_at <= at - timedelta(days=UNENGAGED_DAYS))
        )
    ) & unreduced
    due = (
        await session.scalars(
            select(Person).where(
                Person.user_id == user_id,
                or_((Person.do_not_contact.is_(None) & (Person.delete_after <= at)), to_reduce),
            )
        )
    ).all()
    gone: list[uuid.UUID] = []
    for person in due:
        if person.do_not_contact is not None:
            await reduce(session, person)
            continue
        await _redact(session, person)
        gone.append(person.id)
    if gone:
        await session.execute(delete(Person).where(Person.id.in_(gone)))
        for person_id in gone:
            await asyncio.to_thread(storage.delete_person, user_id, person_id)
    await sweep_search_files(session, user_id, at)
    await sweep_today_files(session, user_id, at)
    return len(gone)


SEARCH_FILES_REMOVED = "search.files_removed"


async def sweep_search_files(session: AsyncSession, user_id: uuid.UUID, at: datetime) -> int:
    """Remove the files of searches closed more than 30 days ago (the job description and
    anything uploaded to the search), once per search. Returns how many searches."""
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
        await asyncio.to_thread(storage.delete_search, user_id, search_id)
        await record(
            session,
            user_id=user_id,
            actor="system",
            verb=SEARCH_FILES_REMOVED,
            search_id=search_id,
        )
    return len(due)


TODAY_DAYS = 30
_source_key = Search.brief["source"]["value"]["file"]["key"].astext
_origin_key = Person.origin["file"]["key"].astext


async def move_today_file(
    session: AsyncSession, user_id: uuid.UUID, key: str, search_id: uuid.UUID
) -> str | None:
    """Copy a Today file into the search's folder, so it follows the search's retention, and
    point every row that names it at the copy: briefs, the chat's attachments and file cards,
    and people imported from it. The original is deleted by a later sweep, once nothing points
    at it (`sweep_today_files`). Returns the new key, or None when the file is gone."""
    if not storage.in_today(user_id, key):
        return None
    moved = await asyncio.to_thread(storage.copy_to_search, user_id, key, search_id)
    if moved is None:
        return None
    for search in (
        await session.scalars(select(Search).where(Search.user_id == user_id, _source_key == key))
    ).all():
        source = search.brief.source
        assert source.value.file is not None
        file = source.value.file.model_copy(update={"key": moved})
        value = source.value.model_copy(update={"file": file})
        search.brief = search.brief.model_copy(
            update={"source": source.model_copy(update={"value": value})}
        )
    for person in (
        await session.scalars(select(Person).where(Person.user_id == user_id, _origin_key == key))
    ).all():
        assert person.origin.file is not None
        file = person.origin.file.model_copy(update={"key": moved})
        person.origin = person.origin.model_copy(update={"file": file})
    await turns.rekey_file(session, user_id, key, moved)
    return moved


async def adopt_source(session: AsyncSession, search: Search) -> None:
    """The search's job description is a Today file: move it into the search's folder."""
    ref = search.brief.source.value.file
    if ref is not None:
        await session.flush()
        await move_today_file(session, search.user_id, ref.key, search.id)


async def _bound_today_files(session: AsyncSession, user_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Today files a search still uses, stored by older code before they moved, each with that
    search: its job description, a file attached in its thread, or the file someone in it was
    imported from. Searches whose files were already removed don't count."""
    prefix = storage.today_prefix(user_id)
    removed = select(Activity.id).where(
        Activity.user_id == user_id,
        Activity.verb == SEARCH_FILES_REMOVED,
        Activity.search_id == Search.id,
    )
    live = select(Search.id).where(Search.user_id == user_id, ~removed.exists())
    bound: dict[str, uuid.UUID] = {}
    for key, search_id in await session.execute(
        select(_source_key, Search.id).where(
            Search.id.in_(live), _source_key.startswith(prefix, autoescape=True)
        )
    ):
        bound.setdefault(key, search_id)
    for turn in await session.scalars(
        select(Turn)
        .where(
            Turn.user_id == user_id,
            Turn.search_id.in_(live),
            cast(Turn.attachments, Text).contains(prefix, autoescape=True),
        )
        .order_by(Turn.created_at)
    ):
        assert turn.search_id is not None
        for a in turn.attachments:
            if a.key.startswith(prefix):
                bound.setdefault(a.key, turn.search_id)
    for key, search_id in await session.execute(
        select(_origin_key, Candidate.search_id)
        .join(Candidate, Candidate.person_id == Person.id)
        .where(
            Person.user_id == user_id,
            Candidate.search_id.in_(live),
            _origin_key.startswith(prefix, autoescape=True),
        )
        .order_by(Candidate.created_at)
    ):
        bound.setdefault(key, search_id)
    return bound


async def _named_today_files(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    """Every Today file a row still names."""
    prefix = storage.today_prefix(user_id)
    named = set(
        (
            await session.scalars(
                select(_source_key).where(
                    Search.user_id == user_id, _source_key.startswith(prefix, autoescape=True)
                )
            )
        ).all()
    )
    named |= set(
        (
            await session.scalars(
                select(_origin_key).where(
                    Person.user_id == user_id, _origin_key.startswith(prefix, autoescape=True)
                )
            )
        ).all()
    )
    for turn in await session.scalars(
        select(Turn).where(
            Turn.user_id == user_id,
            cast(Turn.attachments, Text).contains(prefix, autoescape=True),
        )
    ):
        named |= {a.key for a in turn.attachments if a.key.startswith(prefix)}
    return named


async def sweep_today_files(session: AsyncSession, user_id: uuid.UUID, at: datetime) -> int:
    """Delete the Today conversation's files 30 days after upload. A Today file a search still
    uses (stored by older code) is moved into the search instead and kept this time, since the
    move isn't committed yet; a copy already in a search goes as soon as no row names the
    original. Returns how many went."""
    bound = await _bound_today_files(session, user_id)
    named = await _named_today_files(session, user_id)
    for key, search_id in bound.items():
        await move_today_file(session, user_id, key, search_id)
    listed = await asyncio.to_thread(storage.today_files, user_id)
    in_searches = await asyncio.to_thread(storage.search_file_names, user_id)
    old = at - timedelta(days=TODAY_DAYS)
    due = [
        f.key
        for f in listed
        if f.key not in bound
        and (f.modified <= old or (f.key not in named and storage.name_of(f.key) in in_searches))
    ]
    if due:
        await asyncio.to_thread(storage.delete_files, user_id, due)
    return len(due)
