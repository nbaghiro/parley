"""The recruiter's rules (`user.rules`): `GET` and `PUT /api/settings`, and pausing everything.

`PUT` replaces the whole object, as `GET` returns it. Changing a default that searches inherit
(autonomy, target, sequence, answers, hand-off triggers) tells each open search's workflow;
the mailbox settings (daily limit, quiet hours) are read at send time, so a change to them wakes
every candidate workflow holding an approved email, which looks again at when it may send. A new
`brief_at` or time zone moves the recruiter's daily schedule.

`GET /api/settings/usage` answers what Ground rules shows beside the rules: emails sent today
against the daily limit, and whether it's quiet hours now (and until when).

`POST /api/settings/pause` and `/resume` set and clear `user.paused_at` ("Pause everything"):
no sends and no new work until it's resumed. Resuming wakes the workflows of every open search
and of everyone still in a sequence, so they carry on straight away.
"""

from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app import signals
from app.activity import record
from app.auth import CurrentUser
from app.checks import quiet_until, sends_today
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.shapes import SEARCH_RULE_KEYS, Rules, dump
from app.tables import Candidate, Message, Search

router = APIRouter(prefix="/api", tags=["settings"], responses=UNAUTHENTICATED)


class Usage(BaseModel):
    # Emails sent today (recruiter's time zone), including any going out right now. LinkedIn
    # messages are sent by hand and don't count.
    sends_today: int
    daily_limit: int
    # When quiet hours end, if it's quiet hours now; null otherwise.
    quiet_until: datetime | None
    tz: str
    paused: bool


class Paused(BaseModel):
    paused_at: datetime | None


@router.get("/settings/usage", response_model=Usage)
async def read_usage(user: CurrentUser, session: Session) -> Usage:
    rules = Rules.model_validate(user.rules)
    now = datetime.now(UTC)
    tz = rules.quiet_hours.tz
    return Usage(
        sends_today=await sends_today(session, user.id, tz, now),
        daily_limit=rules.daily_limit,
        quiet_until=quiet_until(rules, now),
        tz=tz,
        paused=user.paused_at is not None,
    )


@router.get("/settings", response_model=Rules)
async def read_settings(user: CurrentUser) -> Rules:
    return Rules.model_validate(user.rules)


@router.put("/settings", response_model=Rules)
async def update_settings(body: Rules, user: CurrentUser, session: Session) -> Rules:
    before = dump(Rules.model_validate(user.rules))
    after = dump(body)
    user.rules = after
    changed = sorted(key for key, value in after.items() if before.get(key) != value)
    if changed:
        await record(
            session, user_id=user.id, actor="you", verb="rules.changed", data={"fields": changed}
        )
    if {"brief_at", "quiet_hours"} & set(changed):
        signals.schedule_day(session, user.id, body.brief_at, body.quiet_hours.tz)
    if set(changed) & set(SEARCH_RULE_KEYS):
        open_ = await session.scalars(
            select(Search.id).where(Search.user_id == user.id, Search.status != "closed")
        )
        for search_id in open_.all():
            signals.queue(session, signals.search_workflow(search_id), "rules_changed")
    if {"daily_limit", "quiet_hours"} & set(changed):
        # Sends a limit held have a due_at in the future; the workflow only retries those.
        held = await session.scalars(
            select(Message.candidate_id)
            .where(
                Message.user_id == user.id,
                Message.direction == "out",
                Message.status == "approved",
                Message.due_at > datetime.now(UTC),
            )
            .distinct()
        )
        for candidate_id in held.all():
            signals.queue(session, signals.candidate_workflow(candidate_id), "rules_changed")
    return body


# Stages a candidate workflow is still running in.
WORKING = ("approved", "contacted", "replied", "interested")


@router.post("/settings/pause", response_model=Paused)
async def pause_everything(user: CurrentUser, session: Session) -> Paused:
    if user.paused_at is None:
        user.paused_at = datetime.now(UTC)
        await record(session, user_id=user.id, actor="you", verb="account.paused")
    return Paused(paused_at=user.paused_at)


@router.post("/settings/resume", response_model=Paused)
async def resume_everything(user: CurrentUser, session: Session) -> Paused:
    if user.paused_at is not None:
        user.paused_at = None
        await record(session, user_id=user.id, actor="you", verb="account.resumed")
        open_ = (
            await session.scalars(
                select(Search.id).where(Search.user_id == user.id, Search.status != "closed")
            )
        ).all()
        for search_id in open_:
            signals.queue(session, signals.search_workflow(search_id), "resume")
        working = await session.scalars(
            select(Candidate.id).where(
                Candidate.user_id == user.id,
                Candidate.search_id.in_(open_),
                Candidate.stage.in_(WORKING),
            )
        )
        for candidate_id in working.all():
            signals.queue(session, signals.candidate_workflow(candidate_id), "resume")
    return Paused(paused_at=None)
