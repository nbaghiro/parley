"""Candidates: finding one that belongs to the recruiter, adding new ones, and the recruiter's
approve, skip and undo decisions.

The `people` and `person` cards, the Planner's and the Sourcer's tools all come through here, so
a decision made on a card and one made in chat are checked and logged the same way. Stages only
change through `app.stage.set_stage`, which writes the `stage.changed` log row.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cards.base import ActionRefused, BadArgs, CardNotFound
from app.imports import Imported, Kind, person_key
from app.log import subject, write_log
from app.shapes import Origin, Profile, dump
from app.stage import set_stage
from app.tables import Candidate, Log, Message, Search, User

Decision = Literal["approve", "skip", "undo"]
TARGET: dict[Decision, Literal["approved", "skipped", "new"]] = {
    "approve": "approved",
    "skip": "skipped",
    "undo": "new",
}
FROM: dict[Decision, frozenset[str]] = {
    "approve": frozenset({"new", "skipped"}),
    "skip": frozenset({"new", "approved"}),
    "undo": frozenset({"approved", "skipped"}),
}
STAGE_WORDS = {
    "new": "waiting for a decision",
    "approved": "approved",
    "skipped": "skipped",
    "contacted": "already contacted",
    "replied": "already in conversation",
    "interested": "already interested",
    "declined": "declined",
    "handed_off": "handed to you",
}
VERB_WORDS = {"approve": "approved", "skip": "skipped", "undo": "moved back"}


def parse_id(raw: object) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise CardNotFound from None


async def owned(
    session: AsyncSession, user: User, candidate_id: object
) -> tuple[Candidate, Search]:
    """The candidate and its search, when both belong to `user`. Raises `CardNotFound`."""
    found = (
        await session.execute(
            select(Candidate, Search)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.id == parse_id(candidate_id), Search.user_id == user.id)
        )
    ).first()
    if found is None:
        raise CardNotFound
    return found[0], found[1]


def ids_from(args: dict[str, object]) -> list[uuid.UUID]:
    """`candidate_id` or `candidate_ids` from an action's arguments."""
    raw: list[object] = []
    if "candidate_ids" in args:
        many = args["candidate_ids"]
        if not isinstance(many, list):
            raise BadArgs("candidate_ids is a list of candidate ids.")
        raw.extend(many)
    if "candidate_id" in args:
        raw.append(args["candidate_id"])
    if not raw:
        raise BadArgs("Say which people: candidate_id, or candidate_ids for several.")
    if len(raw) > 100:
        raise BadArgs("Choose up to 100 people at a time.")
    try:
        return list(dict.fromkeys(uuid.UUID(str(r)) for r in raw))
    except ValueError:
        raise BadArgs("That isn't a candidate id.") from None


async def in_search(
    session: AsyncSession, search: Search, ids: Sequence[uuid.UUID]
) -> list[Candidate]:
    rows = (
        await session.scalars(
            select(Candidate).where(Candidate.search_id == search.id, Candidate.id.in_(ids))
        )
    ).all()
    if len(rows) != len(set(ids)):
        raise CardNotFound
    order = {cid: i for i, cid in enumerate(ids)}
    return sorted(rows, key=lambda c: order[c.id])


async def decide(
    session: AsyncSession,
    search: Search,
    candidates: Sequence[Candidate],
    decision: Decision,
    *,
    actor: str,
    why: str,
    run_id: uuid.UUID | None = None,
) -> int:
    """Approve, skip or undo every candidate, all or none. Returns how many changed. Raises
    `ActionRefused`, naming the person, when one of them can't make the move."""
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    target = TARGET[decision]
    for c in candidates:
        if c.stage != target and c.stage not in FROM[decision]:
            raise ActionRefused(
                f"{c.name} is {STAGE_WORDS[c.stage]}, so they can't be {VERB_WORDS[decision]}."
            )
    changed = 0
    for c in candidates:
        was = c.stage
        if await set_stage(session, c, target, actor=actor, why=why, run_id=run_id):
            changed += 1
            if was == "approved":
                await _drop_unsent(session, search, c, actor=actor, why=why)
    return changed


async def _drop_unsent(
    session: AsyncSession, search: Search, c: Candidate, *, actor: str, why: str
) -> None:
    """A candidate moved back from approved keeps no intro waiting to go: it's discarded, with
    what it said kept in the log (`draft.discarded`)."""
    from app.cards import draft
    from app.outreach import PENDING, outbound

    user = await session.get(User, search.user_id)
    if user is None:
        return
    pending = (
        await session.scalars(select(Message).where(*outbound(c.id), Message.status.in_(PENDING)))
    ).all()
    for m in pending:
        await draft.discard_message(session, user, m, c, search, actor=actor, why=why)


# --- adding people ---------------------------------------------------------------------------


@dataclass
class Seen:
    """Someone already in the search: a stored row (by id) or one added earlier in the same
    call (the object itself, not flushed yet)."""

    ref: uuid.UUID | Candidate
    linkedin: str | None
    email: str | None


@dataclass
class Known:
    """Who is already in a search, for telling whether a person is new.

    A person is the same as someone in the search when their LinkedIn URL, email or provider id
    matches, or when their name and current company match someone whose URL and email don't
    contradict theirs. The second rule works in both directions: a profile pasted without a URL
    matches a search hit that has one, and a search hit matches a pasted profile that had none.
    Two different LinkedIn URLs, or two different emails, are kept apart.
    """

    linkedins: set[str] = field(default_factory=set)
    emails: set[str] = field(default_factory=set)
    provider_ids: set[str] = field(default_factory=set)
    people: dict[str, list[Seen]] = field(default_factory=dict)

    def has(self, linkedin: str | None, email: str | None, provider_id: str | None) -> bool:
        return bool(
            (linkedin and linkedin in self.linkedins)
            or (email and email.lower() in self.emails)
            or (provider_id and provider_id in self.provider_ids)
        )

    def same_person(
        self,
        name: str,
        company: str,
        linkedin: str | None,
        email: str | None,
        *,
        besides: uuid.UUID | None = None,
    ) -> Seen | None:
        key = person_key(name, company)
        if key is None:
            return None
        email = email.lower() if email else None
        for seen in self.people.get(key, []):
            if besides is not None and _id_of(seen) == besides:
                continue
            if linkedin and seen.linkedin and linkedin != seen.linkedin:
                continue
            if email and seen.email and email != seen.email:
                continue
            return seen
        return None

    def remember(
        self,
        ref: uuid.UUID | Candidate,
        *,
        name: str,
        company: str,
        linkedin: str | None,
        email: str | None,
        provider_id: str | None,
    ) -> None:
        email = email.lower() if email else None
        if linkedin:
            self.linkedins.add(linkedin)
        if email:
            self.emails.add(email)
        if provider_id:
            self.provider_ids.add(provider_id)
        if key := person_key(name, company):
            self.people.setdefault(key, []).append(Seen(ref, linkedin, email))


def _id_of(seen: Seen) -> uuid.UUID | None:
    return seen.ref.id if isinstance(seen.ref, Candidate) else seen.ref


async def known(session: AsyncSession, search: Search) -> Known:
    """Everyone already in this search, by URL, email, provider id and name and company."""
    rows = (
        await session.execute(
            select(
                Candidate.id,
                Candidate.name,
                Candidate.linkedin,
                Candidate.email,
                Candidate.profile["company"].astext,
                Candidate.origin["provider_id"].astext,
            ).where(Candidate.search_id == search.id)
        )
    ).all()
    found = Known()
    for cid, name, linkedin, email, company, provider_id in rows:
        found.remember(
            cid,
            name=name,
            company=company or "",
            linkedin=linkedin,
            email=email,
            provider_id=provider_id,
        )
    return found


async def _fill_in(
    session: AsyncSession, known_: Known, seen: Seen, linkedin: str | None, email: str | None
) -> tuple[Candidate, list[str]]:
    """Give the row someone already in the search the URL and email it lacks. Returns the row
    and the fields filled."""
    row = seen.ref if isinstance(seen.ref, Candidate) else await session.get(Candidate, seen.ref)
    assert row is not None
    filled: list[str] = []
    if linkedin and not row.linkedin and linkedin not in known_.linkedins:
        row.linkedin = seen.linkedin = linkedin
        known_.linkedins.add(linkedin)
        filled.append("linkedin")
    if email and not row.email and email not in known_.emails:
        row.email = seen.email = email
        known_.emails.add(email)
        filled.append("email")
    return row, filled


async def add(
    session: AsyncSession,
    user: User,
    search: Search,
    people: Sequence[Imported],
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
    provider_ids: Sequence[str | None] | None = None,
    kinds: Sequence[Kind | Literal["pdl", "apollo"]] | None = None,
) -> tuple[list[Candidate], int]:
    """Add people to the search as `new` candidates, skipping anyone already in it (see
    `Known`). When someone is matched by name and company and brings a LinkedIn URL or email the
    stored row lacks, the row gets them, so the person stays one candidate with the most ways to
    reach them. Returns the new rows and how many were already there."""
    seen_before = await known(session, search)
    added: list[Candidate] = []
    matched: list[tuple[Candidate, list[str], str]] = []
    already = 0
    now = datetime.now(UTC)
    for i, person in enumerate(people):
        provider_id = provider_ids[i] if provider_ids else None
        kind = kinds[i] if kinds else person.kind
        email = person.email.lower() if person.email else None
        if seen_before.has(person.linkedin, email, provider_id):
            already += 1
            continue
        same = seen_before.same_person(person.name, person.profile.company, person.linkedin, email)
        if same is not None:
            already += 1
            row, filled = await _fill_in(session, seen_before, same, person.linkedin, email)
            if filled and row not in added:
                matched.append((row, filled, kind))
            continue
        candidate = Candidate(
            search_id=search.id,
            name=person.name,
            email=email,
            linkedin=person.linkedin,
            profile=dump(person.profile),
            origin=dump(Origin(kind=kind, fetched_at=now, provider_id=provider_id)),
            verdicts=[],
        )
        session.add(candidate)
        added.append(candidate)
        seen_before.remember(
            candidate,
            name=person.name,
            company=person.profile.company,
            linkedin=person.linkedin,
            email=email,
            provider_id=provider_id,
        )
    await session.flush()
    for c in added:
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="candidate.added",
            subject=subject("candidate", c.id),
            run_id=run_id,
            data={"search_id": str(search.id), "origin": c.origin.get("kind"), "name": c.name},
        )
    for row, filled, origin in matched:
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="candidate.matched",
            subject=subject("candidate", row.id),
            run_id=run_id,
            data={"search_id": str(search.id), "origin": origin, "filled": filled},
        )
    return added, already


async def fold_into_match(
    session: AsyncSession,
    user: User,
    search: Search,
    c: Candidate,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Candidate | None:
    """When a candidate added moments ago turns out, once enriched, to be someone already in the
    search by name and company (a pasted profile URL for a person first added from text with no
    URL), move its URL and email onto that person and remove it. Only for a row added in the
    current import: it has no decisions, scores or messages yet, so its `candidate.*` log rows
    go with it. Returns the person kept, or None when there was no match."""
    others = await known(session, search)
    same = others.same_person(
        c.name, str(c.profile.get("company", "")), c.linkedin, c.email, besides=c.id
    )
    if same is None:
        return None
    linkedin, email = c.linkedin, c.email
    await session.execute(
        delete(Log).where(Log.user_id == user.id, Log.subject == subject("candidate", c.id))
    )
    await session.delete(c)
    await session.flush()
    others.linkedins.discard(linkedin or "")
    others.emails.discard(email or "")
    row, filled = await _fill_in(session, others, same, linkedin, email)
    await session.flush()
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb="candidate.matched",
        subject=subject("candidate", row.id),
        run_id=run_id,
        data={"search_id": str(search.id), "origin": c.origin.get("kind"), "filled": filled},
    )
    return row


def merge_profile(current: Profile, found: Profile) -> Profile:
    """Fill the empty fields of `current` from `found`; what's already there is kept."""
    data = current.model_dump(by_alias=True)
    for key, value in found.model_dump(by_alias=True).items():
        if data.get(key) in ("", None, []) and value not in ("", None, []):
            data[key] = value
    return Profile.model_validate(data)


async def unscored(session: AsyncSession, search: Search, limit: int) -> list[Candidate]:
    """New candidates in the search with no verdicts yet, oldest first."""
    rows = await session.scalars(
        select(Candidate)
        .where(
            Candidate.search_id == search.id,
            Candidate.stage == "new",
            func.jsonb_array_length(Candidate.verdicts) == 0,
        )
        .order_by(Candidate.created_at, Candidate.id)
        .limit(limit)
    )
    return list(rows.all())


async def count_unscored(session: AsyncSession, search: Search) -> int:
    """How many new candidates in the search have no verdicts yet."""
    found = await session.scalar(
        select(func.count())
        .select_from(Candidate)
        .where(
            Candidate.search_id == search.id,
            Candidate.stage == "new",
            func.jsonb_array_length(Candidate.verdicts) == 0,
        )
    )
    return int(found or 0)


async def count_scored(session: AsyncSession, search: Search) -> int:
    """How many candidates in the search have verdicts."""
    found = await session.scalar(
        select(func.count())
        .select_from(Candidate)
        .where(
            Candidate.search_id == search.id,
            func.jsonb_array_length(Candidate.verdicts) > 0,
        )
    )
    return int(found or 0)
