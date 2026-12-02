"""Drafting a step of a person's sequence, and the approval gate after it
(`.docs/agent-runtime.md` section 2.2, steps 1 and 2).

`draft_step` writes the message for step `n`, keyed `step:{n}`, so a retried draft finds the
row it wrote before rather than adding another. `gate` then decides whether the recruiter
approves it, from the effective autonomy level:

- Review everything: every step waits for a `message` decision.
- Approve intros: the intro waits; follow-ups are approved for their day.
- Autopilot: every step is approved.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, decisions, outreach, signals
from app.activity import record
from app.refusals import ActionRefused
from app.replies import check_text, default_subject
from app.shapes import NextStep, Rules, dump, effective_rules
from app.tables import Candidate, Decision, Message, Person, Search, User

Gate = Literal["ask", "approve"]


def first_name(name: str) -> str:
    return name.split()[0] if name.split() else name


def gate_for(rules: Rules, number: int) -> Gate:
    if rules.autonomy == "everything":
        return "ask"
    if rules.autonomy == "intros":
        return "ask" if number == 0 else "approve"
    return "approve"


async def next_step(session: AsyncSession, candidate: Candidate) -> int:
    return await outreach.sent_steps(session, candidate.id)


async def draft_step(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    person: Person,
    *,
    channel: Literal["email", "linkedin"],
    subject_line: str,
    body: str,
    author: Literal["parley", "you"] = "parley",
    number: int | None = None,
    run_id: uuid.UUID | None = None,
) -> Message:
    """Write the next step of the sequence as a draft (or return the one already written for
    that step). Raises `ActionRefused` or `BadArgs` with a reason."""
    if search.status != "running":
        raise ActionRefused("The search isn't running, so Parley doesn't write to anyone for it.")
    await session.flush()
    await session.refresh(candidate, with_for_update=True)
    if candidate.stage not in checks.SENDABLE_STAGES:
        words = checks.STAGE_WORDS.get(candidate.stage, candidate.stage)
        raise ActionRefused(f"{person.name} is {words}, so Parley won't write to them.")
    rules = effective_rules(user.rules, search.rules)
    n = number if number is not None else await next_step(session, candidate)
    key = outreach.step_key(n)
    existing = await session.scalar(
        select(Message).where(Message.candidate_id == candidate.id, Message.key == key)
    )
    if existing is not None and existing.status != "cancelled":
        return existing
    pending = await outreach.pending_for(session, candidate.id)
    if pending is not None and pending.key != key:
        raise ActionRefused(f"There's already a message to {person.name} waiting to go.")
    info = outreach.step_info(rules.sequence, n)
    if info is None:
        raise ActionRefused(f"Every step of the sequence has gone to {person.name}.")
    if channel == "email":
        if not person.email:
            raise ActionRefused(f"There's no work email for {first_name(person.name)}.")
        if person.email_status == "invalid":
            raise ActionRefused(f"{person.email} didn't pass verification.")
    elif not person.linkedin:
        raise ActionRefused(f"There's no LinkedIn profile for {first_name(person.name)}.")
    if n > 0 and channel == "email" and not subject_line.strip():
        parent = await session.scalar(
            select(Message.subject)
            .where(
                Message.candidate_id == candidate.id,
                Message.direction == "out",
                Message.channel == "email",
                Message.status == "sent",
                Message.subject.is_not(None),
            )
            .order_by(Message.sent_at)
            .limit(1)
        )
        subject_line = default_subject(parent)
    subject_text, body_text = check_text(channel, subject_line, body)
    if existing is None:
        message = Message(
            user_id=user.id,
            candidate_id=candidate.id,
            channel=channel,
            direction="out",
            key=key,
            author=author,
            status="draft",
        )
        session.add(message)
    else:
        message = existing
        message.status = "draft"
    message.subject = subject_text
    message.body = body_text
    message.due_at = await outreach.due_for(session, candidate.id, info)
    await session.flush()
    await record(
        session,
        user_id=user.id,
        actor="parley" if author == "parley" else "you",
        verb="message.drafted",
        search_id=search.id,
        candidate_id=candidate.id,
        data={"message_id": str(message.id), "label": info.label, "channel": channel},
        run_id=run_id,
    )
    return message


async def gate(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    person: Person,
    message: Message,
) -> Decision | None:
    """Ask the recruiter to approve the draft, or approve it, per the autonomy level. Returns
    the decision when one was asked."""
    rules = effective_rules(user.rules, search.rules)
    number = outreach.step_number(message.key) or 0
    label = outreach.label_of(message, rules.sequence)
    # LinkedIn is sent by the recruiter, so a LinkedIn step always waits for them.
    if gate_for(rules, number) == "ask" or message.channel == "linkedin":
        return await decisions.ask(
            session,
            user_id=user.id,
            kind="message",
            workflow_id=signals.candidate_workflow(candidate.id),
            key=f"message:{message.key}",
            search_id=search.id,
            candidate_id=candidate.id,
            message_id=message.id,
        )
    message.status = "approved"
    candidate.next_step = dump(
        NextStep(
            kind="send",
            label=f"{label} to {first_name(person.name)}",
            at=message.due_at or datetime.now(UTC),
            message_id=str(message.id),
        )
    )
    return None
