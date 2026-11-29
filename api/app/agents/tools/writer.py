"""The Writer's tools (plan section 7.3): find and verify a work email, draft the next message,
and show it.

Each is a thin wrapper over the functions the draft card and the send job use
(`app.outreach`, `app.cards.draft`), so an address found by the Writer and one checked before a
send are logged the same way. There is no send tool: a draft waits for the recruiter's approval
on its card, and the worker sends it once the send checks pass.

Replies (M5): `classify_reply` returns what Parley read in a candidate's reply (the reply job
reads it before the Writer runs, so the intent and hand-off are already applied), `draft_answer`
saves the answer as a draft on the reply card, `hand_off` hands the conversation to the
recruiter, and `show_reply` shows the reply card. None of them sends: the recruiter sends the
answer from the card.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import candidates, outreach, replies
from app.agents.runtime import JsonObject, RunContext, Tool, ToolFailed
from app.cards import draft
from app.cards.base import ActionRefused, BadArgs, CardNotFound
from app.providers.findymail import email_finder
from app.providers.millionverifier import email_verifier
from app.providers.people import ProviderError
from app.tables import Candidate, Message, Search


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CandidateInput(Input):
    candidate_id: str = Field(description="The candidate's id")


class DraftInput(Input):
    candidate_id: str = Field(description="The candidate's id")
    channel: Literal["email", "linkedin"] = Field(
        description="email for the sequence step's email, or linkedin for a LinkedIn note (also "
        "when there's no usable work email but there is a LinkedIn profile)"
    )
    subject: str = Field(
        "",
        description="The email's subject line. Leave it empty for LinkedIn, and for a follow-up "
        "email to reply in the same thread",
    )
    body: str = Field(
        description="The message, without a sign-off block, postal address or unsubscribe line: "
        "Parley adds the footer. A LinkedIn note is at most 300 characters"
    )


class ShowDraftInput(Input):
    message_id: str = Field(description="The id draft_message returned")


class ReplyInput(Input):
    reply_id: str = Field(description="The id of the candidate's reply")


class AnswerInput(Input):
    reply_id: str = Field(description="The id of the candidate's reply")
    body: str = Field(
        description="The answer, without a sign-off block, postal address or unsubscribe line: "
        "Parley adds the footer"
    )
    subject: str = Field(
        "", description="Leave empty to answer in the same thread with the reply's subject"
    )


class HandOffInput(Input):
    reply_id: str = Field(description="The id of the candidate's reply")
    reason: str = Field(
        description="Why the recruiter should take it from here, as the hand-off rule reads or "
        "in a few plain words"
    )


def _search(ctx: RunContext) -> Search:
    if ctx.search is None:
        raise ToolFailed("Messages belong to a search, and this run has none.")
    return ctx.search


async def _candidate(ctx: RunContext, raw: str) -> Candidate:
    search = _search(ctx)
    try:
        candidate, owner = await candidates.owned(ctx.session, ctx.user, raw)
    except CardNotFound:
        raise ToolFailed(f"There's no candidate {raw} in this search.") from None
    if owner.id != search.id:
        raise ToolFailed(f"There's no candidate {raw} in this search.")
    return candidate


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


async def find_email(ctx: RunContext, args: CandidateInput) -> JsonObject:
    c = await _candidate(ctx, args.candidate_id)
    if c.email:
        status = await outreach.email_status(ctx.session, ctx.user.id, c)
        return {"found": True, "email": c.email, "already_known": True, "email_status": status}
    finder = email_finder()
    if finder is None:
        raise ToolFailed(
            "Email finding isn't set up, so Parley can't look for an address. Write on LinkedIn "
            "if there's a profile."
        )
    ctx.status(f"Looking for {_first(c.name)}'s work email")
    try:
        email = await outreach.find_email(
            ctx.session, ctx.user, c, finder, actor=ctx.role, run_id=ctx.run_id
        )
    except ProviderError as e:
        raise ToolFailed(f"{e}. Try again later, or write on LinkedIn.") from None
    return {"found": email is not None, "email": email}


async def verify_email(ctx: RunContext, args: CandidateInput) -> JsonObject:
    c = await _candidate(ctx, args.candidate_id)
    if not c.email:
        raise ToolFailed(f"There's no address for {_first(c.name)} to verify. Call find_email.")
    verifier = email_verifier()
    if verifier is None:
        raise ToolFailed("Email verification isn't set up, so the address can't be checked.")
    ctx.status(f"Checking {c.email}")
    try:
        verification = await outreach.verify_email(
            ctx.session, ctx.user, c, verifier, actor=ctx.role, run_id=ctx.run_id
        )
    except ProviderError as e:
        raise ToolFailed(f"{e}. The address couldn't be checked right now.") from None
    return {"email": c.email, "result": verification.result}


async def draft_message(ctx: RunContext, args: DraftInput) -> JsonObject:
    search = _search(ctx)
    c = await _candidate(ctx, args.candidate_id)
    try:
        message = await draft.create(
            ctx.session,
            ctx.user,
            search,
            c,
            channel=args.channel,
            subject_line=args.subject,
            body=args.body,
            actor=ctx.role,
            run_id=ctx.run_id,
        )
    except (ActionRefused, BadArgs) as e:
        raise ToolFailed(str(e)) from None
    return {
        "message_id": str(message.id),
        "status": message.status,
        "due_at": message.due_at.isoformat() if message.due_at else None,
    }


async def show_draft(ctx: RunContext, args: ShowDraftInput) -> JsonObject:
    search = _search(ctx)
    try:
        message_id = uuid.UUID(args.message_id)
    except ValueError:
        raise ToolFailed(f"{args.message_id} isn't a message id.") from None
    found = await ctx.session.scalar(
        select(Message.id).where(
            Message.id == message_id,
            Message.user_id == ctx.user.id,
            Message.search_id == search.id,
            Message.channel.in_(outreach.OUTBOUND_CHANNELS),
        )
    )
    if found is None:
        raise ToolFailed(f"There's no draft {args.message_id} in this search.")
    ctx.show(draft.TYPE, draft.ref_of(message_id))
    return {"shown": f"{draft.TYPE}:{draft.ref_of(message_id)}"}


async def _reply(ctx: RunContext, raw: str) -> tuple[Message, Candidate, Search]:
    search = _search(ctx)
    try:
        reply_id = uuid.UUID(raw)
    except ValueError:
        raise ToolFailed(f"{raw} isn't a reply id.") from None
    found = await replies.owned_reply(ctx.session, ctx.user, reply_id)
    if found is None or found[2].id != search.id:
        raise ToolFailed(f"There's no reply {raw} in this search.")
    return found


async def classify_reply(ctx: RunContext, args: ReplyInput) -> JsonObject:
    reply, c, _ = await _reply(ctx, args.reply_id)
    row = await replies.classification(ctx.session, reply)
    if row is None:
        raise ToolFailed("This reply hasn't been read yet.")
    return {
        "intent": row.data.get("intent"),
        "summary": row.data.get("summary"),
        "handoff": row.data.get("handoff"),
        "stage": c.stage,
    }


async def draft_answer(ctx: RunContext, args: AnswerInput) -> JsonObject:
    reply, c, s = await _reply(ctx, args.reply_id)
    answer = await replies.answer_for(ctx.session, reply)
    if c.stage in ("declined", "handed_off"):
        words = "declined" if c.stage == "declined" else "handed to the recruiter"
        raise ToolFailed(f"{c.name} is {words}, so Parley doesn't answer them.")
    try:
        message = await replies.save_answer(
            ctx.session,
            ctx.user,
            reply,
            c,
            s,
            subject_line=args.subject or (answer.subject if answer else None),
            body=args.body,
            actor=ctx.role,
            run_id=ctx.run_id,
        )
    except (ActionRefused, BadArgs) as e:
        raise ToolFailed(str(e)) from None
    return {"answer_id": str(message.id), "status": message.status}


async def hand_off(ctx: RunContext, args: HandOffInput) -> JsonObject:
    reply, c, s = await _reply(ctx, args.reply_id)
    reason = " ".join(args.reason.split())[:200] or "Needs you"
    moved = await replies.hand_off(
        ctx.session, ctx.user, c, s, reason=reason, actor=ctx.role, reply=reply, run_id=ctx.run_id
    )
    if not moved and c.stage != "handed_off":
        raise ToolFailed(f"{c.name} is {c.stage}, so they can't be handed over.")
    return {"handed_off": True, "stage": c.stage}


async def show_reply(ctx: RunContext, args: ReplyInput) -> JsonObject:
    reply, _, _ = await _reply(ctx, args.reply_id)
    ref = f"message:{reply.id}"
    ctx.show("reply", ref)
    return {"shown": f"reply:{ref}"}


TOOLS = [
    Tool(
        "find_email",
        "Find the candidate's work email with Findymail and save it on the candidate. Returns "
        "the address already known, if there is one.",
        CandidateInput,
        find_email,
    ),
    Tool(
        "verify_email",
        "Check the candidate's work email with MillionVerifier: verified, risky (the domain "
        "accepts everything) or invalid (don't use it).",
        CandidateInput,
        verify_email,
    ),
    Tool(
        "draft_message",
        "Save the next message in the candidate's sequence as a draft for the recruiter to "
        "approve. Parley adds the footer with the recruiter's address and an unsubscribe link.",
        DraftInput,
        draft_message,
    ),
    Tool(
        "show_draft",
        "Show the draft card for a message in your reply.",
        ShowDraftInput,
        show_draft,
    ),
    Tool(
        "classify_reply",
        "What Parley read in a candidate's reply: the intent, a one-line summary and the "
        "hand-off rule it matched, if any.",
        ReplyInput,
        classify_reply,
    ),
    Tool(
        "draft_answer",
        "Save an answer to a candidate's reply as a draft for the recruiter to send from the "
        "reply card. Calling it again replaces the draft's text.",
        AnswerInput,
        draft_answer,
    ),
    Tool(
        "hand_off",
        "Hand the conversation to the recruiter: Parley stops answering this person and the "
        "recruiter replies themselves.",
        HandOffInput,
        hand_off,
    ),
    Tool(
        "show_reply",
        "Show the reply card (the candidate's reply and the answer drafted for it) in your reply.",
        ReplyInput,
        show_reply,
    ),
]
