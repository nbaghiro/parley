"""Today (plan sections 1 and 13, M6): `GET /api/today`.

What the Today screen opens on: the recruiter's name for the question ("What should we work
on, Avery?"), this morning's summary once the brief job has written it, how much is waiting,
and the keys of the `needs` and `stats` cards to load with `GET /api/cards`.

`started` is true once the recruiter has written in the Today conversation today (their time
zone): the screen then shows the conversation (`GET /api/messages?today=1`) with the composer
at the bottom instead of the centered prompt. The summary is the first message of the day in
that conversation, so it stays in the thread either way.

The day boundary and the summary's time are worked out here, in the recruiter's time zone
(`rules.quiet_hours.tz`), the same way the brief job does, so the browser's own clock and zone
never decide which day it is.
"""

from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app import morning, needs, stats
from app.auth import CurrentUser
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.cards.base import key_of
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.shapes import CardRef, Rules

router = APIRouter(prefix="/api", tags=["today"], responses=UNAUTHENTICATED)


class TodaySummary(BaseModel):
    message_id: str
    body: str
    cards: list[CardRef]
    created_at: datetime


class Today(BaseModel):
    name: str
    first_name: str
    # Today's date in the recruiter's time zone.
    date: date
    # This morning's summary, or null before the brief job has written it (or when there's
    # nothing to summarise: no open search yet).
    summary: TodaySummary | None
    # Everything waiting on the recruiter, the same total as GET /api/needs/count.
    needs_total: int
    # Card keys for GET /api/cards: the needs card and the stats card over every open search.
    needs_key: str
    stats_key: str
    # The recruiter has open searches (draft, live or paused).
    has_searches: bool
    # The recruiter has written in the Today conversation today.
    started: bool
    # When the morning summary is written, on the recruiter's clock (`rules.brief_at`).
    brief_at: str
    # The recruiter's time zone (`rules.quiet_hours.tz`), which `date`, `started` and
    # `brief_at` are worked out in.
    tz: str
    # Today's `brief_at` as a moment. Before it, Today says when the summary arrives; after it,
    # with no summary, that there isn't one yet.
    brief_due_at: datetime


@router.get("/today", response_model=Today)
async def today(user: CurrentUser, session: Session) -> Today:
    rules = Rules.model_validate(user.rules)
    summary = await morning.todays_brief(session, user)
    found = await needs.collect(session, user)
    searches = await stats.open_searches(session, user.id)
    first = user.name.split()[0] if user.name.split() else user.name
    return Today(
        name=user.name,
        first_name=first,
        date=morning.local_date(rules.quiet_hours.tz),
        summary=TodaySummary(
            message_id=str(summary.id),
            body=summary.body,
            cards=[CardRef.model_validate(c) for c in summary.cards],
            created_at=summary.created_at,
        )
        if summary is not None
        else None,
        needs_total=found.total,
        needs_key=key_of(needs_card.TYPE, needs_card.ref_of(user)),
        stats_key=key_of(stats_card.TYPE, stats_card.ref_of_user(user)),
        has_searches=bool(searches),
        started=await morning.started_today(session, user),
        brief_at=rules.brief_at,
        tz=rules.quiet_hours.tz,
        brief_due_at=morning.brief_moment(rules),
    )
