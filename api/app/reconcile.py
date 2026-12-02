"""Starting workflows that should be running (`.docs/data-model.md` section 4.2).

A start or signal the API couldn't deliver (Temporal was briefly down) is logged and dropped,
so the worker looks for what's missing when it starts and every hour after: a SearchWorkflow
for every running or paused search, a CandidateWorkflow for every working candidate in an open
search whose workflow hasn't finished, and a MailboxWorkflow for every Gmail connection. Starts
use Temporal's use-existing policy, so a workflow already running is left alone.
"""

import asyncio
import contextlib
import logging
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.db import get_sessionmaker
from app.tables import Candidate, Connection, Search

log = logging.getLogger("parley.reconcile")

EVERY = timedelta(hours=1)
WORKING = ("approved", "contacted", "replied", "interested")


async def queue_missing(session: AsyncSession) -> int:
    """Queue a start for everything that should have a workflow. Returns how many."""
    n = 0
    searches = await session.scalars(
        select(Search.id).where(Search.status.in_(("running", "paused")))
    )
    for search_id in searches.all():
        signals.start(
            session,
            "SearchWorkflow",
            signals.search_workflow(search_id),
            {"search_id": str(search_id)},
        )
        n += 1
    # A finished candidate workflow leaves next_step at "none"; one that never started left it
    # empty.
    candidates = await session.scalars(
        select(Candidate.id)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Candidate.stage.in_(WORKING),
            Search.status.in_(("running", "paused")),
            or_(
                Candidate.next_step.is_(None),
                Candidate.next_step["kind"].astext != "none",
            ),
        )
    )
    for candidate_id in candidates.all():
        signals.start(
            session,
            "CandidateWorkflow",
            signals.candidate_workflow(candidate_id),
            {"candidate_id": str(candidate_id)},
        )
        n += 1
    mailboxes = await session.scalars(
        select(Connection.id).where(
            Connection.provider == "gmail", Connection.status.in_(("ok", "failed"))
        )
    )
    for connection_id in mailboxes.all():
        signals.start(
            session,
            "MailboxWorkflow",
            signals.mailbox_workflow(connection_id),
            {"connection_id": str(connection_id)},
        )
        n += 1
    return n


async def reconcile() -> int:
    async with get_sessionmaker()() as session:
        n = await queue_missing(session)
        await session.commit()
        await signals.deliver(session)
    return n


async def keep_reconciling(stop: asyncio.Event, every: timedelta = EVERY) -> None:
    """Reconcile now and then every `every` until `stop` is set. A failed pass is logged."""
    while not stop.is_set():
        try:
            n = await reconcile()
            log.info("reconciled %d workflows", n)
        except Exception:
            log.exception("reconciling workflows failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), every.total_seconds())
