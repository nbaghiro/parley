"""The Writer's tools (`.docs/agent-runtime.md` section 4.3): read the thread, find and verify
email addresses, draft the next message, answer a reply, and read a reply's intent.

Each is a thin wrapper over the domain functions (`app.outreach`, `app.drafts`,
`app.replies`). There is no send tool: sending happens only in the candidate's workflow, after
the gate and the send checks.

A Writer run is about one candidate (`ctx.candidate_id`), and the runtime refuses ids of anyone
else. Run inline from the Planner to rewrite a draft (`ctx.inputs.rewrite` holds its id),
`draft_message` and `draft_answer` replace that draft's text in place, and the decision on it
stays open. Rewritten text that was already approved goes through the gate again
(`_gate_again`).
"""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import addresses, candidates, decisions, drafts, outreach, replies, signals
from app.activity import record
from app.agents import credits, guard
from app.agents.classify import classify
from app.agents.engine import JsonObject
from app.agents.runtime import AnyTool, Effect, RunContext, Tool, ToolFailed
from app.providers.findymail import email_finder
from app.providers.millionverifier import email_verifier
from app.providers.people import ProviderError
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.replies import Thread
from app.shapes import Channel, effective_rules
from app.stage import ENDED, ENDED_WORDS
from app.status import first_name
from app.tables import Candidate, Message, Person, Search, User


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CandidateInput(Input):
    candidate_id: str = Field(description="The candidate's id")


class DraftInput(Input):
    candidate_id: str = Field(description="The candidate's id")
    channel: Channel = Field(
        description="email for the sequence step's email, or linkedin for the step's LinkedIn "
        "note or InMail (also a note when there's no usable email address but there is a "
        "LinkedIn profile)"
    )
    subject: str = Field(
        "",
        description="The email's or InMail's subject line, up to 200 characters. Leave it empty "
        "for a LinkedIn note, and for a follow-up email to reply in the same thread",
    )
    body: str = Field(
        description="The message, without a sign-off block, postal address or unsubscribe line: "
        "Parley adds the footer. A LinkedIn note is at most 300 characters, an InMail 1,900"
    )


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
    confident: bool = Field(
        False,
        description="True only when the brief answers the question fully and nothing in the "
        "reply needs the recruiter's judgement",
    )


class ThreadInput(Input):
    candidate_id: str = Field(description="The candidate's id")
    limit: int = Field(20, description="How many recent messages, up to 50")


def _search(ctx: RunContext) -> Search:
    if ctx.search is None:
        raise ToolFailed("Messages belong to a search, and this run has none.")
    return ctx.search


async def _gating(ctx: RunContext) -> Search:
    """The run's search, locked, and the recruiter's rules as they are now: a gate decided on
    the rules the run started with could approve what the recruiter has since asked to review,
    and a change to the rules waits for this step to commit before it looks again."""
    search = _search(ctx)
    await ctx.session.flush()
    locked = await ctx.session.get(
        Search, search.id, with_for_update={"key_share": True}, populate_existing=True
    )
    user = await ctx.session.get(User, ctx.user.id, populate_existing=True)
    if locked is None or user is None:
        raise ToolFailed("This search no longer exists.")
    return locked


async def _candidate(ctx: RunContext, raw: str) -> tuple[Candidate, Person]:
    search = _search(ctx)
    try:
        candidate, person, owner = await candidates.owned(ctx.session, ctx.user, raw)
    except CardNotFound:
        raise ToolFailed(f"There's no candidate {raw} in this search.") from None
    if owner.id != search.id:
        raise ToolFailed(f"There's no candidate {raw} in this search.")
    return candidate, person


async def find_email(ctx: RunContext, args: CandidateInput) -> JsonObject:
    c, p = await _candidate(ctx, args.candidate_id)
    known = await addresses.next_for(ctx.session, c.id, p, datetime.now(UTC))
    if known is not None:
        status = outreach.email_status(known)
        return {"found": True, "email": known.email, "already_known": True, "email_status": status}
    finder = email_finder()
    if finder is None:
        raise ToolFailed(
            "Email finding isn't set up, so Parley can't look for an address. Write on LinkedIn "
            "if there's a profile."
        )
    ctx.status(f"Looking for {first_name(p.name)}'s email address")
    ctx.looked_up.add(p.id)
    try:
        answered, row = await outreach.find_email(ctx.session, p, finder)
    except ProviderError as e:
        raise ToolFailed(f"{e}. Try again later, or write on LinkedIn.") from None
    if answered:
        ctx.charge(1)
    return {"found": row is not None, "email": row.email if row else None}


async def verify_email(ctx: RunContext, args: CandidateInput) -> JsonObject:
    """Check the candidate's addresses in the order Parley uses them (`app.addresses`), until
    one is verified."""
    c, p = await _candidate(ctx, args.candidate_id)
    now = datetime.now(UTC)
    rows = [r for r in await addresses.choices(ctx.session, c.id, p) if r.status != "invalid"]
    if not rows:
        raise ToolFailed(f"There's no address for {first_name(p.name)} to verify. Call find_email.")
    verifier = email_verifier()
    if verifier is None:
        raise ToolFailed("Email verification isn't set up, so the address can't be checked.")
    unchecked = 0
    for n, row in enumerate(rows):
        if addresses.needs_verifying(row, now):
            if not await credits.has_left(ctx):
                unchecked = len(rows) - n
                await credits.ran_out(ctx)
                break
            ctx.status(f"Checking {row.email}")
            try:
                await outreach.verify_email(row, verifier, now)
            except ProviderError as e:
                raise ToolFailed(f"{e}. The address couldn't be checked right now.") from None
            ctx.charge(1)
        if row.status == "verified":
            break
    chosen = addresses.first_choice(rows, now)
    return {
        "email": chosen.email if chosen else None,
        "result": chosen.status if chosen else "invalid",
        "checked": [{"email": r.email, "result": r.status} for r in rows],
        **(
            {
                "not_checked": unchecked,
                "why": "The search used its provider credits before the rest could be checked. "
                "The recruiter has been asked whether to raise them.",
            }
            if unchecked
            else {}
        ),
    }


async def _gate_again(ctx: RunContext, c: Candidate, m: Message) -> None:
    """Rewritten text goes through the gate a fresh draft would (`drafts.would_ask`). An
    approved message stays approved only when nobody approved its old text and the gate would
    approve it alone, so the Guard reads the new text before it goes. Otherwise it goes back to
    a draft with a `message` decision, and nothing sends until the recruiter approves it."""
    if m.status != "approved":
        return
    search = await _gating(ctx)
    rules = effective_rules(ctx.user.rules, search.rules)
    alone = (
        m.channel == "email"
        and not outreach.is_final_note(m)
        and (outreach.is_answer(m) or outreach.step_number(m.key) is not None)
        and not await drafts.would_ask(ctx.session, rules, m)
    )
    if alone and not await drafts.approved_by_you(ctx.session, m):
        return
    m.status = "draft"
    await decisions.ask(
        ctx.session,
        user_id=ctx.user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(c.id),
        key=f"message:{m.key}:rewritten:{guard.digest(m.subject, m.body)}",
        search_id=search.id,
        candidate_id=c.id,
        message_id=m.id,
    )


async def _rewritten(
    ctx: RunContext, c: Candidate, p: Person, subject: str, body: str
) -> Message | None:
    """In a rewrite run, replace the text of the draft being rewritten. None otherwise."""
    if ctx.inputs.rewrite is None:
        return None
    m = await ctx.session.get(
        Message, ctx.inputs.rewrite, with_for_update=True, populate_existing=True
    )
    if m is None or m.candidate_id != c.id:
        raise ToolFailed("The draft being rewritten is for someone else.")
    if m.status not in outreach.PENDING:
        raise ToolFailed("That message has already gone, so it can't be rewritten.")
    try:
        m.subject, m.body = replies.check_text(
            m.channel,
            subject or m.subject or "",
            body,
            note=not outreach.is_answer(m),
            inmail=outreach.is_inmail(m),
        )
    except BadArgs as e:
        raise ToolFailed(str(e)) from None
    m.author = "parley"
    if m.status == "failed":
        m.status = "draft"
    await _gate_again(ctx, c, m)
    await record(
        ctx.session,
        user_id=ctx.user.id,
        actor="parley",
        verb="message.rewritten",
        search_id=c.search_id,
        candidate_id=c.id,
        run_id=ctx.run_id,
        data={"message_id": str(m.id), "name": p.name},
    )
    signals.queue(ctx.session, signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)})
    return m


async def _email_tried_first(
    ctx: RunContext, search: Search, c: Candidate, p: Person, channel: str
) -> None:
    """An email step falls back to LinkedIn only once Parley has looked for an address: a
    person with no address yet ("missing") hasn't been looked for, and PDL rarely has one."""
    if channel != "linkedin" or p.emails or p.id in ctx.looked_up or email_finder() is None:
        return
    rules = effective_rules(ctx.user.rules, search.rules)
    step = outreach.step_info(rules.sequence, await outreach.sent_steps(ctx.session, c.id))
    if step is not None and step.channel == "email":
        raise ToolFailed(
            f"This step is an email and {first_name(p.name)} has no address yet. Call find_email "
            "first, and write on LinkedIn only if it finds nothing."
        )


async def draft_message(ctx: RunContext, args: DraftInput) -> JsonObject:
    search = await _gating(ctx)
    c, p = await _candidate(ctx, args.candidate_id)
    rewritten = await _rewritten(ctx, c, p, args.subject, args.body)
    if rewritten is not None:
        return {"message_id": str(rewritten.id), "status": rewritten.status, "rewritten": True}
    await _email_tried_first(ctx, search, c, p, args.channel)
    try:
        message = await drafts.draft_step(
            ctx.session,
            ctx.user,
            search,
            c,
            p,
            channel=args.channel,
            subject_line=args.subject,
            body=args.body,
            run_id=ctx.run_id,
        )
        await drafts.gate(ctx.session, ctx.user, search, c, p, message)
    except (ActionRefused, BadArgs) as e:
        raise ToolFailed(str(e)) from None
    return {
        "message_id": str(message.id),
        "status": message.status,
        "due_at": message.due_at.isoformat() if message.due_at else None,
    }


async def _reply(ctx: RunContext, raw: str) -> Thread:
    search = _search(ctx)
    found = await replies.owned_reply(ctx.session, ctx.user, uuid.UUID(raw))
    if found is None or found.search.id != search.id:
        raise ToolFailed(f"There's no reply {raw} in this search.")
    return found


async def classify_reply(ctx: RunContext, args: ReplyInput) -> JsonObject:
    from app.agents.work import role_text, thread_of

    t = await _reply(ctx, args.reply_id)
    rules = effective_rules(ctx.user.rules, t.search.rules)
    reading, usage = await classify(
        ctx.llm,
        role=role_text(t.search.brief),
        candidate=t.person.name,
        thread=await thread_of(ctx.session, t.candidate, until=t.reply),
        reply=t.reply.body,
        rules=list(rules.handoff),
    )
    await ctx.spend("classify", usage)
    return {
        "intent": reading.intent,
        "summary": reading.summary,
        "handoff": reading.handoff,
        "stage": t.candidate.stage,
    }


async def read_thread(ctx: RunContext, args: ThreadInput) -> JsonObject:
    c, p = await _candidate(ctx, args.candidate_id)
    limit = max(1, min(50, args.limit))
    rows = (
        await ctx.session.scalars(
            select(Message)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .where(Candidate.person_id == p.id, Message.user_id == ctx.user.id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
    ).all()
    return {
        "candidate": p.name,
        "messages": [
            {
                "message_id": str(m.id),
                "this_search": m.candidate_id == c.id,
                "from": "candidate" if m.direction == "in" else "recruiter",
                "channel": m.channel,
                "status": m.status,
                "subject": m.subject or "",
                "body": m.body[:2000],
                "at": (m.sent_at or m.created_at).isoformat(),
            }
            for m in reversed(rows)
        ],
    }


async def draft_answer(ctx: RunContext, args: AnswerInput) -> JsonObject:
    t = await _reply(ctx, args.reply_id)
    answer = await replies.answer_for(ctx.session, t.reply)
    rewriting = ctx.inputs.rewrite
    if rewriting is not None and (answer is None or answer.id != rewriting):
        raise ToolFailed("The draft being rewritten isn't the answer to this reply.")
    if t.candidate.stage in ("handed_off", *ENDED):
        words = ENDED_WORDS.get(t.candidate.stage, "handed to the recruiter")
        raise ToolFailed(f"{t.person.name} is {words}, so Parley doesn't answer them.")
    try:
        message = await replies.save_answer(
            ctx.session,
            t,
            subject_line=args.subject or (answer.subject if answer else None),
            body=args.body,
            author="parley",
        )
    except (ActionRefused, BadArgs) as e:
        raise ToolFailed(str(e)) from None
    ctx.inputs.confident = args.confident
    if rewriting is not None:
        await record(
            ctx.session,
            user_id=ctx.user.id,
            actor="parley",
            verb="message.rewritten",
            search_id=t.search.id,
            candidate_id=t.candidate.id,
            run_id=ctx.run_id,
            data={"message_id": str(message.id), "name": t.person.name},
        )
    return {"answer_id": str(message.id), "status": message.status}


SPEND: frozenset[Effect] = frozenset({"write", "external", "spend"})

TOOLS: list[AnyTool] = [
    Tool(
        "read_thread",
        "Read everything sent to and received from this person, across searches, oldest first.",
        ThreadInput,
        read_thread,
        frozenset({"read"}),
        "candidate",
    ),
    Tool(
        "find_email",
        "Find an email address for the candidate with Findymail and add it beside any they have. "
        "Returns the address Parley would use, if there already is one. A lookup uses a "
        "provider credit.",
        CandidateInput,
        find_email,
        SPEND,
        "search",
    ),
    Tool(
        "verify_email",
        "Check the candidate's email addresses with MillionVerifier, personal first, until one "
        "is verified. The result is verified, risky (the domain accepts everything) or invalid "
        "(don't use it). Each address checked uses a provider credit.",
        CandidateInput,
        verify_email,
        SPEND,
        "search",
    ),
    Tool(
        "draft_message",
        "Save the next message in the candidate's sequence as a draft. Whether the recruiter "
        "approves it first depends on their autonomy level. Parley adds the footer with the "
        "recruiter's address and an unsubscribe link.",
        DraftInput,
        draft_message,
        frozenset({"write"}),
        "candidate",
    ),
    Tool(
        "draft_answer",
        "Save an answer to the candidate's reply, with how confident you are that it can go "
        "without the recruiter. Calling it again replaces the answer's text.",
        AnswerInput,
        draft_answer,
        frozenset({"write"}),
        "candidate",
    ),
    Tool(
        "classify_reply",
        "Read a reply: its intent, a one-line summary and the hand-off trigger it matches, if any.",
        ReplyInput,
        classify_reply,
        frozenset(),
        "candidate",
    ),
]
