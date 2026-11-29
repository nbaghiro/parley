"""What needs the recruiter (plan section 4.3), derived, never stored.

Five groups, each a list of cards to act on:

- `replies`: candidates' replies that are open and read (or couldn't be read), as `reply` cards;
- `people`: proposed candidates (still `new` and at or above the bar), as `person` cards;
- `drafts`: sequence messages waiting for approval, as `draft` cards (an answer waiting is
  counted once, with its reply);
- `handoffs`: candidates handed to the recruiter that they haven't marked done yet, as
  `person` cards (the person card's `resolve`);
- `notices`: notices nobody has resolved, as `notice` cards.

Searches that are closed are left out: nothing on them can be acted on. A notice that belongs
to no search (Today, or the recruiter's Gmail) is always in.

`collect` lists them, newest searches first within a group, and `counts_by_search` gives the
sidebar's number for each search.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import outreach, replies, scoring
from app.cards import notice
from app.shapes import Brief
from app.tables import Candidate, Log, Message, Search, User

Group = Literal["replies", "people", "drafts", "handoffs", "notices"]
GROUPS: tuple[Group, ...] = ("replies", "people", "drafts", "handoffs", "notices")
LABELS: dict[Group, str] = {
    "replies": "Replies",
    "people": "People to review",
    "drafts": "Messages to approve",
    "handoffs": "Handed to you",
    "notices": "Checks",
}


@dataclass(frozen=True)
class Item:
    group: Group
    type: str
    ref: str
    search_id: uuid.UUID | None
    search_title: str
    at: datetime

    @property
    def key(self) -> str:
        return f"{self.type}:{self.ref}"


@dataclass
class Needs:
    groups: dict[Group, list[Item]] = field(default_factory=lambda: {g: [] for g in GROUPS})

    @property
    def total(self) -> int:
        return sum(len(items) for items in self.groups.values())


async def collect(
    session: AsyncSession, user: User, *, search_id: uuid.UUID | None = None
) -> Needs:
    out = Needs()
    query = select(Search).where(Search.user_id == user.id, Search.status != "closed")
    if search_id is not None:
        query = query.where(Search.id == search_id)
    searches = {s.id: s for s in (await session.scalars(query)).all()}
    ids = list(searches)

    def item(group: Group, card_type: str, ref: str, s_id: uuid.UUID | None, at: datetime) -> Item:
        title = searches[s_id].title if s_id in searches else ""
        return Item(group, card_type, ref, s_id, title, at)

    if ids:
        # Replies: open and read, or reading failed.
        rows = (
            await session.execute(
                select(Message, Candidate)
                .join(Candidate, Candidate.id == Message.candidate_id)
                .where(
                    Message.user_id == user.id,
                    Message.speaker == "candidate",
                    Message.channel.in_(replies.REPLY_CHANNELS),
                    Candidate.search_id.in_(ids),
                )
                .order_by(Message.created_at.desc())
            )
        ).all()
        for reply, c in rows:
            if await replies.waiting(session, reply, c):
                out.groups["replies"].append(
                    item("replies", "reply", f"message:{reply.id}", c.search_id, reply.created_at)
                )

        # People: proposed candidates, best fit first.
        waiting = (
            await session.scalars(
                select(Candidate).where(Candidate.search_id.in_(ids), Candidate.stage == "new")
            )
        ).all()
        briefs = {s_id: Brief.model_validate(s.brief) for s_id, s in searches.items()}
        proposed = []
        for c in waiting:
            scored = scoring.score(c.stage, c.verdicts, briefs[c.search_id])
            if scored.proposed:
                proposed.append((scored.fit or 0, c))
        proposed.sort(key=lambda x: (-x[0], x[1].created_at))
        for _, c in proposed:
            out.groups["people"].append(
                item("people", "person", f"candidate:{c.id}", c.search_id, c.created_at)
            )

        # Drafts: sequence messages waiting for approval (answers count with their reply).
        drafts = (
            await session.scalars(
                select(Message)
                .where(
                    Message.user_id == user.id,
                    Message.search_id.in_(ids),
                    Message.channel.in_(outreach.OUTBOUND_CHANNELS),
                    Message.speaker != "candidate",
                    Message.status == "draft",
                    outreach.not_answer(),
                )
                .order_by(Message.created_at.desc())
            )
        ).all()
        for m in drafts:
            out.groups["drafts"].append(
                item("drafts", "draft", f"message:{m.id}", m.search_id, m.created_at)
            )

        # Hand-offs.
        handed = (
            await session.scalars(
                select(Candidate)
                .where(
                    Candidate.search_id.in_(ids),
                    Candidate.stage == "handed_off",
                    func.concat("candidate:", Candidate.id).not_in(
                        replies.handoff_done_query(user.id)
                    ),
                )
                .order_by(Candidate.created_at.desc())
            )
        ).all()
        for c in handed:
            out.groups["handoffs"].append(
                item("handoffs", "person", f"candidate:{c.id}", c.search_id, c.created_at)
            )

    # Notices: the search's own, and (unless one search was asked for) those of no search.
    for row in (
        await session.scalars(notice.unresolved_query(user).order_by(Log.created_at.desc()))
    ).all():
        raw = row.data.get("search_id")
        s_id = uuid.UUID(raw) if raw else None
        if s_id is None and search_id is not None:
            continue
        if s_id is not None and s_id not in searches:
            continue
        out.groups["notices"].append(
            item("notices", "notice", f"log:{row.id}", s_id, row.created_at)
        )
    return out


async def counts_by_search(session: AsyncSession, user: User) -> dict[uuid.UUID, int]:
    counts: dict[uuid.UUID, int] = {}
    found = await collect(session, user)
    for items in found.groups.values():
        for i in items:
            if i.search_id is not None:
                counts[i.search_id] = counts.get(i.search_id, 0) + 1
    return counts
