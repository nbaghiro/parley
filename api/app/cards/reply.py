"""The `reply` card (plan section 5): a candidate's reply, what Parley read in it, and the
answer drafted for it.

Ref: `message:<id>`, the candidate's inbound message. Data: the candidate (id, name, fit, title,
company, stage, email, LinkedIn), the channel, when it was received, the subject and body, the
intent and a one-line summary (null and empty until Parley has read it), the hand-off rule it
matched, the sender when it isn't the candidate (`other_sender`), the answer (`answer`, or
null), the reply's state (`open`, `answered`, `taken_over`, `not_now`, `closed`; see
`app.replies`), `problem` (why the answer can't go as things stand, empty when nothing's in
the way) and which actions are open now.

Actions:

- `send_answer {subject?, body?}`: approve the answer, after saving the text when it's given
  (creating the answer if Parley didn't draft one). The worker sends an email answer on the
  reply's thread once the send checks pass. Parley doesn't send on LinkedIn, so for a reply
  that came on LinkedIn this records that the recruiter sent the answer there: it becomes
  `sent`. Refused, with the reason, when a check that doesn't depend on the time would fail.
- `edit_answer {subject?, body?}`: save the answer's text, creating it as a draft when there's
  none. The before and after are logged.
- `take_over`: the recruiter answers this person themselves. They move to `handed_off`, the
  answer waiting is discarded, and Parley doesn't draft for them again.
- `not_now`: close the reply without an answer. The answer waiting is discarded.

Each refuses on a reply that's no longer open, saying what happened to it.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, replies, scoring
from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.cards.draft import DraftStatus
from app.cards.people import Stage
from app.log import subject, write_log
from app.shapes import Brief, Profile
from app.tables import Candidate, Log, Message, Search, User

TYPE = "reply"

Intent = Literal["interested", "question", "not_now", "decline", "opt_out"]
ReplyState = Literal["open", "answered", "taken_over", "not_now", "closed"]


class ReplyCandidate(BaseModel):
    id: str
    name: str
    fit: int | None
    title: str
    company: str
    stage: Stage
    email: str | None
    linkedin: str | None


class ReplyAnswer(BaseModel):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True, populate_by_name=True
    )

    message_id: str
    channel: Literal["email", "linkedin"]
    subject: str
    body: str
    status: DraftStatus
    due_at: datetime | None
    sent_at: datetime | None
    # The Gmail address it goes from; null while Gmail isn't connected.
    from_: str | None = Field(alias="from")
    # What an approved answer is waiting on while the worker holds it (see the draft card).
    held: str | None


class ReplyCard(CardData):
    type: Literal["reply"] = "reply"
    message_id: str
    search_id: str
    search_title: str
    candidate: ReplyCandidate
    channel: Literal["email", "linkedin"]
    received_at: datetime | None
    subject: str
    body: str
    intent: Intent | None
    summary: str
    # The hand-off rule the reply matched, in the recruiter's words; null when none did.
    handoff: str | None
    # The address it came from when that isn't the candidate's own (someone else wrote on the
    # thread), so Parley didn't act on it; null when the candidate wrote it.
    other_sender: str | None
    state: ReplyState
    answer: ReplyAnswer | None
    # Why the answer can't go as things stand, for the recruiter; empty when nothing's wrong.
    problem: str
    # Parley couldn't read it (a notice offers Read again).
    reading_failed: bool
    created_at: datetime
    can_send_answer: bool
    can_edit_answer: bool
    can_take_over: bool
    can_not_now: bool


def ref_of(message: Message | uuid.UUID) -> str:
    return f"message:{message.id if isinstance(message, Message) else message}"


def _message_id(ref: Ref) -> uuid.UUID:
    if ref.kind != "message":
        raise CardNotFound
    try:
        return uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Message, Candidate, Search]:
    found = await replies.owned_reply(session, user, _message_id(ref))
    if found is None:
        raise CardNotFound
    return found


async def _problem(
    session: AsyncSession,
    user: User,
    answer: Message | None,
    c: Candidate,
    s: Search,
) -> str:
    if answer is None or answer.status not in ("draft", "approved", "failed"):
        return ""
    standing = await checks.problem(session, message=answer, candidate=c, search=s, user=user)
    if answer.status == "failed":
        failed = await session.scalar(
            select(Log)
            .where(
                Log.user_id == user.id,
                Log.subject == subject("message", answer.id),
                Log.verb == "send.failed",
            )
            .order_by(Log.created_at.desc(), Log.id.desc())
            .limit(1)
        )
        reason = str(failed.data.get("reason", "")) if failed else ""
        return reason or standing or "The answer didn't send. Check it and send it again."
    return standing


async def card(
    session: AsyncSession, user: User, reply: Message, c: Candidate, s: Search
) -> ReplyCard:
    brief = Brief.model_validate(s.brief)
    profile = Profile.model_validate(c.profile)
    answer = await replies.answer_for(session, reply)
    state = await replies.state_of(session, reply, c, answer)
    read = await replies.classification(session, reply)
    failed = reply.intent is None and await replies.reading_failed(session, reply)
    problem = await _problem(session, user, answer, c, s)
    connection = await checks.gmail_connection(session, user)
    from app.sending import held_by

    out_answer = None
    if answer is not None:
        out_answer = ReplyAnswer(
            message_id=str(answer.id),
            channel=answer.channel,
            subject=answer.subject or "",
            body=answer.body,
            status=answer.status or "draft",
            due_at=answer.due_at,
            sent_at=answer.sent_at,
            from_=connection.handle if connection else None,
            held=await held_by(session, answer),
        )
    open_ = state == "open" and s.status != "closed"
    pending = answer is not None and answer.status in ("draft", "failed")
    answerable = c.stage in checks.ANSWERABLE_STAGES
    ref = ref_of(reply)
    return ReplyCard(
        key=key_of(TYPE, ref),
        ref=ref,
        message_id=str(reply.id),
        search_id=str(s.id),
        search_title=s.title,
        candidate=ReplyCandidate(
            id=str(c.id),
            name=c.name,
            fit=scoring.score(c.stage, c.verdicts, brief).fit,
            title=profile.title,
            company=profile.company,
            stage=c.stage,
            email=c.email,
            linkedin=c.linkedin,
        ),
        channel="linkedin" if reply.channel == "linkedin" else "email",
        received_at=reply.sent_at or reply.created_at,
        subject=reply.subject or "",
        body=reply.body,
        intent=reply.intent,
        summary=str(read.data.get("summary") or "") if read else "",
        handoff=(str(read.data["handoff"]) if read and read.data.get("handoff") else None),
        other_sender=await replies.other_sender(session, reply),
        state=state,
        answer=out_answer,
        problem=problem,
        reading_failed=failed,
        created_at=reply.created_at,
        can_send_answer=open_ and pending and answerable and not problem,
        can_edit_answer=open_ and answerable and (answer is None or pending),
        can_take_over=open_ and c.stage != "declined",
        can_not_now=open_,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> ReplyCard:
    return await card(session, user, *await _owned(session, user, ref))


STATE_WORDS = {
    "answered": "This reply has already been answered.",
    "taken_over": "You took this conversation over, so Parley won't answer it.",
    "not_now": "This reply was closed without an answer.",
    "closed": "This conversation is closed.",
}


async def _open(session: AsyncSession, user: User, ref: Ref) -> tuple[Message, Candidate, Search]:
    reply, c, s = await _owned(session, user, ref)
    await session.refresh(reply, with_for_update=True)
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    state = await replies.state_of(session, reply, c, await replies.answer_for(session, reply))
    if state != "open":
        raise ActionRefused(STATE_WORDS[state])
    return reply, c, s


def _text_args(args: Args) -> tuple[str | None, str | None]:
    subject_line = args.get("subject")
    body = args.get("body")
    if subject_line is not None and not isinstance(subject_line, str):
        raise BadArgs("The subject must be text.")
    if body is not None and not isinstance(body, str):
        raise BadArgs("The answer must be text.")
    return subject_line or None, body


async def edit_answer(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    reply, c, s = await _open(session, user, ref)
    subject_line, body = _text_args(args)
    if subject_line is None and body is None:
        raise BadArgs("Send the new answer, the new subject, or both.")
    if c.stage not in checks.ANSWERABLE_STAGES:
        words = checks.STAGE_WORDS.get(c.stage, c.stage)
        raise ActionRefused(f"{c.name} is {words}, so Parley won't answer them.")
    await replies.save_answer(
        session, user, reply, c, s, subject_line=subject_line, body=body, actor="user"
    )


async def send_answer(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    reply, c, s = await _open(session, user, ref)
    subject_line, body = _text_args(args)
    if subject_line is not None or body is not None:
        if c.stage not in checks.ANSWERABLE_STAGES:
            words = checks.STAGE_WORDS.get(c.stage, c.stage)
            raise ActionRefused(f"{c.name} is {words}, so Parley won't answer them.")
        await replies.save_answer(
            session, user, reply, c, s, subject_line=subject_line, body=body, actor="user"
        )
    answer = await replies.answer_for(session, reply)
    if answer is None:
        raise BadArgs("Write an answer first, or take over and reply yourself.")
    await session.refresh(answer, with_for_update=True)
    if answer.status == "approved":
        return
    if answer.status not in ("draft", "failed"):
        raise ActionRefused("This answer has already gone.")
    reason = await checks.problem(session, message=answer, candidate=c, search=s, user=user)
    if reason:
        raise ActionRefused(reason)
    before = answer.status
    now = datetime.now(UTC)
    if answer.channel == "linkedin":
        # The recruiter sent it on LinkedIn themselves.
        answer.status = "sent"
        answer.sent_at = now
        await write_log(
            session,
            user_id=user.id,
            actor="user",
            verb="message.sent",
            subject=subject("message", answer.id),
            data={
                "candidate_id": str(c.id),
                "search_id": str(s.id),
                "reply_id": str(reply.id),
                "channel": "linkedin",
                "by": "recruiter",
            },
        )
        return
    answer.status = "approved"
    answer.due_at = now
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="draft.approved",
        subject=subject("message", answer.id),
        data={
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            "reply_id": str(reply.id),
            "from": before,
        },
    )


async def take_over(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    reply, c, s = await _open(session, user, ref)
    if c.stage == "declined":
        raise ActionRefused(f"{c.name} is declined, so there's nothing to take over.")
    await replies.discard_answer(session, user, reply, c, s, actor="user", why="You took over")
    if c.stage != "handed_off":
        await replies.hand_off(session, user, c, s, reason="You took over", actor="user")
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb=replies.TAKEN_OVER,
        subject=subject("message", reply.id),
        data={"candidate_id": str(c.id), "search_id": str(s.id)},
    )


async def not_now(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    reply, c, s = await _open(session, user, ref)
    await replies.discard_answer(session, user, reply, c, s, actor="user", why="Not now")
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb=replies.DISMISSED,
        subject=subject("message", reply.id),
        data={"how": "not_now", "candidate_id": str(c.id), "search_id": str(s.id)},
    )


ACTIONS = {
    "send_answer": send_answer,
    "edit_answer": edit_answer,
    "take_over": take_over,
    "not_now": not_now,
}
