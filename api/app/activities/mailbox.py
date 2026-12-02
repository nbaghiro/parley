"""The mailbox workflow's activity (`.docs/agent-runtime.md` section 2.3): read one Gmail
account's history since the last history id. Each reply on a Parley thread is recorded and its
candidate's workflow gets `reply_received`; bounces put the person on the never-contact list."""

from temporalio import activity

from app import mail
from app.activities.common import uid
from app.db import get_sessionmaker
from app.tables import Connection
from app.workflows.shared import SyncIn, SyncOut


@activity.defn(name="mailbox.sync")
async def sync(inp: SyncIn) -> SyncOut:
    connection_id = uid(inp.connection_id)
    result = await mail.sync(connection_id, since=inp.since, skip=frozenset(inp.skip))
    async with get_sessionmaker()() as session:
        connection = await session.get(Connection, connection_id)
        if connection is None or connection.provider != "gmail":
            return SyncOut(state="gone")
        if connection.status != "ok":
            return SyncOut(state="failed", history_id=result.history_id or inp.since)
    return SyncOut(
        state="ok", history_id=result.history_id or inp.since, set_aside=result.set_aside
    )


ACTIVITIES = [sync]
