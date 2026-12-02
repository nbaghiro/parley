"""The `stats` card (plan section 5): the funnel, the reply rate and a 12-day trend.

Ref: `search:<id>` for one search, or `user:<id>` for the recruiter's open searches together,
which also lists each search on a row of its own (the Today table in the design). The numbers
are derived on every load (`app.stats`), so the card is never stale. It has no actions.
"""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import stats
from app.cards.base import CardData, CardNotFound, Ref, key_of
from app.shapes import Rules
from app.tables import Search, User

TYPE = "stats"
SearchStatus = Literal["draft", "running", "paused", "closed"]


class FunnelOut(BaseModel):
    sourced: int
    qualified: int
    contacted: int
    replied: int
    interested: int
    handed_off: int


class TodayOut(BaseModel):
    """Today in the recruiter's time zone."""

    sent: int
    replies: int
    added: int


class SearchStats(BaseModel):
    search_id: str
    title: str
    status: SearchStatus
    funnel: FunnelOut
    reply_rate: int | None
    trend: list[int]


class StatsCard(CardData):
    type: Literal["stats"] = "stats"
    scope: Literal["search", "user"]
    # Set for a search's card; null for the recruiter's.
    search_id: str | None
    title: str
    status: SearchStatus | None
    # When counting started: the search's creation, or the oldest open search's.
    since: datetime | None
    funnel: FunnelOut
    # Replied over contacted, as a whole percent; null before anyone is contacted.
    reply_rate: int | None
    # The trend's days, oldest first, today last (recruiter's time zone).
    days: list[date]
    # Replies per day over `days`.
    trend: list[int]
    # Sequence messages sent per day over `days`.
    sent_trend: list[int]
    today: TodayOut
    # The recruiter's card only: one row per open search, newest first.
    searches: list[SearchStats]


def ref_of_search(search: Search | uuid.UUID) -> str:
    return f"search:{search.id if isinstance(search, Search) else search}"


def ref_of_user(user: User) -> str:
    return f"user:{user.id}"


def funnel_out(f: stats.Funnel) -> FunnelOut:
    return FunnelOut(
        sourced=f.sourced,
        qualified=f.qualified,
        contacted=f.contacted,
        replied=f.replied,
        interested=f.interested,
        handed_off=f.handed_off,
    )


async def _scope(
    session: AsyncSession, user: User, ref: Ref
) -> tuple[Literal["search", "user"], list[Search]]:
    try:
        ident = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    if ref.kind == "user":
        if ident != user.id:
            raise CardNotFound
        return "user", await stats.open_searches(session, user.id)
    if ref.kind == "search":
        search = await session.scalar(
            select(Search).where(Search.id == ident, Search.user_id == user.id)
        )
        if search is None:
            raise CardNotFound
        return "search", [search]
    raise CardNotFound


async def load(session: AsyncSession, user: User, ref: Ref) -> StatsCard:
    scope, searches = await _scope(session, user, ref)
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    now = datetime.now().astimezone()
    found = await stats.for_searches(session, user.id, searches, tz, now)
    numbers = found.total
    search = searches[0] if scope == "search" else None
    rows = (
        [
            SearchStats(
                search_id=str(s.id),
                title=s.title,
                status=s.status,
                funnel=funnel_out(found.by_search[s.id].funnel),
                reply_rate=found.by_search[s.id].reply_rate,
                trend=found.by_search[s.id].trend,
            )
            for s in searches
        ]
        if scope == "user"
        else []
    )
    return StatsCard(
        key=key_of(TYPE, str(ref)),
        ref=str(ref),
        scope=scope,
        search_id=str(search.id) if search else None,
        title=search.title if search else "All searches",
        status=search.status if search else None,
        since=numbers.since,
        funnel=funnel_out(numbers.funnel),
        reply_rate=numbers.reply_rate,
        days=stats.days(tz, now),
        trend=numbers.trend,
        sent_trend=numbers.sent_trend,
        today=TodayOut(
            sent=numbers.sent_today, replies=numbers.replies_today, added=numbers.added_today
        ),
        searches=rows,
    )


def view(card: StatsCard) -> dict[str, Any]:
    """What the Planner's `read_stats` tool returns: the card's numbers, without its key."""
    return card.model_dump(mode="json", exclude={"key", "ref", "type"})


ACTIONS: dict[str, Any] = {}
