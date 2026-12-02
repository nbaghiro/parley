"""Activities: everything a workflow does that touches Postgres, Gmail, people providers or a
model. Each is idempotent, so Temporal can retry it."""

from typing import Any

from app.activities import candidate, common, day, mailbox, search

ACTIVITIES: list[Any] = [
    common.set_next_step,
    *candidate.ACTIVITIES,
    *search.ACTIVITIES,
    *mailbox.ACTIVITIES,
    *day.ACTIVITIES,
]
