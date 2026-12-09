"""Invite-only sign-up: who may make an account while `INVITE_ONLY` is on.

`may_join` is the one check. It passes for everyone while sign-up is open, for an account that
already exists (by its Neon `sub` or its address), for an address or `@domain` in
`INVITE_ALLOW`, and for an address whose invite request (`invite_request`, from the public form)
has `invited_at` set. The API asks it at sign-up before Neon is called, when a session opens
(password, code or Google), and on the first request that would create the recruiter's row.

Inviting someone from the command line, against the database in DATABASE_URL:

    uv run python -m app.invites list            # the requests, newest first
    uv run python -m app.invites invite a@b.com  # set invited_at (adds a row if they never asked)

Parley doesn't email the invite itself yet: write to the person once they're invited.
"""

import asyncio
import sys
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import get_settings
from app.tables import InviteRequest, User


def allowed(email: str) -> bool:
    """In INVITE_ALLOW by address or by domain."""
    email = email.strip().lower()
    allow = get_settings().invite_allow
    return email in allow or "@" + email.rpartition("@")[2] in allow


async def may_join(session: AsyncSession, email: str, *, sub: str | None = None) -> bool:
    if not get_settings().invite_only or allowed(email):
        return True
    known = User.email == email if sub is None else or_(User.auth_id == sub, User.email == email)
    if await session.scalar(select(User.id).where(known).limit(1)) is not None:
        return True
    invited = await session.scalar(
        select(InviteRequest.id).where(
            InviteRequest.email == email, InviteRequest.invited_at.is_not(None)
        )
    )
    return invited is not None


async def invite(session: AsyncSession, email: str) -> None:
    """Mark an address invited, adding its row when it never asked through the form."""
    now = datetime.now(UTC)
    email = email.strip().lower()
    await session.execute(
        insert(InviteRequest)
        .values(email=email, name=email.split("@")[0], invited_at=now)
        .on_conflict_do_update(
            index_elements=[InviteRequest.email], set_={"invited_at": now, "updated_at": now}
        )
    )
    await session.commit()


async def _main(args: list[str]) -> int:
    from app.db import dispose_engine, get_sessionmaker

    try:
        async with get_sessionmaker()() as session:
            if args[:1] == ["list"]:
                rows = await session.scalars(
                    select(InviteRequest).order_by(InviteRequest.created_at.desc())
                )
                for r in rows:
                    state = f"invited {r.invited_at:%Y-%m-%d}" if r.invited_at else "waiting"
                    print(f"{r.created_at:%Y-%m-%d}  {state:<18} {r.email}  {r.name}", end="")
                    print(f"  {r.company}  [{r.volume}]  {r.hiring}".rstrip())
                return 0
            if len(args) == 2 and args[0] == "invite":
                await invite(session, args[1])
                print(f"Invited {args[1].strip().lower()}.")
                return 0
    finally:
        await dispose_engine()
    print("usage: python -m app.invites list | invite <email>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
