"""The Planner's tools (plan section 7.3).

Each tool is a thin wrapper over the same functions the API's card actions call
(`app.cards.plan`), so an edit made by the Planner and one made on the card are logged and
validated the same way. M2 built the brief and thread tools. M3 adds the hand-overs to the
Sourcer: `import_candidates` and `show_people` (the Sourcer's own tools) and `find_people`, which
asks the source job to run now. M4 adds `rewrite_draft`, the hand-over to the Writer when the
recruiter asks for a different version of a message. M5 adds `read_replies`, the replies in
this search still waiting on the recruiter, and `rewrite_answer`, which hands the answer to one
of them back to the Writer with the recruiter's instructions (`app.agents.answer.rewrite`).
M6 adds `read_stats`, `show_stats` and `show_needs` with their cards: in a search's conversation
they're about that search, and in the Today conversation (and the morning summary) about every
open search.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import candidates, outreach, replies
from app.agents.brief import apply_draft, parse_brief
from app.agents.runtime import JsonObject, RunContext, Tool, ToolFailed
from app.agents.tools import sourcer
from app.cards import draft, people, plan
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.cards.base import ActionRefused, BadArgs, CardNotFound, parse_ref
from app.cards.notice import DRAFT_RESET
from app.checks import SENDABLE_STAGES, STAGE_WORDS
from app.log import subject, write_log
from app.providers.people import connections_for
from app.shapes import Brief, Source, dump
from app.tables import Candidate, Message, Search

MIN_DESCRIPTION = 40


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(Input):
    pass


class WriteBriefInput(Input):
    notes: str = Field(
        "",
        description="Anything the recruiter said about the role beyond the description itself",
    )


class SetSectionInput(Input):
    section: plan.Editable
    value_json: str = Field(
        description=(
            "The section's whole new value as JSON, in the same shape read_brief returns it "
            "(for example 85 for line, or an object for role)"
        )
    )
    confirmed: bool = Field(
        False,
        description="True only when the recruiter asked for this change to a section they set",
    )


class ReadThreadInput(Input):
    limit: int = Field(20, description="How many recent messages to read, up to 50")


class RewriteInput(Input):
    candidate_id: str = Field(description="The candidate's id, from read_candidates")
    instructions: str = Field(
        "",
        max_length=1000,
        description="What the recruiter wants different, in their words",
    )


class ReadRepliesInput(Input):
    candidate_id: str = Field(
        "",
        description="Only this candidate's replies (an id from read_candidates); leave empty "
        "for every open reply in this search",
    )


class RewriteAnswerInput(Input):
    reply_id: str = Field(description="The reply's id, from read_replies")
    instructions: str = Field(
        "",
        max_length=1000,
        description="What the recruiter wants different about the answer, in their words",
    )


class ReadCandidatesInput(Input):
    limit: int = Field(20, description="How many candidates to read, best fit first, up to 50")


def _search(ctx: RunContext) -> Search:
    if ctx.search is None:
        raise ToolFailed(
            "There's no search in this conversation yet. Write a brief from a job description "
            "first."
        )
    return ctx.search


def _brief_view(search: Search) -> JsonObject:
    return {
        "search_id": str(search.id),
        "title": search.title,
        "status": search.status,
        "brief": dump(Brief.model_validate(search.brief)),
        "missing": plan.missing(Brief.model_validate(search.brief)),
    }


async def read_brief(ctx: RunContext, _: NoInput) -> JsonObject:
    return _brief_view(_search(ctx))


async def write_brief(ctx: RunContext, args: WriteBriefInput) -> JsonObject:
    text = str(ctx.inputs.get("text", "")).strip()
    if len(text) < MIN_DESCRIPTION:
        raise ToolFailed(
            "The recruiter's latest message has no job description. Ask them to paste it or "
            "attach the file."
        )
    if ctx.search is not None and ctx.search.status == "closed":
        raise ToolFailed("This search is closed, so its plan can't change.")
    ctx.status("Reading the job description")
    full = f"{text}\n\nRecruiter's notes: {args.notes}" if args.notes.strip() else text
    parsed = await parse_brief(ctx.llm, full)
    draft = parsed.draft
    files: list[str] = list(ctx.inputs.get("files", []))
    source = Source(
        kind="file" if files else "paste",
        text=str(ctx.inputs.get("source_text", text)),
        file=files[0] if files else None,
    )

    search = ctx.search
    if search is None:
        search = Search(user_id=ctx.user.id, title=draft.title.strip() or "New search")
        search.brief = dump(Brief())
        ctx.session.add(search)
        await ctx.session.flush()
        await ctx.session.refresh(search)
        await write_log(
            ctx.session,
            user_id=ctx.user.id,
            actor=ctx.role,
            verb="search.created",
            subject=subject("search", search.id),
            run_id=ctx.run_id,
            data={"title": search.title},
        )
        ctx.search = search
    else:
        # The recruiter may have saved a section on the card while the description was being
        # read: write over the brief as it is now, and keep what they set.
        await plan.lock(ctx.session, search)
        if search.status == "closed":
            raise ToolFailed("This search is closed, so its plan can't change.")
    await ctx.spend("brief", parsed.usage)

    applied = apply_draft(Brief.model_validate(search.brief), draft, source)
    search.brief = dump(applied.brief)
    if search.title.strip() in ("", "New search") and draft.title.strip():
        search.title = draft.title.strip()
    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="brief.drafted",
        subject=subject("search", search.id),
        run_id=ctx.run_id,
        data={"written": applied.written, "kept": applied.kept, "source": source.kind},
    )
    view = _brief_view(search)
    view["written"] = applied.written
    view["kept_because_the_recruiter_set_them"] = applied.kept
    return view


async def set_brief_section(ctx: RunContext, args: SetSectionInput) -> JsonObject:
    search = _search(ctx)
    try:
        value: Any = json.loads(args.value_json)
    except json.JSONDecodeError as e:
        raise ToolFailed(f"value_json isn't valid JSON: {e.msg}") from None
    await plan.lock(ctx.session, search)
    current = Brief.model_validate(search.brief)
    if getattr(current, args.section).by == "user" and not args.confirmed:
        raise ToolFailed(
            f"The recruiter set {args.section} themselves. Change it only if they asked for "
            "this change, and then pass confirmed=true and tell them you changed it."
        )
    if search.status == "closed":
        raise ToolFailed("This search is closed, so its plan can't change.")
    try:
        await plan.edit_section(
            ctx.session,
            ctx.user,
            search,
            args.section,
            value,
            by="planner",
            actor=ctx.role,
            run_id=ctx.run_id,
        )
    except BadArgs as e:
        raise ToolFailed(str(e)) from None
    return _brief_view(search)


async def start_search(ctx: RunContext, _: NoInput) -> JsonObject:
    search = _search(ctx)
    try:
        await plan.start(ctx.session, ctx.user, search, actor=ctx.role, run_id=ctx.run_id)
    except ActionRefused as e:
        raise ToolFailed(str(e)) from None
    return {"search_id": str(search.id), "status": search.status}


async def read_thread(ctx: RunContext, args: ReadThreadInput) -> JsonObject:
    limit = max(1, min(50, args.limit))
    where = (
        Message.search_id == ctx.search.id
        if ctx.search is not None
        else Message.search_id.is_(None)
    )
    rows = (
        await ctx.session.scalars(
            select(Message)
            .where(Message.user_id == ctx.user.id, Message.channel == "chat", where)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
    ).all()
    return {
        "messages": [
            {
                "speaker": m.speaker,
                "body": m.body,
                "cards": m.cards,
                "at": m.created_at.isoformat(),
            }
            for m in reversed(rows)
        ]
    }


async def read_candidates(ctx: RunContext, args: ReadCandidatesInput) -> JsonObject:
    search = _search(ctx)
    limit = max(1, min(50, args.limit))
    rows = await people.rows_for(ctx.session, search)
    return {
        "line": Brief.model_validate(search.brief).line.value,
        "counts": people.counts(rows).model_dump(),
        "candidates": [
            {
                "id": r.candidate_id,
                "name": r.name,
                "title": r.title,
                "company": r.company,
                "stage": r.stage,
                "fit": r.fit,
                "proposed": r.proposed,
                "reason": r.reason,
            }
            for r in rows[:limit]
        ],
    }


async def find_people(ctx: RunContext, _: NoInput) -> JsonObject:
    search = _search(ctx)
    if search.status != "live":
        raise ToolFailed(
            "The search isn't running, so Parley can't look for people yet. Start it first."
        )
    connected = await connections_for(ctx.session, ctx.user)
    await plan.lock(ctx.session, search)
    search.next_source_at = datetime.now(UTC)
    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="search.source_requested",
        subject=subject("search", search.id),
        run_id=ctx.run_id,
        data={},
    )
    return {
        "scheduled": True,
        "people_search_connected": bool(connected),
        "note": "The Sourcer runs within a minute and posts what it finds in this conversation."
        if connected
        else "No people search is connected, so the Sourcer can only score people already "
        "added. The recruiter can add a People Data Labs or Apollo key in Settings.",
    }


async def rewrite_draft(ctx: RunContext, args: RewriteInput) -> JsonObject:
    """Hand the candidate's next message back to the Writer with the recruiter's instructions:
    the message waiting to go (a draft, or an approved email that hasn't gone) is set aside,
    and a `draft.reset` row asks the write job to draft that step again."""
    search = _search(ctx)
    try:
        candidate, owner = await candidates.owned(ctx.session, ctx.user, args.candidate_id)
    except CardNotFound:
        raise ToolFailed(f"There's no candidate {args.candidate_id} in this search.") from None
    if owner.id != search.id:
        raise ToolFailed(f"There's no candidate {args.candidate_id} in this search.")
    first = candidate.name.split()[0] if candidate.name.split() else candidate.name
    if search.status != "live":
        raise ToolFailed("The search isn't running, so Parley doesn't write to anyone for it.")
    if candidate.stage not in SENDABLE_STAGES:
        words = STAGE_WORDS.get(candidate.stage, candidate.stage)
        raise ToolFailed(f"{candidate.name} is {words}, so Parley won't write to them.")
    brief = Brief.model_validate(search.brief)
    step = await outreach.sent_count(ctx.session, candidate.id)
    if outreach.step_info(brief, step) is None:
        raise ToolFailed(f"Every step of the sequence has gone to {first}.")
    waiting = await outreach.pending_for(ctx.session, candidate.id)
    replaced: str | None = None
    if waiting is not None:
        await ctx.session.refresh(waiting, with_for_update=True)
        if waiting.status not in outreach.PENDING:
            raise ToolFailed(f"The message to {first} has already gone, so it can't be rewritten.")
        replaced = str(waiting.id)
        await draft.discard_message(
            ctx.session,
            ctx.user,
            waiting,
            candidate,
            search,
            actor=ctx.role,
            why="The recruiter asked for a rewrite",
        )
        ctx.show(draft.TYPE, draft.ref_of(uuid.UUID(replaced)))
    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb=DRAFT_RESET,
        subject=subject("candidate", candidate.id),
        run_id=ctx.run_id,
        data={
            "search_id": str(search.id),
            "instructions": args.instructions.strip(),
            "replaced": replaced,
        },
    )
    return {
        "candidate": candidate.name,
        "step": step,
        "replaced_message_id": replaced,
        "note": "The Writer drafts the new version within a minute and posts it in this "
        "conversation.",
    }


# How many replies read_replies looks through, newest first.
REPLIES_READ = 50


def _excerpt(text: str, limit: int = 1000) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


async def read_replies(ctx: RunContext, args: ReadRepliesInput) -> JsonObject:
    """The replies in this search still waiting on the recruiter (state `open`), newest first,
    with what Parley read in each and the answer drafted for it."""
    search = _search(ctx)
    query = (
        select(Message, Candidate)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .where(
            Candidate.search_id == search.id,
            Message.user_id == ctx.user.id,
            Message.speaker == "candidate",
            Message.channel.in_(replies.REPLY_CHANNELS),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(REPLIES_READ)
    )
    if args.candidate_id.strip():
        try:
            only = uuid.UUID(args.candidate_id.strip())
        except ValueError:
            raise ToolFailed(f"{args.candidate_id} isn't a candidate id.") from None
        query = query.where(Candidate.id == only)
    out: list[JsonObject] = []
    for reply, c in (await ctx.session.execute(query)).all():
        answer = await replies.answer_for(ctx.session, reply)
        if await replies.state_of(ctx.session, reply, c, answer) != "open":
            continue
        read = await replies.classification(ctx.session, reply)
        out.append(
            {
                "reply_id": str(reply.id),
                "candidate_id": str(c.id),
                "candidate": c.name,
                "stage": c.stage,
                "channel": reply.channel,
                "received_at": (reply.sent_at or reply.created_at).isoformat(),
                "body": _excerpt(reply.body),
                "intent": reply.intent,
                "summary": str(read.data.get("summary") or "") if read else "",
                "from_someone_else": await replies.other_sender(ctx.session, reply),
                "answer": {
                    "subject": answer.subject or "",
                    "body": answer.body,
                    "status": answer.status,
                }
                if answer is not None
                else None,
            }
        )
    return {"open_replies": out}


async def rewrite_answer(ctx: RunContext, args: RewriteAnswerInput) -> JsonObject:
    """Hand the answer to an open reply in this search back to the Writer with the recruiter's
    instructions. The Writer runs now, inside this run, and replaces the answer's text the way
    the reply card's Edit does; the reply card joins this reply."""
    from app.agents.answer import rewrite

    search = _search(ctx)
    try:
        reply_id = uuid.UUID(args.reply_id)
    except ValueError:
        raise ToolFailed(f"{args.reply_id} isn't a reply id.") from None
    found = await replies.owned_reply(ctx.session, ctx.user, reply_id)
    if found is None or found[2].id != search.id:
        raise ToolFailed(f"There's no reply {args.reply_id} in this search.")
    reply, c, s = found
    first = replies.first_name(c.name)
    if s.status == "closed":
        raise ToolFailed("This search is closed, so its messages can't change.")
    answer = await replies.answer_for(ctx.session, reply)
    state = await replies.state_of(ctx.session, reply, c, answer)
    if state == "answered":
        raise ToolFailed(f"The answer to {first} has already been approved, so it can't change.")
    if state != "open":
        words = {
            "taken_over": "the recruiter took this conversation over",
            "not_now": "the recruiter closed it without an answer",
            "closed": "it's closed",
        }[state]
        raise ToolFailed(f"{first}'s reply isn't waiting for an answer: {words}.")
    if c.stage in ("declined", "handed_off"):
        words = "declined" if c.stage == "declined" else "handed to the recruiter"
        raise ToolFailed(f"{c.name} is {words}, so Parley doesn't answer them.")
    if reply.intent is None:
        if await replies.reading_failed(ctx.session, reply):
            raise ToolFailed(
                f"Parley couldn't read {first}'s reply. The recruiter can try Read again, or "
                "write the answer on the reply card."
            )
        raise ToolFailed(f"Parley is still reading {first}'s reply. Try again in a minute.")
    before = (answer.subject, answer.body) if answer is not None else None
    ctx.status(f"Rewriting the answer to {first}")
    result = await rewrite(ctx, reply, c, s, args.instructions)
    ctx.show("reply", f"message:{reply.id}")
    after = await replies.answer_for(ctx.session, reply)
    rewritten = after is not None and (after.subject, after.body) != before
    return {
        "candidate": c.name,
        "reply_id": str(reply.id),
        "rewritten": rewritten,
        "answer": {"subject": after.subject or "", "body": after.body, "status": after.status}
        if after is not None
        else None,
        "writer_status": result.status,
        "writer_note": result.text or result.error or "",
    }


async def show_plan(ctx: RunContext, _: NoInput) -> JsonObject:
    search = _search(ctx)
    ctx.show(plan.TYPE, plan.ref_of(search))
    return {"shown": f"{plan.TYPE}:{plan.ref_of(search)}"}


def _stats_ref(ctx: RunContext) -> str:
    if ctx.search is not None:
        return stats_card.ref_of_search(ctx.search)
    return stats_card.ref_of_user(ctx.user)


async def read_stats(ctx: RunContext, _: NoInput) -> JsonObject:
    ref = _stats_ref(ctx)
    card = await stats_card.load(ctx.session, ctx.user, parse_ref(ref))
    return stats_card.view(card)


async def show_stats(ctx: RunContext, _: NoInput) -> JsonObject:
    ref = _stats_ref(ctx)
    ctx.show(stats_card.TYPE, ref)
    return {"shown": f"{stats_card.TYPE}:{ref}"}


async def show_needs(ctx: RunContext, _: NoInput) -> JsonObject:
    ref = needs_card.ref_of(ctx.user, ctx.search.id if ctx.search is not None else None)
    card = await needs_card.load(ctx.session, ctx.user, parse_ref(ref))
    ctx.show(needs_card.TYPE, ref)
    return {
        "shown": f"{needs_card.TYPE}:{ref}",
        "total": card.total,
        "groups": [
            {"group": g.key, "label": g.label, "count": g.count, "line": g.line}
            for g in card.groups
            if g.count
        ],
    }


TOOLS = [
    Tool(
        "write_brief",
        "Draft every section of the search brief from the job description in the recruiter's "
        "latest message and any files attached to it, and save it. Creates the search when the "
        "conversation has none. Sections the recruiter set themselves are kept.",
        WriteBriefInput,
        write_brief,
    ),
    Tool(
        "read_brief",
        "Read the current search's title, status and brief, with who set each section.",
        NoInput,
        read_brief,
    ),
    Tool(
        "set_brief_section",
        "Replace one section of the brief with a new value.",
        SetSectionInput,
        set_brief_section,
    ),
    Tool(
        "start_search",
        "Start the search so Parley begins looking for people. Refuses when the brief is "
        "missing what sourcing needs, and says what.",
        NoInput,
        start_search,
    ),
    Tool(
        "read_thread",
        "Read the most recent messages in this conversation.",
        ReadThreadInput,
        read_thread,
    ),
    Tool(
        "read_candidates",
        "Read this search's candidates, best fit first, with their stage, fit and the reason.",
        ReadCandidatesInput,
        read_candidates,
    ),
    Tool(
        "show_plan",
        "Show the plan card for this search in your reply.",
        NoInput,
        show_plan,
    ),
    sourcer.IMPORT,
    Tool(
        "find_people",
        "Ask the Sourcer to look for new people for this live search now, on the recruiter's "
        "People Data Labs or Apollo key. Its results appear in this conversation shortly.",
        NoInput,
        find_people,
    ),
    sourcer.SHOW_PEOPLE,
    Tool(
        "rewrite_draft",
        "Ask the Writer for a new version of the candidate's next message, with the recruiter's "
        "instructions. Sets aside the message waiting to go, if any. The new draft appears in "
        "this conversation shortly.",
        RewriteInput,
        rewrite_draft,
    ),
    Tool(
        "read_replies",
        "Read the candidates' replies in this search that are still waiting on the recruiter, "
        "newest first, with what Parley read in each and the answer drafted for it.",
        ReadRepliesInput,
        read_replies,
    ),
    Tool(
        "rewrite_answer",
        "Ask the Writer for a new version of the answer to a candidate's reply, with the "
        "recruiter's instructions. The Writer rewrites it now and the reply card shows the new "
        "version. Only for a reply still waiting on the recruiter whose answer hasn't been "
        "approved.",
        RewriteAnswerInput,
        rewrite_answer,
    ),
    Tool(
        "read_stats",
        "Read the funnel (sourced, qualified, contacted, replied, interested, handed off), the "
        "reply rate, replies and sends per day for the last 12 days, and today's numbers: for "
        "this search, or in the Today conversation for every open search with a row each.",
        NoInput,
        read_stats,
    ),
    Tool(
        "show_stats",
        "Show the stats card (funnel, reply rate, 12-day trend) in your reply: this search's, "
        "or in the Today conversation every open search's.",
        NoInput,
        show_stats,
    ),
    Tool(
        "show_needs",
        "Show the needs card in your reply: what's waiting on the recruiter (replies, people to "
        "review, messages to approve, hand-offs, checks), with a count and one line each. "
        "Returns the counts.",
        NoInput,
        show_needs,
    ),
]
