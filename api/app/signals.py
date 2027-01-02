"""Telling workflows what changed, after the change is committed (`.docs/agent-runtime.md`).

The API and the domain code change Postgres first. A workflow that should act on the change is
told afterwards: `queue(...)` records a signal (or a start) on the session, and once the
transaction commits `deliver(...)` hands them to the workflow client. A signal for a
transaction that rolled back is never sent. Workflows re-read the rows they're about, so a
signal delivered twice finds nothing new.

Workflow ids are derived from row ids, so no column stores them.

A third kind, `schedule`, sets the recruiter's daily schedule (the `DayWorkflow` at `brief_at`
in their time zone) after their rules change. `terminate` and `unschedule` end a workflow and
remove a schedule, when a recruiter deletes their account.

The client is pluggable: `RecordingClient` (the default) keeps what it was sent, which tests
read; the API and the worker install `app.temporal.TemporalClient` with `use_client(...)`.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("parley.signals")

Kind = Literal["signal", "start", "schedule", "terminate", "unschedule"]
WorkflowType = Literal["SearchWorkflow", "CandidateWorkflow", "MailboxWorkflow"]
Args = dict[str, str | list[str]]


def search_workflow(search_id: uuid.UUID) -> str:
    return f"search:{search_id}"


def candidate_workflow(candidate_id: uuid.UUID) -> str:
    return f"candidate:{candidate_id}"


def day_workflow(user_id: uuid.UUID) -> str:
    return f"user:{user_id}:day"


def mailbox_workflow(connection_id: uuid.UUID) -> str:
    return f"mailbox:{connection_id}"


@dataclass(frozen=True)
class Signal:
    kind: Kind
    workflow_id: str
    # The signal's name, or the workflow type for a start.
    name: str
    args: Args = field(default_factory=dict)


class WorkflowClient(Protocol):
    async def send(self, signal: Signal) -> None: ...


@runtime_checkable
class BatchClient(WorkflowClient, Protocol):
    """A client that takes everything a transaction queued at once, and logs its own failures
    (`app.temporal.Bounded`)."""

    async def send_all(self, batch: Sequence[Signal]) -> None: ...


class RecordingClient:
    """Keeps every signal it's given, in order."""

    def __init__(self) -> None:
        self.sent: list[Signal] = []

    async def send(self, signal: Signal) -> None:
        self.sent.append(signal)

    def named(self, name: str) -> list[Signal]:
        return [s for s in self.sent if s.name == name]


_client: WorkflowClient = RecordingClient()


def client() -> WorkflowClient:
    return _client


def use_client(new: WorkflowClient) -> None:
    global _client
    _client = new


def _pending(session: AsyncSession) -> list[Signal]:
    found: list[Signal] = session.info.setdefault("signals", [])
    return found


def queue(
    session: AsyncSession,
    workflow_id: str,
    name: str,
    args: Args | None = None,
    *,
    kind: Kind = "signal",
) -> None:
    signal = Signal(kind, workflow_id, name, args or {})
    pending = _pending(session)
    if signal not in pending:
        pending.append(signal)


def _start(
    session: AsyncSession, workflow_type: WorkflowType, workflow_id: str, args: Args
) -> None:
    queue(session, workflow_id, workflow_type, args, kind="start")


def start_search(session: AsyncSession, search_id: uuid.UUID) -> None:
    _start(session, "SearchWorkflow", search_workflow(search_id), {"search_id": str(search_id)})


def start_candidate(session: AsyncSession, candidate_id: uuid.UUID) -> None:
    _start(
        session,
        "CandidateWorkflow",
        candidate_workflow(candidate_id),
        {"candidate_id": str(candidate_id)},
    )


def start_mailbox(session: AsyncSession, connection_id: uuid.UUID) -> None:
    _start(
        session,
        "MailboxWorkflow",
        mailbox_workflow(connection_id),
        {"connection_id": str(connection_id)},
    )


def terminate(session: AsyncSession, workflow_id: str, why: str) -> None:
    queue(session, workflow_id, "terminate", {"why": why}, kind="terminate")


def unschedule_day(session: AsyncSession, user_id: uuid.UUID) -> None:
    queue(session, day_workflow(user_id), "unschedule", kind="unschedule")


def schedule_day(session: AsyncSession, user_id: uuid.UUID, brief_at: str, tz: str) -> None:
    """Set the recruiter's daily schedule once the transaction commits."""
    queue(
        session,
        day_workflow(user_id),
        "DayWorkflow",
        {"user_id": str(user_id), "brief_at": brief_at, "tz": tz},
        kind="schedule",
    )


def discard(session: AsyncSession) -> None:
    """Forget what was queued (the transaction rolled back)."""
    session.info.pop("signals", None)


async def deliver(session: AsyncSession) -> list[Signal]:
    """Send what was queued on `session`. Call after the commit. A failure is logged and the
    rest still go: workflows re-read Postgres on their next wake-up."""
    pending = session.info.pop("signals", [])
    if isinstance(_client, BatchClient):
        await _client.send_all(pending)
        return list(pending)
    for signal in pending:
        try:
            await _client.send(signal)
        except Exception:
            log.exception("signal %s to %s failed", signal.name, signal.workflow_id)
    return list(pending)
