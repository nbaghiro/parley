"""The `needs` card: what's waiting on the recruiter, one line per kind.

Ref: `user:<id>` for everything, or `user:<id>:<search id>` for one search. It counts the same
groups as `GET /api/needs` (`app.decisions.needs`): hand-offs, replies, messages to approve,
people to review, suggestions and connections that stopped working. Each group has its count,
one line saying what's in it ("For Priya, Marcus and Elena") and the card key of its first item.

Action: `open {group?}`: checks the card is the recruiter's and returns it unchanged; the web
app then opens Needs you at that group.
"""

import uuid
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions
from app.activity import PROVIDERS
from app.cards.base import Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.decisions import Item
from app.tables import Candidate, Decision, Person, Search, User

TYPE = "needs"
Group = decisions.Group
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
    return text if len(text) <= 140 else text[:139].rstrip() + "…"


async def _who(session: AsyncSession, items: list[Item]) -> list[str]:
    ids = [i.decision_id for i in items if i.decision_id]
    if not ids:
        return []
    rows = (
        await session.execute(
            select(Decision.id, Person.name)
            .join(Candidate, Candidate.id == Decision.candidate_id)
            .join(Person, Person.id == Candidate.person_id)
            .where(Decision.id.in_(ids))
        )
    ).all()
    by_id = {d_id: name for d_id, name in rows}
    return [by_id[i] for i in ids if i in by_id]


async def line_for(session: AsyncSession, group: Group, items: list[Item]) -> str:
    if not items:
        return ""
    if group == "connections":
        providers = [PROVIDERS.get(i.ref.partition(":")[2], "A service") for i in items]
        return _short(f"{names(providers)} stopped working. Reconnect to carry on.")
    if group == "proposals":
        d = await session.get(Decision, items[0].decision_id) if items[0].decision_id else None
        return _short(str((d.payload or {}).get("why") or "") if d else "")
    if group == "people":
        titles = list(dict.fromkeys(i.search_title for i in items if i.search_title))
        if len(titles) > 1:
            return _short("In " + names(titles, 2))
    who = await _who(session, items)
    if group == "drafts":
        return _short("For " + names([first_name(w) for w in who])) if who else ""
    if group == "replies" and len(items) == 1 and who:
        d = await session.get(Decision, items[0].decision_id) if items[0].decision_id else None
        summary = str((d.payload or {}).get("summary") or "") if d else ""
        return _short(f"{who[0]}: {summary}" if summary else f"{who[0]} replied")
    if group == "replies":
        return _short("From " + names(who)) if who else ""
    return _short(names(who))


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
    search = await _scope(session, user, ref)
    found = await decisions.needs(session, user.id, search_id=search.id if search else None)
    groups = []
    for group in decisions.GROUPS:
        items = found.groups[group]
        groups.append(
            NeedLine(
                key=group,
                label=decisions.LABELS[group],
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
    await _scope(session, user, ref)
    group = args.get("group")
    if group is not None and group not in decisions.GROUPS:
        raise BadArgs(f"group must be one of {', '.join(decisions.GROUPS)}.")


ACTIONS = {"open": open_group}
