"""Starting workflows that should be running, and waking those a lost signal left behind
(`.docs/data-model.md` section 4.2).

A start or signal the API couldn't deliver (Temporal was briefly down, or the process stopped
between the commit and the signal) is logged and dropped, so the worker looks for what's missing
as it starts and every hour after:

- a SearchWorkflow for every running or paused search;
- a CandidateWorkflow for every working candidate in an open search whose workflow hasn't
  finished, a paused one included (a paused candidate shows no next step, and its workflow may
  have been ended under it);
- `reply_received` for every reply still unread `UNREAD_AFTER` after it was recorded, in any
  search, closed ones too, so an opt-out or a decline still counts. It starts a finished
  workflow again (`app.temporal`) and only wakes a running one;
- a CandidateWorkflow for every closing note or opt-out confirmation approved and not sent, in
  any search;
- a CandidateWorkflow for everyone approved with nothing drafted in a search whose credit
  allowance was raised in the last `RAISED_WITHIN`: the raise restarts the people the Writer gave
  up on (`app.searches`), and this recovers a restart that was lost. Only a recent raise counts,
  so someone the Writer can't write to isn't retried every hour;
- `pipeline_changed` for every running search with a Find more still unanswered
  (`app.agents.work.pending_more`), so one whose signal was lost runs its round. The workflow
  acts on each ask once, so waking it again changes nothing;
- a MailboxWorkflow for every Gmail connection.

A demo account seeded with open searches (`app.demo`) is history no workflow ever ran, so
outside production every query leaves out the recruiters marked `SEEDED`: starting their
workflows would move the rows the demo and the end-to-end specs read.

Starts use Temporal's use-existing policy, so a workflow already running is left alone, and a
signal to a running workflow only makes it read Postgres again. Each query reads `BATCH` rows at
a time in id order, through an index, and what a batch queued is delivered before the next is
read. `keep_reconciling` also sets every recruiter's daily schedule on each pass (`sync`, which
the worker points at `app.temporal.sync_schedules`), so a lost schedule comes back within the
hour, and first ends every trial that ran out without a plan (`app.billing.end_lapsed_trials`).
Under TIME_SCALE the hour shrinks like every other wait (`every`), to no less than `MIN_EVERY`.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import ColumnElement, Select, Text, cast, func, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app import billing, candidates, outreach, signals
from app.agents import work
from app.db import get_sessionmaker
from app.settings import get_settings
from app.stage import IN_OUTREACH
from app.tables import Activity, Candidate, Connection, Decision, Message, Search
from app.temporal import CANDIDATE_PREFIX
from app.workflows.shared import Timing

log = logging.getLogger("parley.reconcile")

EVERY = timedelta(hours=1)
# The shortest pass interval under TIME_SCALE: each pass also sets every recruiter's schedule.
MIN_EVERY = timedelta(minutes=1)
BATCH = 500
# A reply still unread this long after it was recorded most likely lost its signal. One that's
# being read gets a duplicate, which only wakes its workflow.
UNREAD_AFTER = timedelta(minutes=5)
# Longer than two passes, so a raise is still seen when one pass fails.
RAISED_WITHIN = timedelta(hours=3)
OPEN = ("running", "paused")
# SQL rather than bound values, so Postgres can use the partial indexes on message.
UNREAD = text("message.direction = 'in' and message.intent is null")
APPROVED = text("message.status = 'approved'")
# The activity verb `app.demo` records on an account it seeds with open searches.
SEEDED = "demo.seeded"

type Ids = Select[uuid.UUID]
type Finder = tuple[
    Callable[[], Ids], InstrumentedAttribute[uuid.UUID], Callable[[AsyncSession, uuid.UUID], None]
]


def every(times: Timing) -> timedelta:
    return max(times.of(EVERY), MIN_EVERY)


def _live(owner: InstrumentedAttribute[uuid.UUID]) -> ColumnElement[bool]:
    """Not a seeded demo account. Production has none, so it skips the lookup."""
    if get_settings().environment == "production":
        return true()
    return ~select(Activity.id).where(Activity.user_id == owner, Activity.verb == SEEDED).exists()


def _reply_received(session: AsyncSession, candidate_id: uuid.UUID) -> None:
    signals.queue(session, signals.candidate_workflow(candidate_id), "reply_received")


def _searches() -> Ids:
    return select(Search.id).where(Search.status.in_(OPEN), _live(Search.user_id))


def _working() -> Ids:
    # A finished candidate workflow leaves next_step at "none"; one that never started left it
    # empty (SQL null, or JSON null in rows written before the column stored None as null), or
    # as Approve left it ("Writing the intro", until the workflow's first look).
    kind = func.coalesce(Candidate.next_step["kind"].astext, "")
    return (
        select(Candidate.id)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Candidate.stage.in_(IN_OUTREACH),
            Search.status.in_(OPEN),
            or_(
                kind != "none",
                Candidate.next_step["label"].astext.in_(("Paused", candidates.WRITING_INTRO)),
            ),
            _live(Candidate.user_id),
        )
    )


def _unread() -> Ids:
    # The same test as `candidate.look`: no intent, and no `reply` decision asking about it.
    asked = (
        select(Decision.id)
        .where(
            Decision.workflow_id == func.concat(CANDIDATE_PREFIX, cast(Message.candidate_id, Text)),
            Decision.key == func.concat("reply:", cast(Message.id, Text)),
        )
        .exists()
    )
    return (
        select(Message.candidate_id)
        .where(
            UNREAD, Message.created_at < func.now() - UNREAD_AFTER, ~asked, _live(Message.user_id)
        )
        .distinct()
    )


def _final_notes() -> Ids:
    return (
        select(Message.candidate_id)
        .where(
            APPROVED,
            or_(
                Message.key == outreach.CLOSING_KEY,
                Message.key.startswith(outreach.CONFIRM_PREFIX),
            ),
            _live(Message.user_id),
        )
        .distinct()
    )


def _raised() -> Ids:
    raised = (
        select(Activity.id)
        .where(
            Activity.search_id == Candidate.search_id,
            Activity.verb == "rules.changed",
            Activity.created_at > func.now() - RAISED_WITHIN,
            Activity.data["fields"].contains(["credits"]),
        )
        .exists()
    )
    drafted = select(Message.id).where(Message.candidate_id == Candidate.id).exists()
    return (
        select(Candidate.id)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Search.status == "running",
            Candidate.stage == "approved",
            Candidate.next_step["kind"].astext == "none",
            ~drafted,
            raised,
            _live(Candidate.user_id),
        )
    )


def _asked_for_more() -> Ids:
    return select(Search.id).where(
        Search.status == "running", work.has_pending_more(Search.id), _live(Search.user_id)
    )


def _wake_search(session: AsyncSession, search_id: uuid.UUID) -> None:
    signals.queue(session, signals.search_workflow(search_id), "pipeline_changed")


def _mailboxes() -> Ids:
    return select(Connection.id).where(
        Connection.provider == "gmail",
        Connection.status.in_(("ok", "failed")),
        _live(Connection.user_id),
    )


FINDERS: tuple[Finder, ...] = (
    (_searches, Search.id, signals.start_search),
    (_working, Candidate.id, signals.start_candidate),
    (_unread, Message.candidate_id, _reply_received),
    (_final_notes, Message.candidate_id, signals.start_candidate),
    (_raised, Candidate.id, signals.start_candidate),
    (_asked_for_more, Search.id, _wake_search),
    (_mailboxes, Connection.id, signals.start_mailbox),
)


async def reconcile(batch: int = BATCH) -> int:
    """Start and wake what's missing (see the module docstring). Returns how many starts and
    signals went out."""
    n = 0
    async with get_sessionmaker()() as session:
        for find, key, queue in FINDERS:
            after: uuid.UUID | None = None
            while True:
                query = find() if after is None else find().where(key > after)
                ids = list((await session.scalars(query.order_by(key).limit(batch))).all())
                # Ends the read before the calls to Temporal.
                await session.commit()
                for found in ids:
                    queue(session, found)
                n += len(await signals.deliver(session))
                if len(ids) < batch:
                    break
                after = ids[-1]
    return n


async def keep_reconciling(
    stop: asyncio.Event,
    every: timedelta = EVERY,
    *,
    sync: Callable[[], Awaitable[int]] | None = None,
) -> None:
    """Reconcile now and then every `every` until `stop` is set, setting the daily schedules
    with `sync` on each pass. A failed pass or sync is logged, and the next still runs."""
    while not stop.is_set():
        try:
            ended = await billing.end_lapsed_trials()
            if ended:
                log.info("%d trials ended without a plan", ended)
        except Exception:
            log.exception("ending lapsed trials failed")
        try:
            n = await reconcile()
            log.info("reconciled %d workflows", n)
        except Exception:
            log.exception("reconciling workflows failed")
        if sync is not None:
            try:
                scheduled = await sync()
                log.info("%d daily schedules set", scheduled)
            except Exception:
                log.exception("syncing the daily schedules failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), every.total_seconds())
