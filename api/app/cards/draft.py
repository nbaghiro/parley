"""The `draft` card: one outbound message to a person, before and after it goes.

Ref: `message:<id>`. Data: the candidate (id, name, fit, LinkedIn, email status), the channel,
the step it is ("Intro", "Follow-up", "Answer"), the Gmail address it sends from and where it
goes, the subject and body, its status and `due_at`, and `problem`: why it couldn't go as things
stand, empty when nothing is in the way.

Actions:

- `approve` (email): the message is approved and its `message` decision resolved, which lets
  the candidate's workflow send it after the send checks. Refused, with the reason, when a
  check that doesn't depend on the time would fail. A failed message can be approved again.
- `edit {subject?, body?}`: replace the text of a message that hasn't gone. Edits are saved on
  the message itself, and the workflow re-reads it.
- `discard`: the message is cancelled and its decision, if any, resolved without approval; the
  candidate's workflow is told either way, so an approved message waiting to go stops.
  Discarding the intro also skips the person (`candidates.decide`), so their place in the
  pipeline is free for someone else; Undo on the person brings them back. Discarding a later
  step or an answer leaves the person where they are, and their sequence stops there.
- `cancel`: an approved email waiting to send (its time, or the grace period) goes back to a
  draft, with a `message` decision, so nothing goes until it's approved again.
- `copy_open` (LinkedIn): checks the note or InMail can go; the web app copies it and opens the
  profile. An InMail's subject and message are copied one at a time.
- `mark_sent` (LinkedIn): the recruiter sent it themselves. It becomes `sent` and the candidate
  moves to `contacted`.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, checks, decisions, drafts, outreach, sending, signals
from app.activity import record
from app.cards.base import Args, CardData, Ref, key_of, ref_uuid, text_arg
from app.checks import Context
from app.outreach import AddressState
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.replies import check_text
from app.sending import context, mark_sent
from app.shapes import By, Channel, NextStep
from app.tables import Activity, Message, User

TYPE = "draft"

DraftStatus = Literal["draft", "approved", "sending", "sent", "failed", "cancelled"]


class DraftCandidate(BaseModel):
    id: str
    name: str
    fit: int | None
    linkedin: str | None
    email_status: AddressState


class DraftCard(CardData):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True, populate_by_name=True
    )

    type: Literal["draft"] = "draft"
    message_id: str
    search_id: str
    candidate: DraftCandidate
    channel: Channel
    # A LinkedIn InMail, with a subject, rather than a connection note.
    inmail: bool
    # The step's label ("Intro", "Follow-up", "Answer") and its place (0 is the intro).
    step: str
    step_number: int
    # The Gmail address an email goes from; null for LinkedIn or while Gmail isn't connected.
    from_: str | None = Field(alias="from")
    # The email address or LinkedIn profile it goes to.
    to: str | None
    subject: str
    body: str
    status: DraftStatus
    author: By | None
    due_at: datetime | None
    sent_at: datetime | None
    # Why it can't go as things stand, or why it didn't send; empty when nothing's wrong.
    problem: str
    # What an approved email is waiting on: `quiet_hours`, `daily_limit`, `gmail`, `schedule`,
    # `paused`, and the send check's reason, worded for the recruiter. Null when it isn't held.
    held: checks.CheckName | None
    held_reason: str | None
    decision_id: str | None
    # Why the Guard held this message back for the recruiter; null when it didn't.
    guard: str | None
    created_at: datetime
    can_approve: bool
    can_edit: bool
    can_discard: bool
    # Discarding this message also skips the person: it's the intro to someone approved.
    discard_skips: bool
    can_copy_open: bool
    can_mark_sent: bool
    # Approved and not gone yet (its day, or the grace period): `cancel` stops it.
    can_cancel: bool


def ref_of(message: Message | uuid.UUID) -> str:
    return f"message:{message.id if isinstance(message, Message) else message}"


async def owned(session: AsyncSession, user: User, message_id: uuid.UUID) -> Context:
    m = await session.scalar(
        select(Message).where(
            Message.id == message_id, Message.user_id == user.id, Message.direction == "out"
        )
    )
    ctx = await context(session, m) if m is not None else None
    if ctx is None:
        raise CardNotFound
    return ctx


async def failure_reason(session: AsyncSession, m: Message) -> str:
    row = await session.scalar(
        select(Activity)
        .where(
            Activity.user_id == m.user_id,
            Activity.candidate_id == m.candidate_id,
            Activity.verb == "message.failed",
            Activity.data["message_id"].astext == str(m.id),
        )
        .order_by(Activity.created_at.desc())
        .limit(1)
    )
    return str(row.data.get("reason") or "") if row else ""


async def held_by(session: AsyncSession, ctx: Context) -> checks.Check | None:
    if ctx.message.status != "approved" or ctx.message.channel != "email":
        return None
    check, _ = await checks.send_checks(session, ctx, datetime.now(UTC))
    return check if check is not None and check.defers else None


async def card(session: AsyncSession, ctx: Context) -> DraftCard:
    m, c, p, s = ctx.message, ctx.candidate, ctx.person, ctx.search
    rules = ctx.rules
    number = outreach.step_number(m.key)
    label = outreach.label_of(m, rules.sequence)
    email = m.channel == "email"
    connection = await checks.gmail_connection(session, ctx.user.id) if email else None
    standing = ""
    if m.status in ("draft", "approved", "failed"):
        standing = await checks.problem(session, ctx)
    problem = standing
    held = await held_by(session, ctx)
    if m.status in ("failed", "cancelled"):
        reason = await failure_reason(session, m)
        problem = reason or standing
    decision = await decisions.open_one(
        session, user_id=ctx.user.id, kind="message", message_id=m.id
    )
    closed = s.status == "closed"
    open_ = m.status in ("draft", "failed") and not closed
    pending = (open_ or m.status == "approved") and not closed
    ref = ref_of(m)
    return DraftCard(
        key=key_of(TYPE, ref),
        ref=ref,
        message_id=str(m.id),
        search_id=str(s.id),
        candidate=DraftCandidate(
            id=str(c.id),
            name=p.name,
            fit=c.fit,
            linkedin=p.linkedin,
            email_status=outreach.email_status(ctx.address),
        ),
        channel=m.channel,
        inmail=outreach.is_inmail(m),
        step=label,
        step_number=number if number is not None else 0,
        from_=connection.handle if connection else None,
        to=(ctx.address.email if ctx.address else None) if email else p.linkedin,
        subject=m.subject or "",
        body=m.body,
        status=m.status,
        author=m.author,
        due_at=m.due_at,
        sent_at=m.sent_at,
        problem=problem,
        held=held.name if held else None,
        held_reason=held.reason if held else None,
        decision_id=str(decision.id) if decision else None,
        guard=str(decision.payload.get("guard") or "") or None if decision else None,
        created_at=m.created_at,
        can_approve=email and open_ and not standing,
        can_edit=pending if email else open_,
        can_discard=pending if email else open_,
        discard_skips=number == 0 and c.stage == "approved",
        can_copy_open=(not email) and open_ and bool(p.linkedin) and not standing,
        can_mark_sent=(not email) and open_,
        can_cancel=email and m.status == "approved" and not closed,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> DraftCard:
    return await card(session, await owned(session, user, ref_uuid(ref, "message")))


async def _get(session: AsyncSession, user: User, ref: Ref) -> Context:
    ctx = await owned(session, user, ref_uuid(ref, "message"))
    # Hold the row, so it can't be sent while it's being changed.
    await session.refresh(ctx.message, with_for_update=True)
    return ctx


async def _resolve(session: AsyncSession, user: User, m: Message, approve: bool) -> None:
    d = await decisions.open_one(session, user_id=user.id, kind="message", message_id=m.id)
    if d is not None:
        await decisions.resolve(session, d, {"approve": approve})


async def approve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await _get(session, user, ref)
    m = ctx.message
    if m.channel != "email":
        raise ActionRefused(
            "Parley doesn't send on LinkedIn. Copy the note, send it there, then mark it sent."
        )
    if m.status == "approved":
        return
    if m.status == "cancelled":
        raise ActionRefused("This message was discarded, so it can't be approved.")
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This message has already gone.")
    reason = await checks.problem(session, ctx)
    if reason:
        raise ActionRefused(reason)
    m.status = "approved"
    m.due_at = await sending.due(session, ctx, datetime.now(UTC))
    drafts.show_send(ctx.candidate, ctx.person, m, outreach.label_of(m, ctx.rules.sequence))
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="message.approved",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={"message_id": str(m.id), "label": outreach.label_of(m, ctx.rules.sequence)},
    )
    await _resolve(session, user, m, True)
    signals.queue(
        session, signals.candidate_workflow(ctx.candidate.id), "edit", {"message_id": str(m.id)}
    )


async def edit(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await _get(session, user, ref)
    m = ctx.message
    subject_line = text_arg(args, "subject", "The subject")
    body = text_arg(args, "body", "The message")
    if subject_line is None and body is None:
        raise BadArgs("Send the new body, the new subject, or both.")
    allowed = ("draft", "approved", "failed") if m.channel == "email" else ("draft", "failed")
    if ctx.search.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    if m.status not in allowed:
        raise ActionRefused(
            "This message has already gone." if m.status == "sent" else "This can't be edited."
        )
    new_subject = (m.subject or "") if subject_line is None else subject_line
    new_body = m.body if body is None else body
    m.subject, m.body = check_text(
        m.channel,
        new_subject,
        new_body,
        note=not outreach.is_answer(m),
        inmail=outreach.is_inmail(m),
    )
    m.author = "you"
    if m.status == "failed":
        m.status = "draft"
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="message.edited",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={"message_id": str(m.id), "label": outreach.label_of(m, ctx.rules.sequence)},
    )
    signals.queue(
        session, signals.candidate_workflow(ctx.candidate.id), "edit", {"message_id": str(m.id)}
    )


async def discard(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await owned(session, user, ref_uuid(ref, "message"))
    intro = outreach.step_number(ctx.message.key) == 0
    if intro:
        # Discarding the intro skips the person: their row is held before the message's, the
        # order every action on a person takes.
        await candidates.lock(session, [ctx.candidate.id])
    await session.refresh(ctx.message, with_for_update=True)
    m = ctx.message
    if m.status in ("sent", "sending"):
        raise ActionRefused("This message has already gone, so it can't be discarded.")
    if m.status == "cancelled":
        return
    if ctx.search.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    m.status = "cancelled"
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="message.discarded",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={"message_id": str(m.id), "label": outreach.label_of(m, ctx.rules.sequence)},
    )
    await _resolve(session, user, m, False)
    step = ctx.candidate.next_step
    if step is not None and step.message_id == str(m.id):
        ctx.candidate.next_step = NextStep(kind="none")
    # An approved message has no decision to resolve, so its workflow is woken here.
    signals.queue(
        session, signals.candidate_workflow(ctx.candidate.id), "cancel", {"message_id": str(m.id)}
    )
    if intro and ctx.candidate.stage == "approved":
        await candidates.decide(
            session,
            ctx.search,
            [(ctx.candidate, ctx.person)],
            "skip",
            actor="you",
            why="Discarded the intro",
        )


async def copy_open(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await _get(session, user, ref)
    m = ctx.message
    if m.channel != "linkedin":
        raise ActionRefused("Only a LinkedIn note is copied and opened.")
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This note is already marked sent.")
    if not ctx.person.linkedin:
        raise ActionRefused(f"There's no LinkedIn profile for {ctx.person.name}.")
    reason = await checks.problem(session, ctx)
    if reason:
        raise ActionRefused(reason)


async def _mark_sent(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await _get(session, user, ref)
    m = ctx.message
    if m.channel != "linkedin":
        raise ActionRefused("Emails are sent by Parley once you approve them.")
    if m.status == "sent":
        return
    if m.status == "cancelled":
        raise ActionRefused("This note was discarded, so it can't be marked sent.")
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This note can't be marked sent.")
    allowed = checks.ANSWERABLE_STAGES if outreach.is_answer(m) else checks.SENDABLE_STAGES
    if ctx.candidate.stage not in allowed:
        words = checks.STAGE_WORDS.get(ctx.candidate.stage, ctx.candidate.stage)
        raise ActionRefused(f"{ctx.person.name} is {words}, so this can't be marked sent.")
    await mark_sent(session, ctx)
    await _resolve(session, user, m, True)


async def cancel(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    ctx = await _get(session, user, ref)
    m = ctx.message
    if m.status in ("sent", "sending"):
        raise ActionRefused("This message has already gone, so it can't be cancelled.")
    if m.status != "approved":
        return
    m.status = "draft"
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    await decisions.ask(
        session,
        user_id=user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(ctx.candidate.id),
        key=f"message:{m.key}:cancelled:{stamp}",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        message_id=m.id,
    )
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="message.cancelled",
        search_id=ctx.search.id,
        candidate_id=ctx.candidate.id,
        data={"message_id": str(m.id), "label": outreach.label_of(m, ctx.rules.sequence)},
    )
    signals.queue(
        session, signals.candidate_workflow(ctx.candidate.id), "cancel", {"message_id": str(m.id)}
    )


ACTIONS = {
    "approve": approve,
    "edit": edit,
    "discard": discard,
    "cancel": cancel,
    "copy_open": copy_open,
    "mark_sent": _mark_sent,
}
