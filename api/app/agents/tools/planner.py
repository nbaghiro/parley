"""The Planner's tools (plan section 7.3).

Each tool is a thin wrapper over the same functions the API's card actions call
(`app.cards.plan`), so an edit made by the Planner and one made on the card are logged and
validated the same way. M2 built the brief and thread tools. M3 adds the hand-overs to the
Sourcer: `import_candidates` and `show_people` (the Sourcer's own tools) and `find_people`, which
asks the source job to run now. `read_stats`, `show_stats` and `show_needs` arrive with their
cards in M6.
"""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.agents.brief import apply_draft, parse_brief
from app.agents.runtime import JsonObject, RunContext, Tool, ToolFailed
from app.agents.tools import sourcer
from app.cards import people, plan
from app.cards.base import ActionRefused, BadArgs
from app.log import subject, write_log
from app.providers.people import connections_for
from app.shapes import Brief, Source, dump
from app.tables import Message, Search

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


async def show_plan(ctx: RunContext, _: NoInput) -> JsonObject:
    search = _search(ctx)
    ctx.show(plan.TYPE, plan.ref_of(search))
    return {"shown": f"{plan.TYPE}:{plan.ref_of(search)}"}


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
]
