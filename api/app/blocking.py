"""Stopping contact with a person (plan sections 8 and 10): one place for an unsubscribe, an
opt-out reply, a bounce and a complaint.

`stop_contact` adds the addresses (and LinkedIn URLs) to the recruiter's block list with the
reason, moves every candidate of this recruiter with one of those values to `declined`, and
fails anything still waiting to go to them (drafts, approved messages and answers), logging
why on each. It's idempotent: a second call finds the rows blocked, the people declined and
nothing waiting, and changes nothing.

A block row the recruiter added by hand (`manual`) takes the stronger reason, so it can no
longer be removed from Settings: the person asked not to be contacted, or the address doesn't
work.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.log import subject, write_log
from app.tables import Block, Candidate, Message, Search, User

Reason = Literal["opt_out", "bounce", "complaint"]
WAITING = ("draft", "approved")


@dataclass
class Stopped:
    # The values newly added to the block list.
    blocked: list[str] = field(default_factory=list)
    # Everyone matching, and of those, who moved to declined now.
    people: list[Candidate] = field(default_factory=list)
    declined: list[Candidate] = field(default_factory=list)
    failed: list[uuid.UUID] = field(default_factory=list)


async def block(session: AsyncSession, user: User, value: str, reason: Reason) -> bool:
    """Add `value` to the recruiter's block list. Returns False when it was already there."""
    row = await session.scalar(select(Block).where(Block.user_id == user.id, Block.value == value))
    if row is not None:
        if row.reason == "manual":
            row.reason = reason
        return False
    session.add(Block(user_id=user.id, value=value, reason=reason))
    await session.flush()
    return True


async def stop_contact(
    session: AsyncSession,
    user: User,
    *,
    values: Sequence[str | None],
    reason: Reason,
    actor: str,
    stage_why: str,
    failed_why: Callable[[Candidate], str],
) -> Stopped:
    """Block `values` and stop everything to the people they belong to (see the module
    docstring). `failed_why(person)` is the reason written on each message that won't go."""
    from app.stage import set_stage

    wanted = list(dict.fromkeys(v for v in values if v))
    out = Stopped()
    for v in wanted:
        if await block(session, user, v, reason):
            out.blocked.append(v)
    if not wanted:
        return out
    people = (
        await session.scalars(
            select(Candidate)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Search.user_id == user.id,
                or_(Candidate.email.in_(wanted), Candidate.linkedin.in_(wanted)),
            )
            .order_by(Candidate.created_at)
        )
    ).all()
    for person in people:
        out.people.append(person)
        waiting = (
            await session.scalars(
                select(Message)
                .where(
                    Message.candidate_id == person.id,
                    Message.channel.in_(("email", "linkedin")),
                    Message.speaker != "candidate",
                    Message.status.in_(WAITING),
                )
                .with_for_update()
            )
        ).all()
        for m in waiting:
            m.status = "failed"
            out.failed.append(m.id)
            await write_log(
                session,
                user_id=user.id,
                actor=actor,
                verb="send.failed",
                subject=subject("message", m.id),
                data={
                    "check": "block",
                    "reason": failed_why(person),
                    "candidate_id": str(person.id),
                },
            )
        if person.stage != "declined":
            await set_stage(session, person, "declined", actor=actor, why=stage_why)
            out.declined.append(person)
    return out
