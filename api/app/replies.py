"""Candidates' replies (plan sections 2, 5 and 8, M5): what happens once one is recorded, and
the answer the recruiter sends.

A reply is a `message` row with speaker `candidate`. On the email channel the mail job
(`app.mail`) records it, with Gmail's message id as `external_id`. On LinkedIn, which Parley
can't read, the recruiter records it (`record_linkedin_reply`, the person card's `log_reply`).
Either way recording it stops the follow-ups (`took_reply`) and moves a `contacted` candidate to
`replied`; the reply job then reads it (`app.agents.answer`).

Reading it (`apply_classification`) stores the intent on the row and acts on it:

- `opt_out`: the address and LinkedIn URL go on the block list and the person is declined
  (`app.blocking.stop_contact`), the same as an unsubscribe.
- `decline`: the person is declined.
- a match with one of the hand-off rules (`user.rules.handoff`, plus the brief's own): the
  person is handed to the recruiter (`hand_off`) and Parley doesn't answer for them.
- `interested`: the person moves to `interested`.
- `question` and `not_now` leave the stage at `replied`.

When the reply didn't come from the candidate's own address (`other_sender`: a colleague the
email was forwarded to, someone copied in, a ticketing system), the intent and summary are
stored but nothing else happens: no block, no stage change and no drafted answer. The reply
waits on the recruiter, who decides.

**The answer** is an outbound message on the reply's channel, like a sequence message, created
as a draft by the Writer (`draft_answer`) or by the recruiter on the reply card, and marked with
an `answer.drafted` log row (`app.outreach.ANSWER`) whose `reply_id` names the reply. There's
at most one answer waiting per reply. Sending an email answer approves it, and the worker sends
it after the send checks, on the reply's thread. Parley doesn't send on LinkedIn, so a LinkedIn
answer is sent by the recruiter, who then marks it sent on the reply card.

**A reply's state**, derived, never stored, in the words the reply card uses:

- `open`: waiting on the recruiter (an answer to send, or a reply to read and decide on);
- `answered`: the answer is approved or sent;
- `taken_over`: the recruiter took the conversation over (`reply.taken_over`);
- `not_now`: the recruiter closed it without an answer (`reply.dismissed`, how `not_now`);
- `closed`: nothing to do: the person declined or opted out, or wrote again, which supersedes
  it (`reply.dismissed`, how `superseded`).

An open reply counts in What needs you once it has been read, or reading it failed, or a read
was asked for and nothing came of it within `STALE_READ` (the run died: a deploy, a crash).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import outreach
from app.blocking import stop_contact
from app.cards.base import ActionRefused, BadArgs
from app.log import subject, write_log
from app.shapes import Brief, Rules
from app.stage import MOVES, set_stage
from app.tables import Candidate, Log, Message, Search, User

RECEIVED = "reply.received"
REQUESTED = "reply.requested"
# The search was out of today's allowance when the reply job came to it; `retry_at` says when
# it's due again.
DEFERRED = "reply.deferred"
CLASSIFIED = "reply.classified"
FAILED = "reply.failed"
RESET = "reply.reset"
FINISHED = "reply.finished"
# A read asked for longer ago than this with nothing to show for it is taken as lost: the reply
# job asks again and the reply counts in What needs you meanwhile.
STALE_READ = timedelta(minutes=15)
DISMISSED = "reply.dismissed"
TAKEN_OVER = "reply.taken_over"
# The recruiter has dealt with a handed-off person, so they leave What needs you. The stage
# stays `handed_off`: the conversation is still the recruiter's.
HANDOFF_DONE = "handoff.resolved"

Intent = Literal["interested", "question", "not_now", "decline", "opt_out"]
ReplyState = Literal["open", "answered", "taken_over", "not_now", "closed"]
# Intents that want an answer from the recruiter; the others close the conversation.
ANSWERED_INTENTS = frozenset({"interested", "question", "not_now"})
REPLY_CHANNELS = ("email", "linkedin")
# Who can have a reply recorded: someone Parley has written to.
REPLYABLE_STAGES = ("contacted", "replied", "interested", "handed_off")
REPLY_MAX = 10_000


def first_name(name: str) -> str:
    return name.split()[0] if name.split() else name


def handoff_rules(user: User, search: Search | None) -> list[str]:
    """The recruiter's hand-off rules, then the search's own, without repeats."""
    rules = list(Rules.model_validate(user.rules).handoff)
    if search is not None:
        rules += Brief.model_validate(search.brief).handoff.value
    seen: dict[str, str] = {}
    for rule in rules:
        text = " ".join(rule.split())
        if text and text.lower() not in seen:
            seen[text.lower()] = text
    return list(seen.values())


# --- finding things --------------------------------------------------------------------------


async def owned_reply(
    session: AsyncSession, user: User, message_id: uuid.UUID
) -> tuple[Message, Candidate, Search] | None:
    found = (
        await session.execute(
            select(Message, Candidate, Search)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Message.id == message_id,
                Message.user_id == user.id,
                Search.user_id == user.id,
                Message.speaker == "candidate",
                Message.channel.in_(REPLY_CHANNELS),
            )
        )
    ).first()
    return (found[0], found[1], found[2]) if found else None


async def answer_for(session: AsyncSession, reply: Message) -> Message | None:
    """The answer to `reply` that still exists (a discarded one is deleted), newest first."""
    return await session.scalar(
        select(Message)
        .join(Log, Log.subject == func.concat("message:", Message.id))
        .where(
            Log.verb == outreach.ANSWER,
            Log.user_id == reply.user_id,
            Log.data["reply_id"].astext == str(reply.id),
            Message.user_id == reply.user_id,
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )


async def _latest(
    session: AsyncSession, user_id: uuid.UUID, reply_id: uuid.UUID, verbs: tuple[str, ...]
) -> Log | None:
    return await session.scalar(
        select(Log)
        .where(
            Log.user_id == user_id,
            Log.subject == subject("message", reply_id),
            Log.verb.in_(verbs),
        )
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )


async def other_sender(session: AsyncSession, reply: Message) -> str | None:
    """The address the reply came from when it isn't the candidate's own (the mail job marks
    it on `reply.received`), or None."""
    received = await _latest(session, reply.user_id, reply.id, (RECEIVED,))
    if received is None or received.data.get("from_candidate", True):
        return None
    return str(received.data.get("from") or "") or None


async def classification(session: AsyncSession, reply: Message) -> Log | None:
    return await _latest(session, reply.user_id, reply.id, (CLASSIFIED,))


async def reading_failed(
    session: AsyncSession, reply: Message, *, now: datetime | None = None
) -> bool:
    """Reading the reply failed and nobody has asked for another try since, or a read was asked
    for more than `STALE_READ` ago and never finished (the run died)."""
    last = await _latest(session, reply.user_id, reply.id, (FAILED, RESET, CLASSIFIED, REQUESTED))
    if last is None:
        return False
    if last.verb == REQUESTED:
        return last.created_at < (now or datetime.now(UTC)) - STALE_READ
    return last.verb == FAILED


async def state_of(
    session: AsyncSession, reply: Message, c: Candidate, answer: Message | None
) -> ReplyState:
    closing = await _latest(session, reply.user_id, reply.id, (DISMISSED, TAKEN_OVER))
    if closing is not None and closing.verb == TAKEN_OVER:
        return "taken_over"
    if closing is not None:
        return "not_now" if closing.data.get("how") == "not_now" else "closed"
    if answer is not None and answer.status in ("approved", "sent"):
        return "answered"
    if c.stage == "declined":
        return "closed"
    # Someone else's "remove me" on the thread isn't the candidate's: the recruiter decides.
    if reply.intent in ("decline", "opt_out") and await other_sender(session, reply) is None:
        return "closed"
    return "open"


async def waiting(session: AsyncSession, reply: Message, c: Candidate) -> bool:
    """The reply needs the recruiter: open, and read (or reading it failed). A handed-off
    person's reply counts once, with the hand-offs."""
    if c.stage == "handed_off":
        return False
    if await state_of(session, reply, c, await answer_for(session, reply)) != "open":
        return False
    return reply.intent is not None or await reading_failed(session, reply)


def handoff_done_query(user_id: uuid.UUID) -> Select[str]:
    """The candidates whose hand-off the recruiter has marked done, as `candidate:<id>`
    subjects."""
    return select(Log.subject).where(Log.user_id == user_id, Log.verb == HANDOFF_DONE)


async def handoff_open(session: AsyncSession, user_id: uuid.UUID, c: Candidate) -> bool:
    """Handed to the recruiter and not yet marked done."""
    if c.stage != "handed_off":
        return False
    found = await session.scalar(
        handoff_done_query(user_id).where(Log.subject == subject("candidate", c.id)).limit(1)
    )
    return found is None


async def mark_handoff_done(
    session: AsyncSession, user: User, c: Candidate, s: Search, *, actor: str
) -> None:
    """Take a handed-off person off What needs you. Refused unless they're handed off and
    still waiting."""
    if c.stage != "handed_off":
        words = "declined" if c.stage == "declined" else "not handed to you"
        raise ActionRefused(f"{c.name} is {words}, so there's nothing to mark done.")
    if not await handoff_open(session, user.id, c):
        return
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=HANDOFF_DONE,
        subject=subject("candidate", c.id),
        data={"search_id": str(s.id)},
    )


# --- what recording a reply does -------------------------------------------------------------


async def took_reply(
    session: AsyncSession,
    user: User,
    c: Candidate,
    s: Search,
    row: Message,
    *,
    actor: str,
    why: str,
    from_candidate: bool = True,
) -> None:
    """What a newly recorded reply does, whichever channel it came on: the follow-ups stop,
    earlier open replies close, and a `contacted` candidate moves to `replied`.

    A reply from someone other than the candidate (`from_candidate` false: a colleague, an
    assistant, a ticketing system on the thread) still stops the follow-ups, but it doesn't
    close the candidate's own open reply or discard the answer drafted for it. Parley doesn't
    act on that reply itself, so superseding would leave the candidate's question unanswered
    with nothing in its place."""
    await stop_follow_ups(session, user, c, s, why=f"{first_name(c.name)} replied")
    if from_candidate:
        await supersede(session, user, c, s, row)
    if c.stage == "contacted":
        await set_stage(session, c, "replied", actor=actor, why=why)


async def record_linkedin_reply(
    session: AsyncSession, user: User, c: Candidate, s: Search, body: str, *, actor: str
) -> Message:
    """Record a reply the candidate sent on LinkedIn, which the recruiter pasted in (Parley
    can't read LinkedIn). It's handled like an email reply: the follow-ups stop and the reply
    job reads it and drafts a LinkedIn answer. Raises `ActionRefused` or `BadArgs`."""
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its conversations can't change.")
    await session.refresh(c, with_for_update=True)
    first = first_name(c.name)
    if c.stage == "declined":
        raise ActionRefused(f"{c.name} is declined, so there's no conversation to add to.")
    if c.stage not in REPLYABLE_STAGES:
        raise ActionRefused(f"Nothing has gone to {first} yet, so there's no reply to add.")
    text = body.replace("\r\n", "\n").strip()
    if not text:
        raise BadArgs(f"Paste what {first} wrote on LinkedIn.")
    if len(text) > REPLY_MAX:
        raise BadArgs("That's too long for one reply. Paste only what they wrote.")
    now = datetime.now(UTC)
    row = Message(
        user_id=user.id,
        search_id=s.id,
        candidate_id=c.id,
        channel="linkedin",
        speaker="candidate",
        body=text,
        sent_at=now,
    )
    session.add(row)
    await session.flush()
    row.cards = [{"type": "reply", "ref": f"message:{row.id}"}]
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=RECEIVED,
        subject=subject("message", row.id),
        data={
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            "channel": "linkedin",
            "from_candidate": True,
            "recorded_by": actor,
        },
    )
    await took_reply(session, user, c, s, row, actor=actor, why="Replied on LinkedIn")
    return row


async def stop_follow_ups(
    session: AsyncSession, user: User, c: Candidate, s: Search, *, why: str
) -> int:
    """Discard the sequence messages still waiting to go to the candidate (drafts, approved and
    failed ones), keeping what they said in the log. A message whose send is under way is
    waited for and left alone once it has gone. Returns how many were discarded."""
    from app.cards import draft

    rows = (
        await session.scalars(
            select(Message).where(*outreach.outbound(c.id), Message.status.in_(outreach.PENDING))
        )
    ).all()
    stopped = 0
    for m in rows:
        await session.refresh(m, with_for_update=True)
        if m.status not in outreach.PENDING:
            continue
        await draft.discard_message(session, user, m, c, s, actor="worker", why=why)
        stopped += 1
    return stopped


async def discard_answer(
    session: AsyncSession,
    user: User,
    reply: Message,
    c: Candidate,
    s: Search,
    *,
    actor: str,
    why: str,
) -> bool:
    """Discard the answer to `reply` while it hasn't gone. Returns whether there was one."""
    from app.cards import draft

    answer = await answer_for(session, reply)
    if answer is None:
        return False
    await session.refresh(answer, with_for_update=True)
    if answer.status not in outreach.PENDING:
        return False
    await draft.discard_message(session, user, answer, c, s, actor=actor, why=why)
    return True


async def supersede(
    session: AsyncSession, user: User, c: Candidate, s: Search, newer: Message
) -> None:
    """The candidate wrote again: their earlier open replies close, with any answer still
    waiting discarded, so only the newest is answered."""
    earlier = (
        await session.scalars(
            select(Message).where(
                Message.candidate_id == c.id,
                Message.speaker == "candidate",
                Message.id != newer.id,
                Message.created_at <= newer.created_at,
            )
        )
    ).all()
    for reply in earlier:
        if await state_of(session, reply, c, await answer_for(session, reply)) != "open":
            continue
        await discard_answer(
            session, user, reply, c, s, actor="worker", why=f"{first_name(c.name)} wrote again"
        )
        await write_log(
            session,
            user_id=user.id,
            actor="worker",
            verb=DISMISSED,
            subject=subject("message", reply.id),
            data={"how": "superseded", "by": str(newer.id), "candidate_id": str(c.id)},
        )


# --- answers ---------------------------------------------------------------------------------


def answer_channel(reply: Message) -> Literal["email", "linkedin"]:
    """An answer goes back on the channel the reply came on."""
    return "linkedin" if reply.channel == "linkedin" else "email"


def default_subject(reply: Message) -> str:
    base = " ".join((reply.subject or "").split())
    if not base:
        return ""
    return base if base.lower().startswith("re:") else f"Re: {base}"


async def save_answer(
    session: AsyncSession,
    user: User,
    reply: Message,
    c: Candidate,
    s: Search,
    *,
    subject_line: str | None,
    body: str | None,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Message:
    """Write the answer to `reply`: replace the text of the one waiting, or create it as a
    draft. Raises `ActionRefused` or `BadArgs` with a reason."""
    from app.cards import draft

    answer = await answer_for(session, reply)
    if answer is not None:
        await session.refresh(answer, with_for_update=True)
        if answer.status in ("approved", "sent"):
            raise ActionRefused(f"The answer to {first_name(c.name)} has already been approved.")
        new_subject = subject_line if subject_line is not None else (answer.subject or "")
        new_body = body if body is not None else answer.body
        subject_text, body_text = draft.check_text(
            answer.channel, new_subject, new_body, note=False
        )
        before = {"subject": answer.subject, "body": answer.body}
        answer.subject, answer.body = subject_text, body_text
        if answer.status == "failed":
            answer.status = "draft"
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="draft.edited",
            subject=subject("message", answer.id),
            run_id=run_id,
            data={
                "candidate_id": str(c.id),
                "search_id": str(s.id),
                "reply_id": str(reply.id),
                "before": before,
                "after": {"subject": answer.subject, "body": answer.body},
            },
        )
        return answer

    if s.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    channel = answer_channel(reply)
    if channel == "email" and not c.email:
        raise ActionRefused(f"There's no email address to answer {first_name(c.name)} at.")
    if body is None or not body.strip():
        raise BadArgs("Write the answer, or take over and reply yourself.")
    if channel == "linkedin":
        subject_text, body_text = draft.check_text("linkedin", "", body, note=False)
    else:
        fallback = default_subject(reply)
        if not fallback:
            earlier = await session.scalar(
                select(Message.subject)
                .where(
                    Message.candidate_id == c.id,
                    Message.channel == "email",
                    Message.speaker != "candidate",
                    Message.status == "sent",
                    Message.subject.is_not(None),
                )
                .order_by(Message.sent_at.desc())
                .limit(1)
            )
            fallback = (
                default_subject(Message(subject=earlier)) if earlier else "Re: our conversation"
            )
        subject_text, body_text = draft.check_text("email", subject_line or fallback, body)
    answer = Message(
        user_id=user.id,
        search_id=s.id,
        candidate_id=c.id,
        channel=channel,
        speaker="writer" if actor == "writer" else "user",
        subject=subject_text,
        body=body_text,
        status="draft",
        due_at=datetime.now(UTC),
    )
    session.add(answer)
    await session.flush()
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=outreach.ANSWER,
        subject=subject("message", answer.id),
        run_id=run_id,
        data={"reply_id": str(reply.id), "candidate_id": str(c.id), "search_id": str(s.id)},
    )
    return answer


# --- reading a reply -------------------------------------------------------------------------


@dataclass(frozen=True)
class Reading:
    intent: Intent
    summary: str
    # The hand-off rule the reply matched, in the recruiter's words, or None.
    handoff: str | None


async def hand_off(
    session: AsyncSession,
    user: User,
    c: Candidate,
    s: Search,
    *,
    reason: str,
    actor: str,
    reply: Message | None = None,
    run_id: uuid.UUID | None = None,
) -> bool:
    """Hand the conversation to the recruiter: the candidate moves to `handed_off` and any
    answer waiting for `reply` is discarded, so Parley doesn't answer for them. Returns False
    when the stage doesn't allow it (they're declined, or already handed off)."""
    if reply is not None:
        await discard_answer(session, user, reply, c, s, actor=actor, why="Handed to you")
    if "handed_off" not in MOVES[c.stage]:
        return False
    await set_stage(session, c, "handed_off", actor=actor, why=reason, run_id=run_id)
    return True


async def apply_classification(
    session: AsyncSession,
    user: User,
    reply: Message,
    c: Candidate,
    s: Search,
    reading: Reading,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> None:
    """Store what the reply says and act on it (see the module docstring)."""
    reply.intent = reading.intent
    other = await other_sender(session, reply)
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=CLASSIFIED,
        subject=subject("message", reply.id),
        run_id=run_id,
        data={
            "intent": reading.intent,
            "summary": reading.summary,
            "handoff": reading.handoff,
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            **({"other_sender": other} if other else {}),
        },
    )
    if other:
        # Someone else wrote on the thread: what they said isn't the candidate's decision.
        return
    first = first_name(c.name)
    if reading.intent == "opt_out":
        await stop_contact(
            session,
            user,
            values=[c.email, c.linkedin],
            reason="opt_out",
            actor=actor,
            stage_why="Asked not to be contacted",
            failed_why=lambda p: (
                f"{p.name} asked not to be contacted, so nothing more goes to them."
            ),
        )
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="candidate.opted_out",
            subject=subject("candidate", c.id),
            run_id=run_id,
            data={"email": c.email, "reply_id": str(reply.id), "search_id": str(s.id)},
        )
    elif reading.intent == "decline":
        if c.stage != "declined":
            await set_stage(
                session, c, "declined", actor=actor, why="Not interested", run_id=run_id
            )
    elif reading.handoff:
        await hand_off(
            session,
            user,
            c,
            s,
            reason=f"{first} {reading.handoff}",
            actor=actor,
            reply=reply,
            run_id=run_id,
        )
    elif reading.intent == "interested" and "interested" in MOVES[c.stage]:
        await set_stage(session, c, "interested", actor=actor, why="Interested", run_id=run_id)
