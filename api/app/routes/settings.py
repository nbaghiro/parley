"""The recruiter's rules (`user.rules`, plan section 4.2): `GET` and `PUT /api/settings`."""

from fastapi import APIRouter

from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED
from app.log import subject, write_log
from app.shapes import Rules, dump

router = APIRouter(prefix="/api", tags=["settings"], responses=UNAUTHENTICATED)


@router.get("/settings", response_model=Rules)
async def read_settings(user: CurrentUser) -> Rules:
    return Rules.model_validate(user.rules)


@router.put("/settings", response_model=Rules)
async def update_settings(body: Rules, user: CurrentUser, session: Session) -> Rules:
    """Replace the rules. The body is the whole object, as `GET` returns it."""
    before = Rules.model_validate(user.rules)
    user.rules = dump(body)
    changed = sorted(key for key, value in dump(body).items() if dump(before).get(key) != value)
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
