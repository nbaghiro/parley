"""The block list (plan sections 6, 8 and 10): people Parley never contacts, one list across
channels.

- `GET /api/blocks` lists the recruiter's own rows, newest first. The platform-wide rows (no
  `user_id`) are checked before every send but aren't listed.
- `POST /api/blocks {value}` adds an email address or a LinkedIn profile URL (reason
  `manual`). The value is normalized: an address lower-cased, a profile URL as
  `https://www.linkedin.com/in/<slug>`. Adding one that's already there answers the row that's
  there. Anything else answers 422 `bad_value`.
- `DELETE /api/blocks/{id}` removes a row the recruiter added. Rows from an unsubscribe, a
  bounce or a complaint answer 409 `action_refused`: removing them would contact someone who
  asked not to be.

Every change writes a log row.
"""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth import CurrentUser
from app.checks import normalize_block
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, not_found, problem
from app.log import subject, write_log
from app.tables import Block

router = APIRouter(prefix="/api", tags=["blocks"], responses=UNAUTHENTICATED)

Reason = Literal["opt_out", "bounce", "complaint", "manual"]


class BlockOut(BaseModel):
    id: str
    value: str
    reason: Reason
    created_at: datetime


class NewBlock(BaseModel):
    value: str = Field(min_length=1, max_length=320)


def _out(row: Block) -> BlockOut:
    return BlockOut(id=str(row.id), value=row.value, reason=row.reason, created_at=row.created_at)


@router.get("/blocks", response_model=list[BlockOut])
async def list_blocks(user: CurrentUser, session: Session) -> list[BlockOut]:
    rows = await session.scalars(
        select(Block)
        .where(Block.user_id == user.id)
        .order_by(Block.created_at.desc(), Block.id.desc())
    )
    return [_out(r) for r in rows.all()]


@router.post("/blocks", status_code=201, response_model=BlockOut, responses=errors(422))
async def add_block(body: NewBlock, user: CurrentUser, session: Session) -> BlockOut:
    value = normalize_block(body.value)
    if value is None:
        raise problem(
            422,
            "bad_value",
            "That isn't an email address or a LinkedIn profile URL (linkedin.com/in/...).",
        )
    existing = await session.scalar(
        select(Block).where(Block.user_id == user.id, Block.value == value)
    )
    if existing is not None:
        return _out(existing)
    row = Block(user_id=user.id, value=value, reason="manual")
    session.add(row)
    await session.flush()
    await session.refresh(row)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="block.added",
        subject=subject("block", row.id),
        data={"value": value, "reason": "manual"},
    )
    return _out(row)


@router.delete("/blocks/{block_id}", status_code=204, responses=errors(404, 409))
async def remove_block(block_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    row = await session.scalar(select(Block).where(Block.id == block_id, Block.user_id == user.id))
    if row is None:
        raise not_found("That entry")
    if row.reason != "manual":
        raise problem(
            409,
            "action_refused",
            "This person asked not to be contacted, or their address bounced, so they stay on "
            "the list.",
        )
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="block.removed",
        subject=subject("block", row.id),
        data={"value": row.value},
    )
    await session.delete(row)
    return Response(status_code=204)
