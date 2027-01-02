"""The candidate workflow's activities (`.docs/agent-runtime.md` section 2.2).

`look` reads everything the workflow decides on, in one go, so the workflow never keeps state
Postgres doesn't have. The rest act, each idempotent through a key: drafts are keyed
`step:{n}` and `answer:{reply id}`, decisions `(workflow_id, key)`, updates by their turn key,
and a send is two-phase (`app.sending`), so a retried send only looks for the email in Gmail's
Sent folder, and never sends it again.
"""

import logging
import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Text, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from temporalio.exceptions import ApplicationError

from app import decisions, outreach, replies, searches, sending, signals
from app.activities.common import email_recruiter, post, uid
from app.activity import GUARDED, record
from app.agents import guard, work
from app.agents.llm import llm_for
from app.agents.runtime import LLMError
from app.cards import person as person_card
from app.db import get_sessionmaker
from app.people import excluded
from app.settings import get_settings
from app.shapes import CardRef, HandoffPayload, effective_rules
from app.stage import MOVES, set_stage
from app.status import first_name
from app.tables import Activity, Candidate, Decision, Message, Person, Search, User
from app.workflows.shared import (
    CHECK_IN_AFTER,
    AskIn,
    CandidateView,
    LookIn,
    Pending,
    ReplyIn,
    SendIn,
    SendResult,
)

log = logging.getLogger("parley.activities")

CHECKED_IN = "candidate.checked_in"
CHECK_IN_INSTRUCTIONS = (
    "Earlier they said now wasn't a good time. This is the check-in they agreed to: keep it "
    "short, friendly and easy to say no to."
)


def check_in_time(not_now_at: datetime, tz: str) -> datetime:
    """`CHECK_IN_AFTER` after a "not now" reply, at the same wall-clock time in `tz`. A time the
    clocks skip that night is read as the later of its two readings."""
    zone = ZoneInfo(tz)
    local = not_now_at.astimezone(zone)
    naive = datetime.combine(local.date() + CHECK_IN_AFTER, local.time())
    readings = [naive.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)]
    real = [r for r in readings if r.astimezone(zone).replace(tzinfo=None) == naive]
    return min(real) if real else max(readings)


async def _found(
    session: AsyncSession, candidate_id: uuid.UUID
) -> tuple[Candidate, Person, Search, User] | None:
    row = (
        await session.execute(
            select(Candidate, Person, Search, User)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .join(User, User.id == Candidate.user_id)
            .where(Candidate.id == candidate_id)
        )
    ).first()
    return (row[0], row[1], row[2], row[3]) if row else None


async def _pending(session: AsyncSession, c: Candidate) -> Message | None:
    return await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == c.id,
            Message.direction == "out",
            Message.status.in_(("draft", "approved", "sending", "failed")),
        )
        .order_by(Message.created_at, Message.id)
        .limit(1)
    )


async def _final_note(session: AsyncSession, c: Candidate) -> Message | None:
    return await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == c.id,
            Message.direction == "out",
            Message.status == "approved",
            or_(
                Message.key == outreach.CLOSING_KEY,
                Message.key.startswith(outreach.CONFIRM_PREFIX),
            ),
        )
        .order_by(Message.created_at, Message.id)
        .limit(1)
    )


async def _stopped_at(session: AsyncSession, c: Candidate, step: Message) -> bool:
    """Whether the sequence stops at this step: it was cancelled since the person was last
    approved or picked up again. One cancelled before that (they were skipped and approved
    again, or an exclusion that stopped them was lifted) is written afresh."""
    if step.status != "cancelled":
        return False
    drafted = await session.scalar(
        select(func.max(Activity.created_at)).where(
            Activity.candidate_id == c.id,
            Activity.verb == "message.drafted",
            Activity.data["message_id"].astext == str(step.id),
        )
    )
    changed = await session.scalar(
        select(func.max(Activity.created_at)).where(
            Activity.candidate_id == c.id,
            Activity.verb == "message.cancelled",
            Activity.data["message_id"].astext == str(step.id),
            Activity.data["why"].astext == searches.STEP_GONE,
        )
    )
    if changed is not None and (drafted is None or changed >= drafted):
        # Cancelled because the sequence changed under it: the step now in its place is written.
        return False
    since = await session.scalar(
        select(func.max(Activity.created_at)).where(
            Activity.candidate_id == c.id,
            Activity.verb.in_(("candidate.approved", "candidate.restarted")),
        )
    )
    if since is None:
        return True
    return (drafted or step.created_at) >= since


async def closed_without_answer(session: AsyncSession, reply: Message) -> bool:
    d = await replies.reply_decision(session, reply)
    return d is not None and d.status == "resolved" and not (d.answer or {}).get("send")


@activity.defn(name="candidate.look")
async def look(inp: LookIn) -> CandidateView:
    async with get_sessionmaker()() as session:
        found = await _found(session, uid(inp.candidate_id))
        if found is None:
            return CandidateView(exists=False)
        c, p, s, u = found
        rules = effective_rules(u.rules, s.rules)
        sent = await outreach.sent_steps(session, c.id)
        info = outreach.step_info(rules.sequence, sent)
        first = await outreach.first_sent_at(session, c.id)
        last_sent = await session.scalar(
            select(func.max(Message.sent_at)).where(
                Message.candidate_id == c.id, Message.direction == "out", Message.status == "sent"
            )
        )
        next_due: datetime | None = None
        if info is not None and info.number > 0 and first is not None:
            next_due = first + outreach.sequence_day(info.day)
        pending = await _pending(session, c)
        if pending is None or pending.status != "sending":
            # A final note goes ahead of drafts the search's close left behind.
            pending = await _final_note(session, c) or pending
        discarded = False
        if pending is None and info is not None:
            step = await session.scalar(
                select(Message).where(
                    Message.candidate_id == c.id, Message.key == outreach.step_key(sent)
                )
            )
            discarded = step is not None and await _stopped_at(session, c, step)
        decision = await session.scalar(
            select(Decision)
            .where(
                Decision.candidate_id == c.id,
                Decision.status == "open",
                Decision.kind.in_(decisions.GATES),
            )
            .order_by(Decision.created_at.desc())
            .limit(1)
        )
        asked = exists().where(
            Decision.workflow_id == signals.candidate_workflow(c.id),
            Decision.key == func.concat("reply:", cast(Message.id, Text)),
        )
        # A reply Parley gave up reading is the recruiter's to read.
        given_up = exists().where(
            Activity.candidate_id == c.id,
            Activity.verb == replies.UNREADABLE,
            Activity.data["reply_id"].astext == cast(Message.id, Text),
        )
        unread = await session.scalar(
            select(Message.id)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "in",
                Message.intent.is_(None),
                ~asked,
                ~given_up,
            )
            .order_by(Message.created_at, Message.id)
            .limit(1)
        )
        latest_in = await session.scalar(
            select(Message)
            .where(Message.candidate_id == c.id, Message.direction == "in")
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(1)
        )
        not_now: Message | None = None
        # The check-in is the sequence's next step, so with every step gone there's none. A
        # not-now the recruiter closed with Not now gets none either.
        if (
            latest_in is not None
            and latest_in.intent == "not_now"
            and info is not None
            and not await closed_without_answer(session, latest_in)
        ):
            checked = await session.scalar(
                select(Activity.id).where(
                    Activity.candidate_id == c.id,
                    Activity.verb == CHECKED_IN,
                    Activity.data["reply_id"].astext == str(latest_in.id),
                )
            )
            not_now = None if checked else latest_in
        not_now_at = not_now.sent_at or not_now.created_at if not_now else None
        taken_over = await session.scalar(
            select(Decision.id)
            .where(
                Decision.candidate_id == c.id,
                Decision.kind == "reply",
                Decision.status == "resolved",
                Decision.answer["take_over"].astext == "true",
            )
            .limit(1)
        )
        return CandidateView(
            name=p.name,
            stage=c.stage,
            search_status=s.status,
            paused=u.paused_at is not None or s.status == "paused" or c.paused_at is not None,
            # An excluded person is done with like one on the never-contact list.
            do_not_contact=p.do_not_contact is not None or excluded(rules, p) is not None,
            taken_over=taken_over is not None,
            discarded=discarded,
            steps=len(rules.sequence),
            sent_steps=sent,
            next_label=info.label if info else "",
            next_due_at=next_due,
            last_sent_at=last_sent,
            pending=Pending(
                id=str(pending.id),
                key=pending.key or "",
                status=pending.status,
                channel=pending.channel,
                label=outreach.label_of(pending, rules.sequence),
                due_at=pending.due_at,
                needs_guard=await needs_guard(session, pending),
                final_note=outreach.is_final_note(pending),
            )
            if pending is not None
            else None,
            decision_id=str(decision.id) if decision else None,
            decision_kind=decision.kind if decision else None,
            decision_message_id=str(decision.message_id)
            if decision and decision.message_id
            else None,
            unread_reply_id=str(unread) if unread else None,
            not_now_reply_id=str(not_now.id) if not_now else None,
            not_now_at=not_now_at,
            check_in_at=check_in_time(not_now_at, rules.quiet_hours.tz) if not_now_at else None,
        )


GUARD_UNAVAILABLE = (
    "Parley couldn't check this message before sending it, so it's waiting for you to approve."
)


async def needs_guard(session: AsyncSession, m: Message) -> bool:
    """An approved email the recruiter never approved, whose text the Guard hasn't passed."""
    if m.status != "approved" or m.channel != "email" or outreach.is_final_note(m):
        return False
    approved_by_you = await session.scalar(
        select(Decision.id)
        .where(
            Decision.message_id == m.id,
            Decision.kind.in_(("message", "reply")),
            Decision.status == "resolved",
        )
        .limit(1)
    )
    if approved_by_you is not None:
        return False
    passed = await session.scalar(
        select(Activity.id)
        .where(
            Activity.candidate_id == m.candidate_id,
            Activity.verb == GUARDED,
            Activity.data["message_id"].astext == str(m.id),
            Activity.data["digest"].astext == guard.digest(m.subject, m.body),
        )
        .limit(1)
    )
    return passed is None


@activity.defn(name="candidate.guard")
async def guard_message(inp: AskIn) -> bool:
    """The Guard checks a message about to send without approval. A pass is recorded against
    the text it checked; a fail (or a model that can't be reached) puts the message back as a
    draft and asks a `message` decision with the reason in its payload. True when it passed."""
    async with get_sessionmaker()() as session:
        m = await session.get(Message, uid(inp.message_id))
        found = await _found(session, uid(inp.candidate_id))
        if m is None or found is None or not await needs_guard(session, m):
            return True
        c, p, s, u = found
        rules = effective_rules(u.rules, s.rules)
        last_in = await session.scalar(
            select(Message.body)
            .where(Message.candidate_id == c.id, Message.direction == "in")
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(1)
        )
        outbound = guard.Outbound(
            label=outreach.label_of(m, rules.sequence),
            channel=m.channel,
            subject=m.subject or "",
            body=m.body,
        )
        try:
            answer, usage = await guard.check(
                llm_for("calls"),
                message=outbound,
                brief=s.brief,
                rules=rules,
                last_inbound=last_in,
            )
            passed, reason, tokens = answer.passed, answer.reason, usage.total
        except (LLMError, ValueError) as e:
            log.warning("the Guard couldn't check message %s: %s", m.id, e)
            passed, reason, tokens = False, GUARD_UNAVAILABLE, 0
        digest = guard.digest(m.subject, m.body)
        await record(
            session,
            user_id=u.id,
            actor="parley",
            verb=GUARDED,
            search_id=s.id,
            candidate_id=c.id,
            data={
                "message_id": str(m.id),
                "digest": digest,
                "passed": passed,
                "reason": reason,
                "tokens": tokens,
                "name": p.name,
                "label": outbound.label,
            },
        )
        if not passed:
            m.status = "draft"
            await decisions.ask(
                session,
                user_id=u.id,
                kind="message",
                workflow_id=signals.candidate_workflow(c.id),
                key=f"{inp.key}:{digest}",
                search_id=s.id,
                candidate_id=c.id,
                message_id=m.id,
                payload={"guard": reason},
            )
        await session.commit()
        await signals.deliver(session)
        return passed


async def unwritten_check_in(session: AsyncSession, candidate_id: uuid.UUID) -> bool:
    """A check-in was recorded and nothing was written to the person since: `check_in` gave up
    after it moved them back to contacted and before the Writer drafted the step."""
    checked_at = await session.scalar(
        select(func.max(Activity.created_at)).where(
            Activity.candidate_id == candidate_id, Activity.verb == CHECKED_IN
        )
    )
    if checked_at is None:
        return False
    since = await session.scalar(
        select(Message.id)
        .where(
            Message.candidate_id == candidate_id,
            Message.direction == "out",
            Message.created_at > checked_at,
        )
        .limit(1)
    )
    return since is None


@activity.defn(name="candidate.write_step")
async def write_step(candidate_id: str) -> str | None:
    """The Writer drafts the next step, and the autonomy gate asks or approves it. A step that
    follows a check-in whose own draft failed is still written as that check-in."""
    async with get_sessionmaker()() as session:
        checking_in = await unwritten_check_in(session, uid(candidate_id))
    drafted = await work.write_step(
        uid(candidate_id),
        llm=llm_for("write"),
        instructions=CHECK_IN_INSTRUCTIONS if checking_in else "",
    )
    return str(drafted) if drafted else None


@activity.defn(name="candidate.read_reply")
async def read_reply(inp: ReplyIn) -> str | None:
    """Classify the reply and act on it. Returns what happened (`app.replies.apply_reading`)."""
    return await work.read_reply(uid(inp.reply_id), llm=llm_for("write"), quiet=inp.quiet)


@activity.defn(name="candidate.ask")
async def ask(inp: AskIn) -> str | None:
    """Ask the recruiter about a message nobody is deciding on (a draft held back, a send that
    failed, or a LinkedIn message, which only the recruiter sends): a `message` decision under
    `key`. None when there's nothing to ask about."""
    async with get_sessionmaker()() as session:
        m = await session.get(Message, uid(inp.message_id))
        c = await session.get(Candidate, uid(inp.candidate_id))
        if m is None or c is None:
            return None
        if m.status == "approved" and m.channel != "email":
            # Approved by older code that let a LinkedIn answer go alone: Parley can't send it.
            m.status = "draft"
        if m.status not in ("draft", "failed"):
            return None
        d = await decisions.ask(
            session,
            user_id=c.user_id,
            kind="message",
            workflow_id=signals.candidate_workflow(c.id),
            key=inp.key,
            search_id=c.search_id,
            candidate_id=c.id,
            message_id=m.id,
        )
        await session.commit()
        return str(d.id)


class Unconfirmed(ApplicationError):
    """Gmail may have taken the message: the retry looks for it in Sent, and never sends it
    again."""


def attempt_time(at: datetime) -> datetime:
    """When this attempt runs: `at` for the first, the retry's own time after that."""
    info = activity.info()
    return at if info.attempt <= 1 else max(at, info.current_attempt_scheduled_time)


@activity.defn(name="candidate.send")
async def send(inp: SendIn) -> SendResult:
    """The two-phase send with every check in `app.checks`. Raises (and is retried) only when
    Gmail may already have the message."""
    message_id = uid(inp.message_id)
    at = attempt_time(inp.at)
    async with get_sessionmaker()() as session:
        prepared = await sending.prepare(session, message_id, now=at, early=inp.early)
        await session.commit()
        if prepared.outcome == "gone":
            return SendResult(outcome="gone")
        if prepared.outcome != "ready":
            check = prepared.check
            return SendResult(
                outcome=prepared.outcome,
                retry_at=check.retry_at if check else None,
                reason=check.reason if check else "",
                check=check.name if check else "",
            )
        sent = await sending.deliver(
            session, message_id, now=at, fresh=prepared.fresh, stop=prepared.stop
        )
        await session.commit()
        await signals.deliver(session)
        if sent:
            return SendResult(outcome="sent")
        m = await session.get(Message, message_id)
        if m is None:
            return SendResult(outcome="gone")
        await session.refresh(m)
        if m.status == "sending":
            raise Unconfirmed("Gmail didn't confirm the send; looking for it in Sent.")
        if m.status == "approved":
            return SendResult(outcome="held", retry_at=m.due_at, reason="Gmail asked to wait.")
        return SendResult(outcome="cancelled" if m.status == "cancelled" else "failed")


@activity.defn(name="candidate.announce_handoff")
async def announce_handoff(candidate_id: str) -> None:
    """A hand-off: post it in the search's thread with the person card, and email the
    recruiter. Once per decision."""
    async with get_sessionmaker()() as session:
        found = await _found(session, uid(candidate_id))
        if found is None:
            return
        c, p, s, u = found
        d = await decisions.open_one(session, user_id=u.id, kind="handoff", candidate_id=c.id)
        if d is None:
            return
        payload = HandoffPayload.model_validate(d.payload or {})
        why = payload.why.strip()
        if payload.rule:
            body = f"{p.name} {payload.rule}, so Parley handed them to you."
            subject = f"{p.name} {payload.rule} ({s.title})"
        else:
            line = f"{p.name} is ready to talk to you, so Parley handed them over."
            body = f"{line} {why}." if why and not why.endswith(".") else f"{line} {why}".strip()
            subject = f"{p.name} is ready to talk ({s.title})"
        await post(
            session,
            user_id=u.id,
            search_id=s.id,
            body=body,
            cards=[CardRef(type="person", ref=person_card.ref_of(c))],
            key=f"handoff:{d.id}",
        )
        link = f"{get_settings().app_url.rstrip('/')}/needs"
        await email_recruiter(
            session,
            u,
            key=f"handoff:{d.id}",
            subject=subject,
            body=(
                f"{body}\n\nParley won't write to {first_name(p.name)} again. Reply to them "
                f"yourself, then mark the hand-off handled in Needs you:\n{link}\n"
            ),
        )
        await session.commit()


@activity.defn(name="candidate.check_in")
async def check_in(inp: ReplyIn) -> str | None:
    """The check-in a "not now" reply asked for: the conversation picks up with the next step
    of the sequence, written as a check-in. With no step left there's nothing to check in
    with, and nothing is recorded."""
    async with get_sessionmaker()() as session:
        found = await _found(session, uid(inp.candidate_id))
        if found is None:
            return None
        c, p, s, u = found
        sequence = effective_rules(u.rules, s.rules).sequence
        if outreach.step_info(sequence, await outreach.sent_steps(session, c.id)) is None:
            return None
        done = await session.scalar(
            select(Activity.id).where(
                Activity.candidate_id == c.id,
                Activity.verb == CHECKED_IN,
                Activity.data["reply_id"].astext == inp.reply_id,
            )
        )
        if done is None:
            await record(
                session,
                user_id=u.id,
                actor="parley",
                verb=CHECKED_IN,
                search_id=c.search_id,
                candidate_id=c.id,
                data={"reply_id": inp.reply_id, "name": p.name},
            )
            if c.stage == "replied" and "contacted" in MOVES[c.stage]:
                await set_stage(
                    session, c, "contacted", actor="parley", why="Checking in", name=p.name
                )
            await session.commit()
    drafted = await work.write_step(
        uid(inp.candidate_id), llm=llm_for("write"), instructions=CHECK_IN_INSTRUCTIONS
    )
    return str(drafted) if drafted else None
