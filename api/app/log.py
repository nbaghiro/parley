"""The `log` writer: one row per thing that happened, in the caller's transaction.

Every change a recruiter or an agent makes, every account event and every agent step is written
here. Rows are added to the caller's session and flushed, not committed, so a log row lands or
disappears together with the change it describes.

Conventions:

- `actor` is who did it: `user`, `system`, `worker`, or an agent role (`planner`, `sourcer`,
  `writer`).
- `verb` is `noun.past_tense`, for example `user.created`, `stage.changed`, `run.step`.
- `subject` is `type:id`, for example `user:0193...`, `candidate:0193...`. Build it with
  `subject(...)` so the format stays the same everywhere.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.tables import Log


def subject(kind: str, id: uuid.UUID | str) -> str:
    return f"{kind}:{id}"


async def write_log(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    actor: str,
    verb: str,
    subject: str,
    data: dict[str, Any] | None = None,
    run_id: uuid.UUID | None = None,
) -> Log:
    row = Log(
        user_id=user_id,
        actor=actor,
        verb=verb,
        subject=subject,
        data=data or {},
        run_id=run_id,
    )
    session.add(row)
    await session.flush()
    return row
