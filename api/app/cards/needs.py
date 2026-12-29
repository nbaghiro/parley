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
from app.cards.base import Args, CardData, Ref, card_search, key_of, ref_uuid
from app.decisions import Item
from app.refusals import BadArgs, CardNotFound
from app.status import first_name, join_words
from app.tables import Candidate, Decision, Person, Search, User

TYPE = "needs"
Group = decisions.Group
NAMES_SHOWN = 3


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
    by_id = dict(rows)
    return [by_id[i] for i in ids if i in by_id]


async def line_for(session: AsyncSession, group: Group, items: list[Item]) -> str:
    if not items:
        return ""
    if group == "connections":
        providers = [PROVIDERS.get(i.ref.partition(":")[2], "A service") for i in items]
        listed = join_words(providers, NAMES_SHOWN)
        return _short(f"{listed} stopped working. Reconnect to carry on.")
    if group == "proposals":
        d = await session.get(Decision, items[0].decision_id) if items[0].decision_id else None
        if d is not None and d.kind == "resume":
            return _short("People an exclusion had stopped can be picked up again")
        return _short(str(d.payload.get("why") or "") if d else "")
    if group == "people":
        titles = list(dict.fromkeys(i.search_title for i in items if i.search_title))
        if len(titles) > 1:
            return _short("In " + join_words(titles, 2))
    who = await _who(session, items)
    if group == "drafts":
        return _short("For " + join_words([first_name(w) for w in who], NAMES_SHOWN)) if who else ""
    if group == "replies" and len(items) == 1 and who:
        d = await session.get(Decision, items[0].decision_id) if items[0].decision_id else None
        summary = str(d.payload.get("summary") or "") if d else ""
        return _short(f"{who[0]}: {summary}" if summary else f"{who[0]} replied")
    if group == "replies":
        return _short("From " + join_words(who, NAMES_SHOWN)) if who else ""
    return _short(join_words(who, NAMES_SHOWN))


async def _scope(session: AsyncSession, user: User, ref: Ref) -> Search | None:
    if ref_uuid(ref, "user") != user.id:
        raise CardNotFound
    try:
        search_id = uuid.UUID(ref.args[0]) if ref.args else None
    except ValueError:
        raise CardNotFound from None
    if search_id is None:
        return None
    return await card_search(session, user, search_id)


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
