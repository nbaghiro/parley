"""`POST /api/invites`: the public site's request-an-invite form, while sign-up is invite-only.

Anonymous. Counts against the same per-IP and per-address limits as the sign-in routes
(`app.limits`), so it can't be used to fill the table. The form carries a hidden `website`
field that people never see; a request that fills it is answered the same way and not stored.
Asking again with the same address updates that address's row. The answer never says whether the
address had asked before.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert

from app import limits
from app.db import Session
from app.routes.auth import EmailField
from app.tables import InviteRequest

router = APIRouter(prefix="/api", tags=["invites"])

Short = Annotated[str, Field(max_length=200)]

Volume = Literal["", "1-2", "3-10", "11-25", "25+"]


class InviteIn(BaseModel):
    email: EmailField
    name: Annotated[str, Field(min_length=1, max_length=100)]
    company: Short = ""
    hiring: Annotated[str, Field(max_length=1000)] = ""
    volume: Volume = ""
    # The honeypot: hidden from people, so only a script fills it.
    website: Short = ""


class InviteOut(BaseModel):
    ok: bool


@router.post("/invites", status_code=202, response_model=InviteOut)
async def request_invite(body: InviteIn, request: Request, session: Session) -> InviteOut:
    limits.check(request, body.email)
    if body.website:
        return InviteOut(ok=True)
    fields = {
        "name": body.name.strip(),
        "company": body.company.strip(),
        "hiring": body.hiring.strip(),
        "volume": body.volume,
    }
    await session.execute(
        insert(InviteRequest)
        .values(email=body.email, **fields)
        .on_conflict_do_update(
            index_elements=[InviteRequest.email],
            set_={**fields, "updated_at": datetime.now(UTC)},
        )
    )
    await session.commit()
    return InviteOut(ok=True)
