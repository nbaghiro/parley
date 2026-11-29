"""The `needs` card (plan section 5): what's waiting on the recruiter, one line per kind.

Ref: `user:<id>` for everything, or `user:<id>:<search id>` for one search. It counts the same
groups as `GET /api/needs` (`app.needs`): replies to answer, people to review, messages to
approve, people handed over, and checks. Each group has its count, one line saying what's in it
("For Priya, Marcus and Elena") and the card key of its first item, so the web app can open the
review straight on it.

Action: `open {group?}`, navigation like the people card's `open`: it checks the card is the
recruiter's and returns it unchanged, and the web app then opens Needs you (at that group).
"""

import uuid
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import replies
from app.cards.base import Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.tables import Candidate, Log, Message, Search, User

if TYPE_CHECKING:
    from app.needs import Item

TYPE = "needs"
# The groups of `app.needs` (not imported here: it imports the cards).
Group = Literal["replies", "people", "drafts", "handoffs", "notices"]
NAMES_SHOWN = 3
LINE_MAX = 140


class NeedLine(BaseModel):
    key: Group
    label: str
    count: int
    # One line about what's in the group, written for the recruiter; empty when count is 0.
    line: str
    # The card key of the group's first item, or null when the group is empty.
    first: str | None


class NeedsCard(CardData):
    type: Literal["needs"] = "needs"
    # Set when the card is about one search.
    search_id: str | None
    search_title: str | None
    total: int
    groups: list[NeedLine]


def ref_of(user: User, search_id: uuid.UUID | None = None) -> str:
    return f"user:{user.id}" + (f":{search_id}" if search_id else "")


def names(items: list[str], shown: int = NAMES_SHOWN) -> str:
    """ "A", "A and B", "A, B and C", "A, B and 4 more"."""
    if not items:
        return ""
    if len(items) <= shown:
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
    return ", ".join(items[:shown]) + f" and {len(items) - shown} more"


def first_name(name: str) -> str:
    return name.split()[0] if name.split() else name


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LINE_MAX else text[: LINE_MAX - 1].rstrip() + "…"


def _uuid(ref: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(ref.partition(":")[2])
    except ValueError:
        return None


async def _candidate_names(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(select(Candidate.id, Candidate.name).where(Candidate.id.in_(ids)))
    return {c_id: name for c_id, name in rows.all()}


async def line_for(session: AsyncSession, group: Group, items: list["Item"]) -> str:
    if not items:
        return ""
    if group in ("people", "handoffs"):
        titles = list(dict.fromkeys(i.search_title for i in items if i.search_title))
        if group == "people" and len(titles) > 1:
            return _short("In " + names(titles, 2))
        ids = [x for x in (_uuid(i.ref) for i in items) if x]
        found = await _candidate_names(session, ids)
        return _short(names([found[x] for x in ids if x in found]))
    if group in ("replies", "drafts"):
        ids = [x for x in (_uuid(i.ref) for i in items) if x]
        rows = (await session.execute(select(Message).where(Message.id.in_(ids)))).scalars().all()
        by_id = {m.id: m for m in rows}
        people = await _candidate_names(
            session, [m.candidate_id for m in rows if m.candidate_id is not None]
        )
        ordered = [by_id[x] for x in ids if x in by_id]
        who = [people.get(m.candidate_id, "") if m.candidate_id else "" for m in ordered]
        who = [w for w in who if w]
        if group == "drafts":
            return _short("For " + names([first_name(w) for w in who])) if who else ""
        if len(ordered) == 1 and who:
            read = await replies.classification(session, ordered[0])
            summary = str(read.data.get("summary") or "") if read else ""
            return _short(f"{who[0]}: {summary}" if summary else f"{who[0]} replied")
        return _short("From " + names(who)) if who else ""
    # Checks: the first notice's own text.
    log_id = _uuid(items[0].ref)
    row = await session.get(Log, log_id) if log_id else None
    text = str(row.data.get("text") or "") if row else ""
    if len(items) > 1:
        more = len(items) - 1
        text = f"{text} And {more} more {'check' if more == 1 else 'checks'}."
    return _short(text)


async def _scope(session: AsyncSession, user: User, ref: Ref) -> Search | None:
    if ref.kind != "user":
        raise CardNotFound
    try:
        if uuid.UUID(ref.id) != user.id:
            raise CardNotFound
        search_id = uuid.UUID(ref.args[0]) if ref.args else None
    except ValueError:
        raise CardNotFound from None
    if search_id is None:
        return None
    search = await session.scalar(
        select(Search).where(Search.id == search_id, Search.user_id == user.id)
    )
    if search is None:
        raise CardNotFound
    return search


async def load(session: AsyncSession, user: User, ref: Ref) -> NeedsCard:
    from app import needs

    search = await _scope(session, user, ref)
    found = await needs.collect(session, user, search_id=search.id if search else None)
    groups = []
    for group in needs.GROUPS:
        items = found.groups[group]
        groups.append(
            NeedLine(
                key=group,
                label=needs.LABELS[group],
                count=len(items),
                line=await line_for(session, group, items),
                first=items[0].key if items else None,
            )
        )
    return NeedsCard(
        key=key_of(TYPE, str(ref)),
        ref=str(ref),
        search_id=str(search.id) if search else None,
        search_title=search.title if search else None,
        total=found.total,
        groups=groups,
    )


async def open_group(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    from app import needs

    await _scope(session, user, ref)
    group = args.get("group")
    if group is not None and group not in needs.GROUPS:
        raise BadArgs(f"group must be one of {', '.join(needs.GROUPS)}.")


ACTIONS = {"open": open_group}
