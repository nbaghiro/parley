"""People's replies (`.docs/agent-runtime.md` section 2.2): recording one, acting on what it
says, and the answer.

A reply is an inbound `message` (`direction = 'in'`, `status = 'received'`). The mailbox
records email replies with Gmail's id as `external_id`, which the unique index makes
idempotent; the recruiter records a LinkedIn reply by pasting it. Recording one stops the
follow-ups (drafts and approved steps are cancelled, their decisions withdrawn), moves a
`contacted` candidate to `replied`, and signals the candidate's workflow with
`reply_received`.

Reading it (`apply_reading`) stores the intent and acts on it:

- `opt_out`: the person goes on the never-contact list (`app.people.stop_contact`).
- `decline`: the candidate is declined.
- `interested`, or a match with a hand-off trigger: a `handoff` decision. Parley doesn't
  answer for them; the recruiter marks it handled (the candidate moves to `handed_off`) or
  replies themselves.
- `question` and `not_now`: the Writer drafts an answer (`save_answer`, keyed
  `answer:{reply id}`). It goes alone when the intent is in the rules' `answers`, the autonomy
  level isn't Review everything, the reply came by email and the Writer is confident; otherwise
  a `reply` decision asks the recruiter to send it, edit it or take over. Parley doesn't send on
  LinkedIn, so an answer there always waits for the recruiter.

Only the newest reply is answered. When the person writes again, the earlier replies close:
their decisions are withdrawn and an answer that hasn't gone is cancelled, even one already
approved and waiting out its grace period (`supersede`, when the newer reply is recorded and
again when it's read). An earlier reply that's read after a newer one arrived still counts as
an opt-out, a decline or a hand-off; a question or a not-now in it is only noted.

**A reply's state**, in the words the reply card uses: `reading` (Parley hasn't read it yet, so
nothing can be done with it), `open` (waiting on the recruiter), `answered` (the answer is
approved or sent), `taken_over`, `not_now` (closed without an answer) or `closed` (declined,
opted out, or superseded by a newer reply). A reading that keeps failing is given up after
`READ_ATTEMPTS`, and the reply is left to the recruiter (`gave_up_reading`).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, decisions, outreach, signals
from app.activity import record
from app.people import engaged, excluded, stop_contact
from app.refusals import ActionRefused, BadArgs
from app.shapes import By, Channel, Intent, NextStep, Rules, effective_rules
from app.stage import CONTACTED, ENDED, ENDED_WORDS, MOVES, set_stage
from app.status import first_name
from app.tables import Activity, Actor, Candidate, Decision, Message, Person, Search, User

ReplyState = Literal["reading", "open", "answered", "taken_over", "not_now", "closed"]
REPLY_MAX = 10_000
SUBJECT_MAX = 200
BODY_MAX = 10_000
LINKEDIN_MESSAGE_MAX = 8_000
# LinkedIn's own limits: a connection note, and an InMail's subject and message.
NOTE_MAX = 200
INMAIL_SUBJECT_MAX = 200
INMAIL_BODY_MAX = 1_900


@dataclass(frozen=True)
class Thread:
    reply: Message
    candidate: Candidate
    person: Person
    search: Search
    # The address an answer by email would go to (`addresses.next_for`), or None.
    address: str | None


async def owned_reply(session: AsyncSession, user: User, message_id: uuid.UUID) -> Thread | None:
    found = (
        await session.execute(
            select(Message, Candidate, Person, Search)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Message.id == message_id,
                Message.user_id == user.id,
                Message.direction == "in",
            )
        )
    ).first()
    if not found:
        return None
    m, c, p, s = found
    address = await addresses.next_for(session, c.id, p, datetime.now(UTC))
    return Thread(m, c, p, s, address.email if address else None)


async def answer_for(session: AsyncSession, reply: Message) -> Message | None:
    """The answer to `reply`, unless it was cancelled."""
    return await session.scalar(
        select(Message).where(
            Message.candidate_id == reply.candidate_id,
            Message.key == outreach.answer_key(reply.id),
            Message.status != "cancelled",
        )
    )


async def cancel_unsent(
    session: AsyncSession, m: Message, unsent: tuple[str, ...] = ("draft", "failed", "approved")
) -> bool:
    """Cancel a message that hasn't gone, holding its row first: a send that took it in the
    meantime (`sending` or `sent`) is left alone. True when it was cancelled."""
    await session.refresh(m, with_for_update=True)
    if m.status not in unsent:
        return False
    m.status = "cancelled"
    return True


async def reply_decision(session: AsyncSession, reply: Message) -> Decision | None:
    """The newest `reply` decision about this reply, whatever its status."""
    return await session.scalar(
        select(Decision)
        .where(
            Decision.user_id == reply.user_id,
            Decision.kind == "reply",
            Decision.payload["reply_id"].astext == str(reply.id),
        )
        .order_by(Decision.created_at.desc())
        .limit(1)
    )


async def state_of(
    session: AsyncSession, reply: Message, c: Candidate, answer: Message | None
) -> ReplyState:
    decision = await reply_decision(session, reply)
    if answer is not None and answer.status in ("approved", "sending", "sent"):
        return "answered"
    got = decision.answer or {} if decision is not None and decision.status == "resolved" else {}
    if got.get("take_over"):
        return "taken_over"
    if c.stage == "handed_off":
        # Taken over or marked handled elsewhere (the hand-off, the person sheet): the
        # recruiter has the conversation now.
        return "taken_over"
    if await superseded(session, reply):
        return "closed"
    if decision is not None and decision.status == "resolved":
        return "answered" if got.get("send") else "not_now"
    if decision is not None and decision.status == "withdrawn":
        return "closed"
    if c.stage in ENDED or reply.intent in ("decline", "opt_out"):
        return "closed"
    if reply.intent is None and decision is None and not await gave_up_reading(session, reply):
        return "reading"
    return "open"


# A reading that failed, and the one after which Parley stops trying (`READ_ATTEMPTS` of them).
READ_FAILED = "reply.read_failed"
UNREADABLE = "reply.unreadable"
READ_ATTEMPTS = 3


async def gave_up_reading(session: AsyncSession, reply: Message) -> bool:
    found = await session.scalar(
        select(Activity.id)
        .where(
            Activity.candidate_id == reply.candidate_id,
            Activity.verb == UNREADABLE,
            Activity.data["reply_id"].astext == str(reply.id),
        )
        .limit(1)
    )
    return found is not None


async def failed_readings(session: AsyncSession, reply: Message) -> int:
    found = await session.scalar(
        select(func.count()).where(
            Activity.candidate_id == reply.candidate_id,
            Activity.verb == READ_FAILED,
            Activity.data["reply_id"].astext == str(reply.id),
        )
    )
    return int(found or 0)


async def stop_follow_ups(session: AsyncSession, c: Candidate) -> int:
    """Cancel the sequence messages still waiting to go, and withdraw their decisions."""
    rows = (
        await session.scalars(
            select(Message)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                outreach.steps_only(),
                Message.status.in_(outreach.PENDING),
            )
            .with_for_update()
        )
    ).all()
    for m in rows:
        m.status = "cancelled"
        await decisions.withdraw_for(session, user_id=c.user_id, message_id=m.id)
    return len(rows)


async def superseded(session: AsyncSession, reply: Message) -> bool:
    """The person wrote again after this reply."""
    newer = await session.scalar(
        select(Message.id)
        .where(
            Message.candidate_id == reply.candidate_id,
            Message.direction == "in",
            tuple_(Message.created_at, Message.id) > tuple_(reply.created_at, reply.id),
        )
        .limit(1)
    )
    return newer is not None


async def supersede(session: AsyncSession, c: Candidate, newer: Message, person: Person) -> None:
    """The person wrote again: earlier open replies close, with any answer that hasn't gone
    cancelled, so only the newest is answered."""
    earlier = (
        await session.scalars(
            select(Message).where(
                Message.candidate_id == c.id,
                Message.direction == "in",
                Message.id != newer.id,
            )
        )
    ).all()
    for reply in earlier:
        answer = await answer_for(session, reply)
        if answer is not None:
            was = answer.status
            if await cancel_unsent(session, answer) and was == "approved":
                await record(
                    session,
                    user_id=c.user_id,
                    actor="parley",
                    verb="message.cancelled",
                    search_id=c.search_id,
                    candidate_id=c.id,
                    data={
                        "message_id": str(answer.id),
                        "label": "answer",
                        "name": person.name,
                        "why": f"{first_name(person.name)} wrote again before it went",
                    },
                )
        d = await reply_decision(session, reply)
        if d is not None:
            await decisions.withdraw(session, d)


async def record_reply(
    session: AsyncSession,
    *,
    candidate: Candidate,
    person: Person,
    channel: Channel,
    body: str,
    subject: str | None = None,
    external_id: str | None = None,
    thread_id: str | None = None,
    rfc_id: str | None = None,
    mailbox: str | None = None,
    at: datetime | None = None,
    actor: Actor = "system",
) -> Message:
    """Record a reply and what it does at once (see the module docstring)."""
    received = at or datetime.now(UTC)
    row = Message(
        user_id=candidate.user_id,
        candidate_id=candidate.id,
        channel=channel,
        direction="in",
        status="received",
        subject=subject,
        body=body,
        external_id=external_id,
        thread_id=thread_id,
        rfc_id=rfc_id,
        mailbox=mailbox,
        sent_at=received,
    )
    session.add(row)
    await session.flush()
    await stop_follow_ups(session, candidate)
    await supersede(session, candidate, row, person)
    engaged(person)
    await record(
        session,
        user_id=candidate.user_id,
        actor=actor,
        verb="message.received",
        search_id=candidate.search_id,
        candidate_id=candidate.id,
        data={"message_id": str(row.id), "channel": channel, "name": person.name},
    )
    if candidate.stage == "contacted":
        await set_stage(session, candidate, "replied", actor=actor, why="Replied", name=person.name)
    candidate.next_step = NextStep(kind="none", label="Reading the reply")
    signals.queue(
        session,
        signals.candidate_workflow(candidate.id),
        "reply_received",
        {"message_id": str(row.id)},
    )
    return row


async def record_linkedin_reply(
    session: AsyncSession, search: Search, c: Candidate, p: Person, body: str
) -> Message:
    """A reply the person sent on LinkedIn, pasted in by the recruiter (Parley can't read
    LinkedIn). Raises `ActionRefused` or `BadArgs`."""
    if search.status == "closed":
        raise ActionRefused("This search is closed, so its conversations can't change.")
    await session.refresh(c, with_for_update=True)
    first = first_name(p.name)
    if c.stage in ENDED:
        raise ActionRefused(
            f"{p.name} is {ENDED_WORDS[c.stage]}, so there's no conversation to add to."
        )
    if c.stage not in CONTACTED:
        raise ActionRefused(f"Nothing has gone to {first} yet, so there's no reply to add.")
    text = body.replace("\r\n", "\n").strip()
    if not text:
        raise BadArgs(f"Paste what {first} wrote on LinkedIn.")
    if len(text) > REPLY_MAX:
        raise BadArgs("That's too long for one reply. Paste only what they wrote.")
    return await record_reply(
        session, candidate=c, person=p, channel="linkedin", body=text, actor="you"
    )


def check_text(
    channel: Channel, subject_line: str, body: str, *, note: bool = True, inmail: bool = False
) -> tuple[str | None, str]:
    """The subject and body, trimmed, or `BadArgs` saying what's wrong. On LinkedIn, `note` is a
    first note (200 characters), `inmail` an InMail (a subject and up to 1,900 characters), and
    an answer in a conversation already going is a message."""
    body = body.strip()
    if not body:
        raise BadArgs("The message is empty. Write something or discard the draft.")
    if channel == "linkedin" and inmail:
        subject_line = " ".join(subject_line.split())
        if not subject_line:
            raise BadArgs("Add a subject line for the InMail.")
        if len(subject_line) > INMAIL_SUBJECT_MAX:
            raise BadArgs(
                f"InMail subjects are limited to {INMAIL_SUBJECT_MAX} characters. This one has "
                f"{len(subject_line)}."
            )
        if len(body) > INMAIL_BODY_MAX:
            raise BadArgs(
                f"InMails are limited to {INMAIL_BODY_MAX:,} characters. This one has "
                f"{len(body):,}."
            )
        return subject_line, body
    if channel == "linkedin":
        if note and len(body) > NOTE_MAX:
            raise BadArgs(
                f"LinkedIn notes are limited to {NOTE_MAX} characters. This one has {len(body)}."
            )
        if len(body) > LINKEDIN_MESSAGE_MAX:
            raise BadArgs(
                f"LinkedIn messages are limited to {LINKEDIN_MESSAGE_MAX:,} characters. This one "
                f"has {len(body):,}."
            )
        return None, body
    subject_line = " ".join(subject_line.split())
    if not subject_line:
        raise BadArgs("Add a subject line.")
    if len(subject_line) > SUBJECT_MAX:
        raise BadArgs(f"Keep the subject under {SUBJECT_MAX} characters.")
    if len(body) > BODY_MAX:
        raise BadArgs("This message is too long to send. Shorten it.")
    return subject_line, body


def default_subject(subject: str | None) -> str:
    base = " ".join((subject or "").split())
    if not base:
        return ""
    return base if base.lower().startswith("re:") else f"Re: {base}"


async def save_answer(
    session: AsyncSession,
    t: Thread,
    *,
    subject_line: str | None,
    body: str | None,
    author: By,
) -> Message:
    """Write the answer to the reply: replace the text of the one waiting, or create it as a
    draft keyed `answer:{reply id}`. Nobody on the never-contact list or ruled out by the
    account's exclusions is answered. Raises `ActionRefused` or `BadArgs`."""
    reply, c, p, s = t.reply, t.candidate, t.person, t.search
    if p.do_not_contact is not None:
        raise ActionRefused(
            f"{p.name} is on your never-contact list, so there's no answer to write."
        )
    owner = await session.get(User, c.user_id)
    why = excluded(effective_rules(owner.rules, s.rules), p) if owner else None
    if why is not None:
        raise ActionRefused(f"{why} Parley won't answer {first_name(p.name)}.")
    answer = await session.scalar(
        select(Message)
        .where(Message.candidate_id == c.id, Message.key == outreach.answer_key(reply.id))
        .with_for_update()
    )
    if answer is not None and answer.status != "cancelled":
        if answer.status in ("approved", "sending", "sent"):
            raise ActionRefused(f"The answer to {first_name(p.name)} has already been approved.")
        new_subject = subject_line if subject_line is not None else (answer.subject or "")
        new_body = body if body is not None else answer.body
        answer.subject, answer.body = check_text(answer.channel, new_subject, new_body, note=False)
        if answer.status == "failed":
            answer.status = "draft"
        if author == "you":
            answer.author = "you"
        return answer
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    channel: Channel = "linkedin" if reply.channel == "linkedin" else "email"
    if channel == "email" and t.address is None:
        raise ActionRefused(f"There's no email address to answer {first_name(p.name)} at.")
    if body is None or not body.strip():
        raise BadArgs("Write the answer, or take over and reply yourself.")
    fallback = default_subject(reply.subject) or "Re: our conversation"
    subject_text, body_text = check_text(
        channel, subject_line or fallback, body, note=channel == "email"
    )
    if answer is None:
        answer = Message(
            user_id=c.user_id,
            candidate_id=c.id,
            channel=channel,
            direction="out",
            key=outreach.answer_key(reply.id),
            author=author,
            status="draft",
        )
        session.add(answer)
    answer.status = "draft"
    answer.author = author
    answer.subject = subject_text
    answer.body = body_text
    answer.due_at = datetime.now(UTC)
    await session.flush()
    return answer


@dataclass(frozen=True)
class Reading:
    intent: Intent
    summary: str
    # The hand-off trigger the reply matched, in the recruiter's words, or None.
    handoff: str | None
    # The Writer's confidence in its answer, for a question or not-now.
    confident: bool = False


async def handed_over(session: AsyncSession, c: Candidate) -> bool:
    """A hand-off to the recruiter is open for this candidate: until it's handled, Parley only
    notes what they write."""
    return (
        await decisions.open_one(session, user_id=c.user_id, kind="handoff", candidate_id=c.id)
        is not None
    )


async def hand_off(session: AsyncSession, t: Thread, *, why: str, rule: str = "") -> Decision:
    """Hand the conversation to the recruiter: a `handoff` decision (the one already open for
    the candidate, if any), and any answer waiting is cancelled so Parley doesn't answer for
    them."""
    answer = await answer_for(session, t.reply)
    if answer is not None:
        await cancel_unsent(session, answer)
    d = await reply_decision(session, t.reply)
    if d is not None:
        await decisions.withdraw(session, d)
    opened = await decisions.open_one(
        session, user_id=t.candidate.user_id, kind="handoff", candidate_id=t.candidate.id
    )
    if opened is not None:
        return opened
    return await decisions.ask(
        session,
        user_id=t.candidate.user_id,
        kind="handoff",
        workflow_id=signals.candidate_workflow(t.candidate.id),
        key=f"handoff:{t.reply.id}",
        search_id=t.search.id,
        candidate_id=t.candidate.id,
        payload={"why": why, "rule": rule},
        label="Handed to you",
    )


async def ask_about_reply(
    session: AsyncSession, t: Thread, reading: Reading, answer: Message | None
) -> Decision:
    return await decisions.ask(
        session,
        user_id=t.candidate.user_id,
        kind="reply",
        workflow_id=signals.candidate_workflow(t.candidate.id),
        key=f"reply:{t.reply.id}",
        search_id=t.search.id,
        candidate_id=t.candidate.id,
        message_id=answer.id if answer else None,
        payload={
            "reply_id": str(t.reply.id),
            "intent": reading.intent,
            "summary": reading.summary,
        },
    )


def may_answer_alone(rules: Rules, t: Thread, reading: Reading) -> bool:
    """The rules let Parley answer this reply alone, the Writer is confident, and the reply came
    by email: Parley doesn't send on LinkedIn."""
    return (
        rules.autonomy != "everything"
        and reading.intent in rules.answers
        and reading.confident
        and reading.handoff is None
        and t.reply.channel == "email"
        and t.address is not None
    )


def may_confirm_opt_out(rules: Rules, t: Thread) -> bool:
    """The rules let Parley answer opt-outs alone, and the opt-out came by email."""
    return (
        rules.autonomy != "everything"
        and "opt_out" in rules.answers
        and t.reply.channel == "email"
        and t.address is not None
    )


def opt_out_note(user: User, person: Person) -> str:
    me = first_name(user.name)
    return (
        f"Thanks for letting me know, {first_name(person.name)}. I've taken you off my list and "
        f"won't contact you again.\n\n{me}"
    )


async def confirm_opt_out(session: AsyncSession, user: User, t: Thread) -> Message:
    """The short reply confirming an opt-out, approved to go at once. Keyed by the reply, so
    reading it twice writes it once. The send checks let it through the never-contact list."""
    key = outreach.confirm_key(t.reply.id)
    found = await session.scalar(
        select(Message).where(Message.candidate_id == t.candidate.id, Message.key == key)
    )
    if found is not None:
        return found
    note = Message(
        user_id=user.id,
        candidate_id=t.candidate.id,
        channel="email",
        direction="out",
        key=key,
        author="parley",
        status="approved",
        subject=default_subject(t.reply.subject) or None,
        body=opt_out_note(user, t.person),
        due_at=datetime.now(UTC),
    )
    session.add(note)
    await session.flush()
    return note


async def current_rules(session: AsyncSession, user: User, t: Thread) -> Rules:
    """The rules as they are now, with the search held until the transaction ends: a rules
    change made while the reply was being read either lands first or waits and then puts back
    what this approves (`drafts.regate`)."""
    await session.flush()
    await session.refresh(t.search, with_for_update={"key_share": True})
    await session.refresh(user)
    return effective_rules(user.rules, t.search.rules)


async def apply_reading(
    session: AsyncSession,
    user: User,
    t: Thread,
    reading: Reading,
    *,
    answer: Message | None = None,
    run_id: uuid.UUID | None = None,
    quiet: bool = False,
) -> Literal["opted_out", "declined", "handed_off", "answered", "asked", "noted"]:
    """Store what the reply says and act on it (see the module docstring). `answer` is the
    Writer's draft for a question or not-now, when it wrote one.

    `quiet` is for a reply that arrives after Parley stopped working with the person (handed
    off, taken over, declined, or the search closed): an opt-out or a decline is still
    recorded, and anything else is only noted, since the recruiter is the one talking to them.
    A question or a not-now the person wrote again after is only noted too.

    The reply and the candidate are held and read again first: if the recruiter already closed
    the reply (Not now, Take over, or an answer of their own) or the person was handed off or
    declined while Parley was reading, the reading counts as `quiet`, and the answer the Writer
    drafted is cancelled."""
    reply, c, p = t.reply, t.candidate, t.person
    await session.flush()
    await session.refresh(t.search, with_for_update={"key_share": True})
    await session.refresh(reply, with_for_update=True)
    await session.refresh(c, with_for_update=True)
    decided = await reply_decision(session, reply)
    if (
        (decided is not None and decided.status == "resolved")
        or c.stage in ("handed_off", *ENDED)
        or t.search.status == "closed"
    ):
        quiet = True
    reply.intent = reading.intent
    rules = effective_rules(user.rules, t.search.rules)
    await record(
        session,
        user_id=user.id,
        actor="parley",
        verb="reply.read",
        search_id=t.search.id,
        candidate_id=c.id,
        data={"intent": reading.intent, "summary": reading.summary, "name": p.name},
        run_id=run_id,
    )
    first = first_name(p.name)
    if reading.intent == "opt_out":
        await stop_contact(session, p, "opted_out", actor="parley", why="Asked not to be contacted")
        if may_confirm_opt_out(rules, t):
            await confirm_opt_out(session, user, t)
        return "opted_out"
    if reading.intent == "decline":
        if "declined" in MOVES[c.stage]:
            await set_stage(
                session, c, "declined", actor="parley", why="Not interested", name=p.name
            )
        return "declined"
    if quiet:
        if answer is not None and answer.status in ("draft", "failed"):
            answer.status = "cancelled"
        return "noted"
    if reading.handoff or reading.intent == "interested":
        if reading.intent == "interested" and "interested" in MOVES[c.stage]:
            await set_stage(session, c, "interested", actor="parley", why="Interested", name=p.name)
        why = f"{first} {reading.handoff}" if reading.handoff else reading.summary or "Interested"
        await hand_off(session, t, why=why, rule=reading.handoff or "")
        return "handed_off"
    if await superseded(session, reply):
        if answer is not None and answer.status in ("draft", "failed"):
            answer.status = "cancelled"
        return "noted"
    # An answer to an earlier reply approved while this one was being recorded doesn't go.
    await supersede(session, c, reply, p)
    if answer is not None and may_answer_alone(await current_rules(session, user, t), t, reading):
        answer.status = "approved"
        answer.due_at = datetime.now(UTC)
        return "answered"
    await ask_about_reply(session, t, reading, answer)
    return "asked"


async def mark_handoff_done(session: AsyncSession, user: User, c: Candidate, p: Person) -> None:
    """The recruiter has dealt with a handed-over person: the decision is resolved and the
    candidate moves to `handed_off`. The caller holds the candidate's row
    (`candidates.lock`), so marking it twice at once refuses the second."""
    d = await decisions.open_one(session, user_id=user.id, kind="handoff", candidate_id=c.id)
    if d is None:
        if c.stage == "handed_off":
            raise ActionRefused(f"{p.name}'s hand-off is already marked handled.")
        words = ENDED_WORDS.get(c.stage, "not handed to you")
        raise ActionRefused(f"{p.name} is {words}, so there's nothing to mark handled.")
    await decisions.resolve(session, d, {"handled": True})
    if "handed_off" in MOVES[c.stage]:
        await set_stage(session, c, "handed_off", actor="you", why="Handled", name=p.name)
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="handoff.handled",
        search_id=c.search_id,
        candidate_id=c.id,
        data={"name": p.name},
    )
