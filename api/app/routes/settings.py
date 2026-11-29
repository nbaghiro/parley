"""The recruiter's rules (`user.rules`, plan section 4.2): `GET` and `PUT /api/settings`.

Changing quiet hours or the daily limit makes the approved emails they were holding due again,
so shortening quiet hours lets a held email go without waiting for the old end.

`GET /api/settings/usage` answers what Ground rules shows beside the rules: emails sent today
against the daily limit, and whether it's quiet hours now (and until when).
"""

from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.log import subject, write_log
from app.shapes import Rules, dump

router = APIRouter(prefix="/api", tags=["settings"], responses=UNAUTHENTICATED)


class Usage(BaseModel):
    # Emails sent today (recruiter's time zone), including any going out right now. LinkedIn
    # messages are sent by hand and don't count.
    sends_today: int
    daily_limit: int
    # When quiet hours end, if it's quiet hours now; null otherwise.
    quiet_until: datetime | None
    tz: str


@router.get("/settings/usage", response_model=Usage)
async def read_usage(user: CurrentUser, session: Session) -> Usage:
    from app.checks import quiet_until, sends_today

    rules = Rules.model_validate(user.rules)
    now = datetime.now(UTC)
    tz = rules.quiet_hours.tz
    return Usage(
        sends_today=await sends_today(session, user, tz, now),
        daily_limit=rules.daily_limit,
        quiet_until=quiet_until(rules, now),
        tz=tz,
    )


@router.get("/settings", response_model=Rules)
async def read_settings(user: CurrentUser) -> Rules:
    return Rules.model_validate(user.rules)


@router.put("/settings", response_model=Rules)
async def update_settings(body: Rules, user: CurrentUser, session: Session) -> Rules:
    """Replace the rules. The body is the whole object, as `GET` returns it."""
    before = Rules.model_validate(user.rules)
    user.rules = dump(body)
    changed = sorted(key for key, value in dump(body).items() if dump(before).get(key) != value)
    if {"quiet_hours", "daily_limit"} & set(changed):
        # Emails those rules were holding are looked at again on the worker's next tick, which
        # holds them again if the new rules still say so.
        from app.sending import release_held

        await release_held(session, user.id, {"quiet_hours", "daily_limit"})
    if changed:
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb="rules.changed",
            subject=subject("user", user.id),
            data={"fields": changed},
        )
    return body
