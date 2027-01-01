"""The recruiter's rules (`user.rules`): `GET` and `PUT /api/settings`, and pausing everything.

`PUT` changes only the fields the body carries and keeps the rest as stored, so Settings and
Ground rules (and a tab opened before another saved) each send their own fields without undoing
the other's. A field it carries is replaced whole (the footer with both its lines). Changing a
default that searches inherit (autonomy, target, sequence, answers, hand-off triggers, credits)
reaches each open search that doesn't override it as if the search's own rule changed
(`app.searches.defaults_changed`): its workflow is told, stale suggestions are withdrawn, and
tighter autonomy puts emails the gate approved alone back for review. The mailbox settings
(daily limit, quiet hours) are read at send time, so a change to them times every approved
email that's waiting again (`app.sending.due`) and wakes its workflow to look again. A new
`brief_at` or time zone moves the recruiter's daily schedule. A change to the exclusions
withdraws what's waiting for anyone they now rule out (`app.people.leave_out`), and lifting one
lists the people it had stopped on a `resume` card in Needs you (`app.people.ask_to_resume`).

`GET /api/settings/usage` answers what Ground rules shows beside the rules: emails sent today
against the daily limit, and whether it's quiet hours now (and until when).

`POST /api/settings/pause` and `/resume` set and clear `user.paused_at` ("Pause everything"):
no sends and no new work until it's resumed. Resuming wakes the workflows of every open search
and of everyone still in a sequence, so they carry on straight away.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app import people, searches, sending, signals
from app.activity import record
from app.auth import CurrentUser
from app.checks import quiet_until, sends_today
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.shapes import SEARCH_RULE_KEYS, Rules, RulesChange, dump
from app.stage import IN_OUTREACH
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
    rules = user.rules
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
    return user.rules


@router.put("/settings", response_model=Rules)
async def update_settings(body: RulesChange, user: CurrentUser, session: Session) -> Rules:
    new = body.applied_to(user.rules)
    before = dump(user.rules)
    after = dump(new)
    changed = sorted(key for key, value in after.items() if before.get(key) != value)
    inherited = set(changed) & set(SEARCH_RULE_KEYS)
    open_ = await searches.lock_open(session, user) if inherited else []
    old, user.rules = user.rules, new
    if changed:
        await record(
            session, user_id=user.id, actor="you", verb="rules.changed", data={"fields": [*changed]}
        )
    if "exclude" in changed:
        await people.leave_out(session, user)
        await people.ask_to_resume(session, user, old)
    if {"brief_at", "quiet_hours"} & set(changed):
        signals.schedule_day(session, user.id, new.brief_at, new.quiet_hours.tz)
    if inherited:
        await searches.defaults_changed(session, user, open_, old, inherited)
    if {"daily_limit", "quiet_hours"} & set(changed):
        # Sends a limit held have a due_at in the future. Each is timed again under the new
        # limits, and its workflow looks again.
        now = datetime.now(UTC)
        held = await session.scalars(
            select(Message)
            .where(
                Message.user_id == user.id,
                Message.direction == "out",
                Message.status == "approved",
                Message.due_at > now,
            )
            .order_by(Message.id)
            .with_for_update()
        )
        woken: set[uuid.UUID] = set()
        for m in held.all():
            ctx = await sending.context(session, m)
            if ctx is not None:
                m.due_at = await sending.due(session, ctx, now)
            woken.add(m.candidate_id)
        for candidate_id in sorted(woken):
            signals.queue(session, signals.candidate_workflow(candidate_id), "rules_changed")
    return new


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
                Candidate.stage.in_(IN_OUTREACH),
            )
        )
        for candidate_id in working.all():
            signals.queue(session, signals.candidate_workflow(candidate_id), "resume")
    return Paused(paused_at=None)
