"""Activities: everything a workflow does that touches Postgres, Gmail, people providers or a
model. Each is idempotent, so Temporal can retry it."""

from collections.abc import Awaitable, Callable

from app.activities import candidate, common, day, mailbox, search

ACTIVITIES: list[Callable[..., Awaitable[object]]] = [
    common.set_next_step,
    candidate.look,
    candidate.guard_message,
    candidate.write_step,
    candidate.read_reply,
    candidate.ask,
    candidate.send,
    candidate.announce_handoff,
    candidate.check_in,
    search.look,
    search.source_round,
    search.rescore,
    search.close,
    mailbox.sync,
    day.brief,
    day.digest,
    day.quiet_searches,
    day.skip_patterns,
    day.sweep,
]
