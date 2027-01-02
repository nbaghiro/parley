"""What the workflows and their activities pass each other (`.docs/agent-runtime.md` section 2).

Plain Pydantic models, so the workflow sandbox can import them and Temporal's Pydantic data
converter can carry them. Nothing here touches the database.

Times an activity returns (a follow-up's day, the end of quiet hours) are absolute and already
on the product's clock, so a workflow waits `at - now`. Durations a workflow owns (the grace
period, a mailbox poll, the gap between sourcing rounds) are scaled by `Timing.scale`, the
`TIME_SCALE` setting.
"""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from app.checks import CheckName
from app.shapes import Channel, DecisionKind, NextStep
from app.tables import SearchStatus, Stage

# How long a workflow waiting on the recruiter goes before it looks at Postgres again, in case a
# signal was lost. Nothing acts on this timeout: the workflow only re-reads.
RECHECK = timedelta(hours=6)
MIN_RECHECK = timedelta(seconds=20)
# How long Parley waits for a reply after the last step of the sequence before it stops waiting.
REPLY_WINDOW = timedelta(days=7)
# When a "not now" reply asks to be contacted again.
CHECK_IN_AFTER = timedelta(days=90)
# Loop iterations before a long-lived workflow continues as new.
MAX_ITERATIONS = 200


class Timing(BaseModel):
    scale: float = 1.0
    grace_seconds: float = 120.0
    mail_poll_seconds: float = 120.0
    source_every_hours: float = 24.0

    def of(self, duration: timedelta) -> timedelta:
        return duration / self.scale

    @property
    def grace(self) -> timedelta:
        return self.of(timedelta(seconds=self.grace_seconds))

    @property
    def recheck(self) -> timedelta:
        """How long a waiting workflow goes before it re-reads Postgres in case a signal was
        lost. Under TIME_SCALE it's floored, so hundreds of waiting workflows in an end-to-end
        run don't each wake every second and a half."""
        return max(self.of(RECHECK), MIN_RECHECK)

    @property
    def mail_poll(self) -> timedelta:
        return self.of(timedelta(seconds=self.mail_poll_seconds))

    @property
    def source_every(self) -> timedelta:
        return self.of(timedelta(hours=self.source_every_hours))


class CandidateInput(BaseModel):
    candidate_id: str
    timing: Timing = Field(default_factory=Timing)
    # Carried across continue-as-new: decisions asked so far (each gets its own key) and
    # drafts that came back empty in a row.
    asks: int = 0
    empty_drafts: int = 0
    # Signals that carry meaning: Send now was pressed, and the limits changed for the send
    # they held (`held_id`).
    send_now: bool = False
    retry_send: bool = False
    held_id: str | None = None
    # The approved email the workflow is sending (`approved_id`) and when it first saw it
    # approved: its grace period runs from then, so one held for a later time goes at that time.
    approved_id: str | None = None
    approved_seen: datetime | None = None


class SearchInput(BaseModel):
    search_id: str
    timing: Timing = Field(default_factory=Timing)
    round: int = 0
    next_round_at: datetime | None = None
    # Signals that arrived and haven't been acted on yet.
    rescore: bool = False
    find_more: bool = False
    # The stored Find more (`SearchView.more_asked`) the workflow last acted on.
    more_seen: str | None = None


class MailboxInput(BaseModel):
    connection_id: str
    timing: Timing = Field(default_factory=Timing)
    history_id: str | None = None
    # The address `history_id` belongs to; None until a sync has said.
    mailbox: str | None = None
    set_aside: list[str] = Field(default_factory=list)


class DayInput(BaseModel):
    user_id: str
    timing: Timing = Field(default_factory=Timing)


class Pending(BaseModel):
    """An outbound message that hasn't gone: a sequence step or an answer."""

    id: str
    key: str
    status: Literal["draft", "approved", "sending", "failed"]
    channel: Channel
    label: str
    due_at: datetime | None = None
    # Approved without the recruiter approving it (the autonomy gate, or an answer sent alone)
    # and not yet passed by the Guard as it stands.
    needs_guard: bool = False
    # A fixed note that goes after Parley stopped working with the person: the confirmation
    # of an opt-out, or the closing note after the search closed.
    final_note: bool = False


class CandidateView(BaseModel):
    exists: bool = True
    name: str = ""
    stage: Stage = "new"
    search_status: SearchStatus = "running"
    paused: bool = False
    do_not_contact: bool = False
    taken_over: bool = False
    # The recruiter discarded the step that's next, so the sequence stops here.
    discarded: bool = False
    # The sequence: how many steps it has, how many have gone, and when the next one is due
    # (None before the intro, which is due at once).
    steps: int = 0
    sent_steps: int = 0
    next_label: str = ""
    next_due_at: datetime | None = None
    last_sent_at: datetime | None = None
    pending: Pending | None = None
    # An open message, reply or hand-off decision on this candidate.
    decision_id: str | None = None
    decision_kind: DecisionKind | None = None
    decision_message_id: str | None = None
    # A reply nobody has read yet.
    unread_reply_id: str | None = None
    # A "not now" reply whose check-in hasn't happened, when it arrived, and when the check-in
    # is due: `CHECK_IN_AFTER` later at the same wall-clock time in the recruiter's zone.
    not_now_reply_id: str | None = None
    not_now_at: datetime | None = None
    check_in_at: datetime | None = None


class SendResult(BaseModel):
    outcome: Literal["sent", "held", "cancelled", "failed", "gone"]
    retry_at: datetime | None = None
    reason: str = ""
    # The send check that held or stopped it, if one did.
    check: CheckName | Literal[""] = ""


class LookIn(BaseModel):
    candidate_id: str
    at: datetime


class SendIn(BaseModel):
    message_id: str
    at: datetime
    # Send now: skip the wait for the step's day (the mailbox's limits still apply).
    early: bool = False


class AskIn(BaseModel):
    candidate_id: str
    message_id: str
    key: str


class NextStepIn(BaseModel):
    candidate_id: str
    next_step: NextStep | None


class ReplyIn(BaseModel):
    candidate_id: str
    reply_id: str
    # Parley stopped working with the person: only an opt-out or a decline is acted on.
    quiet: bool = False


class SearchView(BaseModel):
    exists: bool = True
    status: SearchStatus = "running"
    # The recruiter paused everything.
    paused: bool = False
    # People in outreach or awaiting approval, against the target.
    active: int = 0
    target: int = 20
    # People at the line not yet proposed: kept back at the target, or left after a lost rescore.
    waiting: int = 0
    # When the recruiter asked for more people, while that ask is still to be answered
    # (`app.agents.work.pending_more`), so a Find more whose signal was lost still runs.
    more_asked: str | None = None


class SourceIn(BaseModel):
    search_id: str
    round: int


class SyncIn(BaseModel):
    connection_id: str
    since: str | None = None
    mailbox: str | None = None
    skip: list[str] = Field(default_factory=list)


class SyncOut(BaseModel):
    state: Literal["ok", "failed", "gone"]
    history_id: str | None = None
    mailbox: str | None = None
    set_aside: list[str] = Field(default_factory=list)


class DayIn(BaseModel):
    user_id: str
    at: datetime


def until(now: datetime, at: datetime | None) -> timedelta:
    """How long from `now` to `at`, never negative."""
    if at is None:
        return timedelta(0)
    return max(at - now, timedelta(0))
