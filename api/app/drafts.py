"""Drafting a step of a person's sequence, and the approval gate after it
(`.docs/agent-runtime.md` section 2.2, steps 1 and 2).

`draft_step` writes the message for step `n`, keyed `step:{n}`, so a retried draft finds the
row it wrote before rather than adding another. `gate` then decides whether the recruiter
approves it, from the effective autonomy level:

- Review everything: every step waits for a `message` decision.
- Approve intros: the intro waits; follow-ups are approved for their day.
- Autopilot: every step is approved.

An answer to a reply goes alone only when the autonomy isn't Review everything and the reply's
intent is in the rules' `answers` (`would_ask`). When the rules change, `regate` applies the
same gate again to what hasn't gone. Tighter rules put anything the gate approved alone and
would now ask about back to a draft with a `message` decision; what the recruiter approved
stays approved. Looser rules (Approve intros to Autopilot, say) approve the drafts waiting for
the recruiter that the gate would now approve alone, and the send checks still hold them.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, checks, decisions, outreach, signals
from app.activity import record
from app.people import excluded
from app.refusals import ActionRefused
from app.replies import check_text, default_subject
from app.shapes import By, Channel, NextStep, Rules, effective_rules
from app.status import first_name
from app.tables import Activity, Candidate, Decision, Message, Person, Search, User

Gate = Literal["ask", "approve"]


def gate_for(rules: Rules, number: int) -> Gate:
    if rules.autonomy == "everything":
        return "ask"
    if rules.autonomy == "intros":
        return "ask" if number == 0 else "approve"
    return "approve"


async def would_ask(session: AsyncSession, rules: Rules, message: Message) -> bool:
    """Whether the gate asks the recruiter about this outbound message under `rules`. LinkedIn
    is sent by the recruiter, so a LinkedIn message always waits for them."""
    if message.channel == "linkedin":
        return True
    number = outreach.step_number(message.key)
    if number is not None:
        return gate_for(rules, number) == "ask"
    reply_id = outreach.answer_reply_id(message.key)
    if not outreach.is_answer(message) or reply_id is None:
        return True
    intent = await session.scalar(select(Message.intent).where(Message.id == reply_id))
    return rules.autonomy == "everything" or intent not in rules.answers


async def approved_by_you(session: AsyncSession, message: Message) -> bool:
    """The recruiter approved this message: they answered its decision, or approved it from
    its card."""
    answered = await session.scalar(
        select(Decision.id)
        .where(
            Decision.message_id == message.id,
            Decision.kind.in_(("message", "reply")),
            Decision.status == "resolved",
        )
        .limit(1)
    )
    if answered is not None:
        return True
    approved = await session.scalar(
        select(Activity.id)
        .where(
            Activity.candidate_id == message.candidate_id,
            Activity.verb == "message.approved",
            Activity.actor == "you",
            Activity.data["message_id"].astext == str(message.id),
        )
        .limit(1)
    )
    return approved is not None


async def regate(session: AsyncSession, user: User, searches: Sequence[Search]) -> None:
    """Put the searches' emails that haven't gone through the gate again, after their rules
    changed. One the gate approved alone, and would now ask about, goes back to a draft with a
    `message` decision, and its workflow is told so it stops waiting to send it. Final notes,
    and anything the recruiter approved, are left as they are. Then `_release` approves the
    drafts the gate would now approve alone."""
    by_id = {s.id: s for s in searches}
    if not by_id:
        return
    await _release(session, user, by_id)
    found = await session.execute(
        select(Message, Candidate)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .where(
            Message.user_id == user.id,
            Message.direction == "out",
            Message.status == "approved",
            Candidate.search_id.in_(by_id),
        )
        .order_by(Message.id)
        .with_for_update(of=Message)
        .execution_options(populate_existing=True)
    )
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    for m, c in found.all():
        rules = effective_rules(user.rules, by_id[c.search_id].rules)
        if outreach.is_final_note(m) or not await would_ask(session, rules, m):
            continue
        if await approved_by_you(session, m):
            continue
        m.status = "draft"
        await decisions.ask(
            session,
            user_id=user.id,
            kind="message",
            workflow_id=signals.candidate_workflow(c.id),
            key=f"message:{m.key}:regated:{stamp}",
            search_id=c.search_id,
            candidate_id=c.id,
            message_id=m.id,
        )
        signals.queue(session, signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)})


async def _release(session: AsyncSession, user: User, by_id: dict[uuid.UUID, Search]) -> None:
    """Drafts waiting on a `message` decision that the gate, under the searches' rules now,
    would approve alone: the decision is withdrawn and the draft approved as the gate would
    have, so the Guard reads it and the send checks (pause, never contact, quiet hours, the
    daily limit) still hold it. A draft the Guard stopped stays with the recruiter."""
    found = await session.execute(
        select(Decision, Message, Candidate, Person)
        .join(Message, Message.id == Decision.message_id)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .join(Person, Person.id == Candidate.person_id)
        .where(
            Decision.user_id == user.id,
            Decision.kind == "message",
            Decision.status == "open",
            Message.status == "draft",
            Candidate.search_id.in_(by_id),
        )
        .order_by(Message.id)
        .with_for_update(of=Message)
        .execution_options(populate_existing=True)
    )
    for d, m, c, p in found.all():
        rules = effective_rules(user.rules, by_id[c.search_id].rules)
        if d.key.endswith(":guard") or await would_ask(session, rules, m):
            continue
        if not await decisions.withdraw(session, d):
            continue
        label = outreach.label_of(m, rules.sequence)
        m.status = "approved"
        show_send(c, p, m, label)
        await record(
            session,
            user_id=user.id,
            actor="parley",
            verb="message.approved",
            search_id=c.search_id,
            candidate_id=c.id,
            data={"message_id": str(m.id), "label": label},
        )
        signals.queue(session, signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)})


async def draft_step(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    person: Person,
    *,
    channel: Channel,
    subject_line: str,
    body: str,
    author: By = "parley",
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
    why = excluded(rules, person)
    if why is not None:
        raise ActionRefused(why)
    n = number if number is not None else await outreach.sent_steps(session, candidate.id)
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
        address = await addresses.next_for(session, candidate.id, person, datetime.now(UTC))
        if address is None:
            raise ActionRefused(checks.no_address(person).reason)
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
    inmail = channel == "linkedin" and info.channel == "linkedin" and info.inmail
    subject_text, body_text = check_text(channel, subject_line, body, inmail=inmail)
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
        message.channel = channel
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
    label = outreach.label_of(message, rules.sequence)
    if await would_ask(session, rules, message):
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
    show_send(candidate, person, message, label)
    return None


def show_send(candidate: Candidate, person: Person, message: Message, label: str) -> None:
    """The person's next step once `message` is approved, set with the approval so the person
    sheet shows it before their workflow looks again and keeps it up to date."""
    candidate.next_step = NextStep(
        kind="send",
        label=f"{label} to {first_name(person.name)}",
        at=message.due_at or datetime.now(UTC),
        message_id=str(message.id),
        until_reply=outreach.step_number(message.key) is not None,
    )
