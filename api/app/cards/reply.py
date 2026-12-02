"""The `reply` card: a person's reply, what Parley read in it, and the answer drafted for it.

Ref: `message:<id>`, the inbound message. Data: the candidate, the channel, when it arrived, the
subject and body, the intent and a one-line summary (from the `reply` decision, empty until
Parley has read it), the answer (or null), the reply's state (`open`, `answered`, `taken_over`,
`not_now`, `closed`; see `app.replies`), `problem` (why the answer can't go as things stand)
and which actions are open now.

Actions:

- `send_answer {subject?, body?}`: approve the answer, after saving the text when it's given
  (creating it if Parley didn't draft one), and resolve the reply decision with `send`. On
  LinkedIn, where Parley doesn't send, this records that the recruiter sent it.
- `edit_answer {subject?, body?}`: save the answer's text, creating it as a draft when there's
  none.
- `take_over`: the recruiter answers this person themselves. The answer waiting is cancelled
  and they're handed over.
- `not_now`: close the reply without an answer.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, decisions, replies
from app.activity import record
from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.cards.draft import DraftStatus, held_by
from app.cards.people import Stage
from app.checks import Context
from app.replies import Thread
from app.sending import mark_sent
from app.shapes import Intent, Profile
from app.stage import MOVES, set_stage
from app.tables import Message, User

TYPE = "reply"
ReplyState = replies.ReplyState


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
    state: ReplyState
    answer: ReplyAnswer | None
    problem: str
    decision_id: str | None
    created_at: datetime
    can_send_answer: bool
    can_edit_answer: bool
    can_take_over: bool
    can_not_now: bool


def ref_of(message: Message | uuid.UUID) -> str:
    return f"message:{message.id if isinstance(message, Message) else message}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> Thread:
    if ref.kind != "message":
        raise CardNotFound
    try:
        message_id = uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None
    found = await replies.owned_reply(session, user, message_id)
    if found is None:
        raise CardNotFound
    return found


async def card(session: AsyncSession, user: User, t: Thread) -> ReplyCard:
    reply, c, p, s = t.reply, t.candidate, t.person, t.search
    profile = Profile.model_validate(p.profile)
    answer = await replies.answer_for(session, reply)
    state = await replies.state_of(session, reply, c, answer)
    decision = await replies.reply_decision(session, reply)
    problem = ""
    out_answer = None
    if answer is not None:
        ctx = Context(answer, c, p, s, user)
        if answer.status in ("draft", "approved", "failed"):
            problem = await checks.problem(session, ctx)
        connection = await checks.gmail_connection(session, user.id)
        out_answer = ReplyAnswer(
            message_id=str(answer.id),
            channel=answer.channel,
            subject=answer.subject or "",
            body=answer.body,
            status=answer.status,
            due_at=answer.due_at,
            sent_at=answer.sent_at,
            from_=connection.handle if connection else None,
            held=await held_by(session, ctx),
        )
    open_ = state == "open" and s.status != "closed"
    pending = answer is not None and answer.status in ("draft", "failed")
    answerable = c.stage in checks.ANSWERABLE_STAGES
    ref = ref_of(reply)
    summary = str((decision.payload or {}).get("summary") or "") if decision else ""
    return ReplyCard(
        key=key_of(TYPE, ref),
        ref=ref,
        message_id=str(reply.id),
        search_id=str(s.id),
        search_title=s.title,
        candidate=ReplyCandidate(
            id=str(c.id),
            name=p.name,
            fit=c.fit,
            title=profile.title,
            company=profile.company,
            stage=c.stage,
            email=p.email,
            linkedin=p.linkedin,
        ),
        channel="linkedin" if reply.channel == "linkedin" else "email",
        received_at=reply.sent_at or reply.created_at,
        subject=reply.subject or "",
        body=reply.body,
        intent=reply.intent,
        summary=summary,
        state=state,
        answer=out_answer,
        problem=problem,
        decision_id=str(decision.id) if decision and decision.status == "open" else None,
        created_at=reply.created_at,
        can_send_answer=open_ and pending and answerable and not problem,
        can_edit_answer=open_ and answerable and (answer is None or pending),
        can_take_over=open_ and c.stage != "declined",
        can_not_now=open_,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> ReplyCard:
    return await card(session, user, await _owned(session, user, ref))


STATE_WORDS = {
    "answered": "This reply has already been answered.",
    "taken_over": "You took this conversation over, so Parley won't answer it.",
    "not_now": "This reply was closed without an answer.",
    "closed": "This conversation is closed.",
}


async def _open(session: AsyncSession, user: User, ref: Ref) -> Thread:
    t = await _owned(session, user, ref)
    await session.refresh(t.reply, with_for_update=True)
    if t.search.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    state = await replies.state_of(
        session, t.reply, t.candidate, await replies.answer_for(session, t.reply)
    )
    if state != "open":
        raise ActionRefused(STATE_WORDS[state])
    return t


def _text_args(args: Args) -> tuple[str | None, str | None]:
    subject_line = args.get("subject")
    body = args.get("body")
    if subject_line is not None and not isinstance(subject_line, str):
        raise BadArgs("The subject must be text.")
    if body is not None and not isinstance(body, str):
        raise BadArgs("The answer must be text.")
    return subject_line or None, body


def _answerable(t: Thread) -> None:
    if t.candidate.stage not in checks.ANSWERABLE_STAGES:
        words = checks.STAGE_WORDS.get(t.candidate.stage, t.candidate.stage)
        raise ActionRefused(f"{t.person.name} is {words}, so Parley won't answer them.")


async def _resolve(session: AsyncSession, t: Thread, answer: dict[str, bool]) -> None:
    d = await replies.reply_decision(session, t.reply)
    if d is not None and d.status == "open":
        await decisions.resolve(session, d, answer)
    elif d is None:
        # Nobody asked yet (Parley hadn't read it): record the recruiter's call all the same.
        made = await replies.ask_about_reply(
            session,
            t,
            replies.Reading(intent=t.reply.intent or "question", summary="", handoff=None),  # type: ignore[arg-type]
            await replies.answer_for(session, t.reply),
        )
        await decisions.resolve(session, made, answer)


async def edit_answer(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    t = await _open(session, user, ref)
    subject_line, body = _text_args(args)
    if subject_line is None and body is None:
        raise BadArgs("Send the new answer, the new subject, or both.")
    _answerable(t)
    await replies.save_answer(session, t, subject_line=subject_line, body=body, author="you")


async def send_answer(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    t = await _open(session, user, ref)
    subject_line, body = _text_args(args)
    if subject_line is not None or body is not None:
        _answerable(t)
        await replies.save_answer(session, t, subject_line=subject_line, body=body, author="you")
    answer = await replies.answer_for(session, t.reply)
    if answer is None:
        raise BadArgs("Write an answer first, or take over and reply yourself.")
    await session.refresh(answer, with_for_update=True)
    if answer.status == "approved":
        return
    if answer.status not in ("draft", "failed"):
        raise ActionRefused("This answer has already gone.")
    ctx = Context(answer, t.candidate, t.person, t.search, user)
    reason = await checks.problem(session, ctx)
    if reason:
        raise ActionRefused(reason)
    if answer.channel == "linkedin":
        await mark_sent(session, ctx)
    else:
        answer.status = "approved"
        answer.due_at = datetime.now(UTC)
        await record(
            session,
            user_id=user.id,
            actor="you",
            verb="message.approved",
            search_id=t.search.id,
            candidate_id=t.candidate.id,
            data={"message_id": str(answer.id), "label": "Answer"},
        )
    await _resolve(session, t, {"send": True})


async def take_over(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    t = await _open(session, user, ref)
    c, p = t.candidate, t.person
    if c.stage == "declined":
        raise ActionRefused(f"{p.name} is declined, so there's nothing to take over.")
    answer = await replies.answer_for(session, t.reply)
    if answer is not None and answer.status in ("draft", "failed", "approved"):
        answer.status = "cancelled"
    await _resolve(session, t, {"take_over": True})
    if "handed_off" in MOVES[c.stage]:
        await set_stage(session, c, "handed_off", actor="you", why="You took over", name=p.name)
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="reply.taken_over",
        search_id=t.search.id,
        candidate_id=c.id,
        data={"name": p.name},
    )


async def not_now(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    t = await _open(session, user, ref)
    answer = await replies.answer_for(session, t.reply)
    if answer is not None and answer.status in ("draft", "failed"):
        answer.status = "cancelled"
    await _resolve(session, t, {"send": False})


ACTIONS = {
    "send_answer": send_answer,
    "edit_answer": edit_answer,
    "take_over": take_over,
    "not_now": not_now,
}
