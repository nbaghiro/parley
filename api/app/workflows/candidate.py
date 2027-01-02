"""`CandidateWorkflow` (`candidate:{id}`): one person's sequence in one search, from approval to
a final stage (`.docs/agent-runtime.md` section 2.2).

Each turn of the loop reads the candidate from Postgres (`candidate.look`) and does the one
thing that's next:

- a reply nobody has read is read (classified, answered or handed over);
- while paused, or while a decision is open, it waits;
- an approved message nobody approved by hand (the autonomy gate, an answer sent alone) is
  read by the Guard first, and a fail becomes a `message` decision;
- an approved message waits for its time, then a grace period Cancel can stop, then sends;
  a draft or a failed send that nobody is deciding on becomes a `message` decision;
- otherwise the next step is drafted once its day comes, and the autonomy gate approves it or
  asks the recruiter;
- a "not now" reply gets its check-in, and after the last step Parley waits a week for a reply.

Every signal only wakes the loop: the workflow re-reads Postgres, so a duplicate or late
signal finds nothing new. `send_now` is the exception that carries meaning: it skips the wait
for the next send and its grace period (a check-in it brings forward included), and it's
dropped once nothing is left to send early. `rules_changed` (the daily limit or quiet hours
changed, or Gmail was connected again) and `resume` also do, for a send held by the limits,
Gmail or a pause, while it stays approved: it's tried again straight away, since its grace
period ran before it was held. Text edited since then gets a fresh grace period first. The
grace period runs from when the workflow first sees the email approved, and a pause doesn't
stop it, so an email approved while paused goes as soon as Resume is pressed once its grace
period is up. Both flags live in the input, so they survive continue-as-new. What the workflow
waits for is mirrored into `candidate.next_step`. A finished workflow is started again by the
next reply (`app.temporal`), so a person who writes back weeks later is still read.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError

from app.workflows.base import AFTER_FAILURE, AGENT, AGENT_RETRY, QUICK, QUICK_RETRY, Woken

with workflow.unsafe.imports_passed_through():
    from app.activities import candidate as acts
    from app.activities import common
    from app.shapes import NextStep
    from app.status import first_name
    from app.workflows.shared import (
        CHECK_IN_AFTER,
        MAX_ITERATIONS,
        REPLY_WINDOW,
        AskIn,
        CandidateInput,
        CandidateView,
        LookIn,
        NextStepIn,
        ReplyIn,
        SendIn,
        until,
    )

FINAL_STAGES = ("new", "skipped", "declined", "bounced", "handed_off")
DRAFTABLE = ("approved", "contacted")
# Drafts that came back empty in a row before Parley stops trying for this person.
EMPTY_DRAFTS = 3


@workflow.defn(name="CandidateWorkflow")
class CandidateWorkflow(Woken):
    def __init__(self) -> None:
        super().__init__()
        self._input = CandidateInput(candidate_id="")

    @workflow.signal(name="decided")
    def decided(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="edit")
    def edit(self, args: object = None) -> None:
        # Changed text gets a fresh grace period.
        self._input.approved_id = None
        self._signal()

    @workflow.signal(name="send_now")
    def send_now(self, args: object = None) -> None:
        self._input.send_now = True
        self._signal()

    @workflow.signal(name="cancel")
    def cancel(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="take_over")
    def take_over(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="stop")
    def stop(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="reply_received")
    def reply_received(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="pause")
    def pause(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="resume")
    def resume(self, args: object = None) -> None:
        # A send a pause held had its grace period before it was held: it goes at once.
        if self._input.held_id is not None and workflow.patched("candidate-resume-sends-held"):
            self._input.retry_send = True
        self._signal()

    @workflow.signal(name="rules_changed")
    def rules_changed(self, args: object = None) -> None:
        # A send held for quiet hours, the daily limit or Gmail is tried again now instead of at
        # the time it was held until. Nothing else skips a grace period.
        if self._input.held_id is not None:
            self._input.retry_send = True
        self._signal()

    @workflow.run
    async def run(self, inp: CandidateInput) -> None:
        # A signal that started the workflow arrives before this runs.
        inp.send_now = inp.send_now or self._input.send_now
        self._input = inp
        for _ in range(MAX_ITERATIONS):
            try:
                if await self._turn():
                    return
            except ActivityError as e:
                workflow.logger.error("candidate %s: %s", inp.candidate_id, e.cause or e)
                await self._wait(self._input.timing.of(AFTER_FAILURE))
            if workflow.info().is_continue_as_new_suggested():
                break
        workflow.continue_as_new(self._input)

    async def _recheck(self) -> None:
        await self._wait(self._input.timing.recheck)

    async def _show(self, step: NextStep | None) -> None:
        await workflow.execute_activity(
            common.set_next_step,
            NextStepIn(candidate_id=self._input.candidate_id, next_step=step),
            start_to_close_timeout=QUICK,
            retry_policy=QUICK_RETRY,
        )

    async def _turn(self) -> bool:
        """Do the next thing. True when the workflow is finished."""
        cid = self._input.candidate_id
        timing = self._input.timing
        now = workflow.now()
        v: CandidateView = await workflow.execute_activity(
            acts.look,
            LookIn(candidate_id=cid, at=now),
            start_to_close_timeout=QUICK,
            retry_policy=QUICK_RETRY,
        )
        if not v.exists:
            return True
        held = self._input.held_id
        if (
            held is not None
            and (v.pending is None or v.pending.id != held or v.pending.status != "approved")
            and workflow.patched("candidate-forget-hold-when-unapproved")
        ):
            # The held send was cancelled, edited back to a draft or has gone: approved again
            # later, it waits for its time and grace period like any other.
            self._input.held_id = None
        if v.pending is None or v.pending.status != "approved":
            self._input.approved_id = None
        first = first_name(v.name)
        if v.pending is not None and v.pending.status == "sending":
            # An attempt Gmail never confirmed: settle it before anything else, even when the
            # person has since opted out or the search closed (then it's only looked for).
            await workflow.execute_activity(
                acts.send,
                SendIn(message_id=v.pending.id, at=now),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            return False
        finished = (
            v.stage in FINAL_STAGES
            or v.search_status == "closed"
            or v.do_not_contact
            or v.taken_over
        )
        if finished and v.unread_reply_id is not None:
            # Parley is done with them, but an opt-out or a decline still counts everywhere.
            await workflow.execute_activity(
                acts.read_reply,
                ReplyIn(candidate_id=cid, reply_id=v.unread_reply_id, quiet=True),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            return False
        p = v.pending
        if finished and p is not None and p.final_note and p.status == "approved":
            # An opt-out confirmation or a closing note: fixed text, sent at once (the limits
            # still apply).
            result = await workflow.execute_activity(
                acts.send,
                SendIn(message_id=p.id, at=now, early=True),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            if result.outcome == "held":
                await self._wait(until(now, result.retry_at) if result.retry_at else timing.recheck)
            return False
        if finished:
            await self._show(NextStep(kind="none") if v.stage != "new" else None)
            return True

        if v.unread_reply_id is not None:
            # A reply changes the conversation: an earlier Send now no longer applies.
            self._input.send_now = False
            outcome = await workflow.execute_activity(
                acts.read_reply,
                ReplyIn(candidate_id=cid, reply_id=v.unread_reply_id),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            if outcome == "handed_off":
                await workflow.execute_activity(
                    acts.announce_handoff,
                    cid,
                    start_to_close_timeout=QUICK,
                    retry_policy=QUICK_RETRY,
                )
            return False

        if v.paused:
            self._input.send_now = False
            p = v.pending
            if (
                p is not None
                and p.status == "approved"
                and self._input.approved_id != p.id
                and workflow.patched("candidate-grace-counts-while-paused")
            ):
                # The grace period runs while paused too, so Resume after it sends at once.
                self._input.approved_id, self._input.approved_seen = p.id, workflow.now()
            await self._show(NextStep(kind="none", label="Paused"))
            await self._recheck()
            return False

        if v.decision_id is not None:
            if workflow.patched("candidate-send-now-ends-at-a-decision"):
                # Send now got as far as the recruiter: what they approve later gets its grace
                # period like any approved email.
                self._input.send_now = False
            await self._show(
                NextStep(
                    kind="wait_you",
                    label="Handed to you" if v.decision_kind == "handoff" else "Waiting for you",
                    decision_id=v.decision_id,
                    message_id=v.decision_message_id,
                )
            )
            await self._recheck()
            return False

        if v.pending is not None:
            return await self._pending(v)

        if v.discarded:
            await self._show(NextStep(kind="none"))
            return True

        if v.stage in DRAFTABLE and v.sent_steps < v.steps:
            due = v.next_due_at
            if due is not None and now < due and not self._input.send_now:
                await self._show(
                    NextStep(kind="wait_reply", label=f"{v.next_label} to {first}", at=due)
                )
                await self._wait(until(now, due))
                return False
            drafted = await workflow.execute_activity(
                acts.write_step, cid, start_to_close_timeout=AGENT, retry_policy=AGENT_RETRY
            )
            if drafted is not None:
                self._input.empty_drafts = 0
                return False
            self._input.empty_drafts += 1
            if self._input.empty_drafts >= EMPTY_DRAFTS:
                await self._show(NextStep(kind="none", label=f"Parley couldn't write to {first}"))
                return True
            await self._wait(timing.of(AFTER_FAILURE))
            return False

        if v.not_now_reply_id is not None and v.not_now_at is not None:
            after = timing.of(CHECK_IN_AFTER)
            if v.check_in_at is not None and workflow.patched("candidate-check-in-local-time"):
                # The same wall-clock time in the recruiter's zone, across a clock change.
                after = timing.of(v.check_in_at - v.not_now_at)
            at = v.not_now_at + after
            if now < at and not self._input.send_now:
                await self._show(NextStep(kind="check_in", label=f"Check in with {first}", at=at))
                await self._wait(until(now, at))
                return False
            if not (self._input.send_now and workflow.patched("candidate-send-now-checks-in")):
                # Send now carries on to the check-in it drafts, so that goes at once too.
                self._input.send_now = False
            await workflow.execute_activity(
                acts.check_in,
                ReplyIn(candidate_id=cid, reply_id=v.not_now_reply_id),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            return False

        # Nothing is left to send early.
        self._input.send_now = False
        if v.stage == "contacted" and v.last_sent_at is not None:
            at = v.last_sent_at + timing.of(REPLY_WINDOW)
            if now < at:
                await self._show(
                    NextStep(kind="wait_reply", label=f"Waiting for {first} to reply", at=at)
                )
                await self._wait(until(now, at))
                return False

        await self._show(NextStep(kind="none"))
        return True

    async def _pending(self, v: CandidateView) -> bool:
        """An outbound message that hasn't gone."""
        assert v.pending is not None
        p = v.pending
        cid = self._input.candidate_id
        timing = self._input.timing
        first = first_name(v.name)
        if p.status in ("draft", "failed") or p.channel != "email":
            # Nobody is deciding on it (it was held back, or the send failed): ask.
            self._input.asks += 1
            asked = await workflow.execute_activity(
                acts.ask,
                AskIn(candidate_id=cid, message_id=p.id, key=f"message:{p.key}:{self._input.asks}"),
                start_to_close_timeout=QUICK,
                retry_policy=QUICK_RETRY,
            )
            if asked is None and workflow.patched("candidate-wait-when-nothing-asked"):
                # The message changed under the ask. Look again after a signal or the re-read,
                # not at once: a message the ask can't settle would otherwise loop.
                await self._recheck()
            return False

        if p.needs_guard:
            # Nobody approved this text: the Guard reads it first. A fail becomes a decision,
            # which the next turn waits on.
            await workflow.execute_activity(
                acts.guard_message,
                AskIn(candidate_id=cid, message_id=p.id, key=f"message:{p.key}:guard"),
                start_to_close_timeout=AGENT,
                retry_policy=AGENT_RETRY,
            )
            return False

        label = f"{p.label} to {first}"
        step = p.key.startswith("step:")
        early = self._input.send_now
        retry = self._input.retry_send and self._input.held_id == p.id
        self._input.retry_send = False
        if not early:
            now = workflow.now()
            if self._input.approved_id != p.id or self._input.approved_seen is None:
                self._input.approved_id, self._input.approved_seen = p.id, now
            if p.due_at is not None and now < p.due_at and not retry:
                await self._show(
                    NextStep(
                        kind="send", label=label, at=p.due_at, message_id=p.id, until_reply=step
                    )
                )
                await self._wait(until(now, p.due_at))
                return False
            # The grace period runs from the approval, so an email held for a later time (its
            # day, quiet hours) goes at that time. A held send had its grace period already.
            grace = timing.grace
            if workflow.patched("candidate-grace-from-approval"):
                grace = until(now, self._input.approved_seen + timing.grace)
            if grace > timedelta(0) and (
                not retry or workflow.patched("candidate-edit-while-held-gets-grace")
            ):
                await self._show(
                    NextStep(
                        kind="send",
                        label=label,
                        at=now + grace,
                        message_id=p.id,
                        until_reply=step,
                    )
                )
                if await self._wait(grace):
                    # Cancelled, edited or stopped: look again before anything goes.
                    return False
        self._input.send_now = False
        self._input.held_id = None
        result = await workflow.execute_activity(
            acts.send,
            SendIn(message_id=p.id, at=workflow.now(), early=early),
            start_to_close_timeout=AGENT,
            retry_policy=AGENT_RETRY,
        )
        if result.outcome == "held":
            at = result.retry_at
            if at is None:
                await self._recheck()
                return False
            self._input.held_id = p.id
            if result.check == "paused":
                # Resuming sends it at once; the time is only when Parley looks again.
                await self._show(NextStep(kind="none", label="Paused"))
            else:
                await self._show(
                    NextStep(kind="send", label=label, at=at, message_id=p.id, until_reply=step)
                )
            await self._wait(until(workflow.now(), at))
        return False
