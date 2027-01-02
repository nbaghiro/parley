"""The Planner's tools (`.docs/agent-runtime.md` section 4.1).

The Planner acts for the recruiter: each tool is a thin wrapper over the functions the API's
buttons call (`app.searches`, `app.cards`), so asking in chat has the same effect as pressing
the button, checked and recorded the same way. What has to outlive the turn goes to a workflow
as a signal, sent after the turn's transaction commits.

Most tools take an optional `search_id`. In a search's thread they default to that search; on
Today the Planner names the search, which it finds with `read_search`. The runtime has already
checked that every id in the input belongs to the run's recruiter.

No tool sends a message. `decide` approves a draft, and the candidate's workflow sends it after
its own checks.
"""

import json
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app import (
    activity,
    addresses,
    candidates,
    cards,
    decisions,
    people,
    resolving,
    searches,
    signals,
    stats,
)
from app.activity import record
from app.agents.brief import apply_draft, parse_brief
from app.agents.engine import JsonObject
from app.agents.runtime import AnyTool, Effect, RunContext, Tool, ToolFailed
from app.cards import draft as draft_card
from app.cards import needs as needs_card
from app.cards import people as people_card
from app.cards import person as person_card
from app.cards import plan
from app.cards import proposal as proposal_card
from app.cards import reply as reply_card
from app.cards import stats as stats_card
from app.cards.base import parse_ref
from app.decisions import DecisionRefused
from app.people import elsewhere_for
from app.providers import storage
from app.refusals import ActionRefused, BadArgs, CardNotFound
from app.resolving import Answer
from app.shapes import (
    EDITABLE,
    SEARCH_RULE_KEYS,
    AnswerIntent,
    Autonomy,
    Editable,
    FileRef,
    Source,
    Step,
    Trigger,
    brief_view,
    dump,
    effective_rules,
)
from app.status import first_name
from app.tables import Activity, Candidate, ClosedReason, Decision, Message, Person, Search

MIN_DESCRIPTION = 40
READ_LIMIT = 50
EXCERPT = 600

READ: frozenset[Effect] = frozenset({"read"})
WRITE_SIGNAL: frozenset[Effect] = frozenset({"write", "signal"})
NONE: frozenset[Effect] = frozenset()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


SEARCH_ID = Field(
    "",
    description="The search's id. Leave empty in a search's thread to mean that search; on "
    "Today, use an id from read_search",
)


class NoInput(Input):
    pass


class SearchInput(Input):
    search_id: str = SEARCH_ID


class PipelineInput(Input):
    search_id: str = SEARCH_ID
    filter: people_card.Filter = Field(
        "all",
        description="proposed (clear the line and wait for a decision), new, approved, skipped, "
        "contacted, declined, bounced or all",
    )
    limit: int = Field(20, description="How many people, best fit first, up to 50")


class PersonInput(Input):
    candidate_id: str = Field("", description="The candidate's id, from read_pipeline")
    name: str = Field("", description="Or the person's name, when you don't have the id")


class ActivityInput(Input):
    search_id: str = SEARCH_ID
    limit: int = Field(20, description="How many recent events, up to 50")


class DecisionsInput(Input):
    search_id: str = Field(
        "", description="Only this search's decisions; leave empty for every open decision"
    )
    kind: Literal["", "person", "message", "reply", "handoff", "proposal"] = Field(
        "", description="Only this kind; leave empty for every kind"
    )


class WriteBriefInput(Input):
    notes: str = Field(
        "",
        description="Anything the recruiter said about the role beyond the description itself",
    )


class SetSectionInput(Input):
    search_id: str = SEARCH_ID
    section: Editable
    value_json: str = Field(
        description=(
            "The section's whole new value as JSON, in the shape read_search returns it (85 for "
            "line, an object for role, a list of strings for guidance)"
        )
    )
    confirmed: bool = Field(
        False,
        description="True only when the recruiter asked for this change to a section they set",
    )


class SetRulesInput(Input):
    search_id: str = SEARCH_ID
    autonomy: Autonomy | None = Field(
        None,
        description="everything (the recruiter approves each person, message and answer), "
        "intros (each person and the first message) or autopilot (only exceptions)",
    )
    target: int | None = Field(None, description="How many people to keep in outreach, 1 to 200")
    sequence: list[Step] | None = Field(None, description="The outreach steps, day 0 first")
    answers: list[AnswerIntent] | None = Field(
        None, description="The reply intents Parley may answer alone"
    )
    handoff: list[Trigger] | None = Field(
        None, description="Situations where the recruiter takes over the conversation"
    )
    credits: int | None = Field(None, description="Provider credits this search may spend")


class PauseInput(Input):
    search_id: str = SEARCH_ID
    candidate_id: str = Field(
        "", description="Pause or resume only this person; leave empty for the whole search"
    )


class CloseInput(Input):
    search_id: str = SEARCH_ID
    reason: ClosedReason


class DecideInput(Input):
    decision_ids: list[str] = Field(description="The open decisions to resolve, up to 25")
    answer: Answer = Field(
        description="person: approve or skip. message: approve or discard (a LinkedIn note: "
        "mark_sent, once the recruiter has sent it, or discard; discarding an intro also "
        "skips the person). reply: send, take_over or not_now. handoff: handled. proposal: "
        "accept or dismiss. resume (the people a lifted exclusion stopped): resume or dismiss"
    )


class FindMoreInput(Input):
    search_id: str = SEARCH_ID
    hints: list[str] = Field(
        default_factory=list,
        description="Short criteria to look for, added to the brief's nice-to-haves (for "
        "people like someone: their title, company type or skills)",
    )


class RewriteInput(Input):
    message_id: str = Field(
        description="The draft to rewrite: a message's id, or the answer's id for a reply"
    )
    instructions: str = Field(
        "", max_length=1000, description="What the recruiter wants different, in their words"
    )


class ProposeInput(Input):
    search_id: str = SEARCH_ID
    change_json: str = Field(
        description="The change as a JSON object keyed by brief section (role, criteria, rubric, "
        "line, guidance) or search rule (autonomy, target, sequence, answers, handoff, credits)"
    )
    why: str = Field(max_length=400, description="One sentence on why, for the recruiter")


class ShowPeopleInput(Input):
    search_id: str = SEARCH_ID
    filter: people_card.Filter = Field("proposed", description="Which people, as read_pipeline")
    limit: int | None = Field(None, description="How many rows, up to 100; 20 when left out")


class CandidateInput(Input):
    candidate_id: str = Field(description="The candidate's id")


class MessageInput(Input):
    message_id: str = Field(description="The draft message's id")


class ReplyInput(Input):
    reply_id: str = Field(description="The id of the candidate's reply")


async def target(ctx: RunContext, search_id: str) -> Search:
    """The search a tool is about: the one named, or the thread's own."""
    if search_id.strip():
        found = await searches.owned(ctx.session, ctx.user, uuid.UUID(search_id.strip()))
        if found is None:
            raise ToolFailed(f"There's no search {search_id}.")
        return found
    if ctx.search is not None:
        return ctx.search
    raise ToolFailed(
        "This is the Today conversation, so name the search: read_search lists them with ids."
    )


def _excerpt(text: str, limit: int = EXCERPT) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _refused(e: Exception) -> ToolFailed:
    return ToolFailed(str(e) or "That can't be done right now.")


async def status_line(ctx: RunContext, search: Search) -> JsonObject:
    """Counts by stage and open decisions."""
    waiting = await ctx.session.scalar(
        select(func.count())
        .select_from(Decision)
        .where(Decision.search_id == search.id, Decision.status == "open")
    )
    return {
        "search_id": str(search.id),
        "title": search.title,
        "status": search.status,
        "by_stage": await candidates.by_stage(ctx.session, search),
        "open_decisions": int(waiting or 0),
    }


async def read_search(ctx: RunContext, args: SearchInput) -> JsonObject:
    if not args.search_id.strip() and ctx.search is None:
        rows = (
            await ctx.session.scalars(
                select(Search)
                .where(Search.user_id == ctx.user.id)
                .order_by(Search.created_at.desc())
                .limit(READ_LIMIT)
            )
        ).all()
        return {"searches": [await status_line(ctx, s) for s in rows]}
    search = await target(ctx, args.search_id)
    return {
        **await status_line(ctx, search),
        "brief": brief_view(search.brief),
        "missing": searches.missing(search.brief),
        "search_rules": dump(search.rules),
        "effective_rules": {
            k: v
            for k, v in dump(effective_rules(ctx.user.rules, search.rules)).items()
            if k in SEARCH_RULE_KEYS
        },
        "next_steps": await candidates.next_steps(ctx.session, search),
    }


async def _open_decisions(
    ctx: RunContext, candidate_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Decision]:
    if not candidate_ids:
        return {}
    rows = (
        await ctx.session.scalars(
            select(Decision).where(
                Decision.candidate_id.in_(candidate_ids), Decision.status == "open"
            )
        )
    ).all()
    return {d.candidate_id: d for d in rows if d.candidate_id is not None}


async def read_pipeline(ctx: RunContext, args: PipelineInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    brief = search.brief
    limit = max(1, min(READ_LIMIT, args.limit))
    found = (
        await ctx.session.execute(
            select(Candidate, Person)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id)
        )
    ).all()
    ids = [c.id for c, _ in found]
    sent = await addresses.sent_to(ctx.session, ids)
    emailed = await stats.contacted_among(ctx.session, ids)
    away = await elsewhere_for(ctx.session, [c for c, _ in found], approved=True)
    tz = ctx.user.rules.quiet_hours.tz
    rows = [
        (
            c,
            p,
            people_card.row(
                c,
                p,
                brief,
                ctx.user.rules,
                sent.get(c.id, []),
                contacted=c.id in emailed,
                held=away[c.id].note(p.name, tz) if c.id in away else None,
            ),
        )
        for c, p in found
    ]
    rows = [r for r in rows if people_card.matches(args.filter, r[2])]
    rows.sort(key=lambda r: (r[0].fit is None, -(r[0].fit or 0), r[1].name))
    rows = rows[:limit]
    open_ = await _open_decisions(ctx, [c.id for c, _, _ in rows])
    return {
        "search_id": str(search.id),
        "line": brief.line.value,
        "people": [
            {
                "candidate_id": str(c.id),
                "name": p.name,
                "title": r.title,
                "company": r.company,
                "stage": c.stage,
                "fit": c.fit,
                "proposed": r.proposed,
                "reason": r.reason,
                "paused": c.paused_at is not None,
                "next_step": dump(c.next_step) if c.next_step else None,
                "open_decision": {"id": str(d.id), "kind": d.kind}
                if (d := open_.get(c.id))
                else None,
            }
            for c, p, r in rows
        ],
    }


async def _person_by_name(ctx: RunContext, name: str) -> Person:
    words = name.strip()
    if not words:
        raise ToolFailed("Give the candidate's id or the person's name.")
    query = select(Person).where(
        Person.user_id == ctx.user.id, Person.name.icontains(words, autoescape=True)
    )
    if ctx.search is not None:
        in_search = select(Candidate.person_id).where(Candidate.search_id == ctx.search.id)
        here = (await ctx.session.scalars(query.where(Person.id.in_(in_search)).limit(3))).all()
        if len(here) == 1:
            return here[0]
    found = (await ctx.session.scalars(query.limit(3))).all()
    if not found:
        raise ToolFailed(f"There's nobody called {words} among the recruiter's people.")
    if len(found) > 1:
        names = ", ".join(p.name for p in found)
        raise ToolFailed(f"More than one person matches {words}: {names}. Ask which one.")
    return found[0]


async def read_person(ctx: RunContext, args: PersonInput) -> JsonObject:
    if args.candidate_id.strip():
        try:
            _, person, _ = await candidates.owned(ctx.session, ctx.user, args.candidate_id)
        except CardNotFound:
            raise ToolFailed(f"There's no candidate {args.candidate_id}.") from None
    else:
        person = await _person_by_name(ctx, args.name)
    found = (
        await ctx.session.execute(
            select(Candidate, Search)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.person_id == person.id)
            .order_by(Candidate.created_at)
        )
    ).all()
    by_id = {c.id: (c, s) for c, s in found}
    messages = (
        await ctx.session.scalars(
            select(Message)
            .where(Message.candidate_id.in_(list(by_id)))
            .order_by(Message.created_at)
            .limit(READ_LIMIT)
        )
    ).all()
    open_ = await _open_decisions(ctx, list(by_id))
    profile = person.profile
    return {
        "person_id": str(person.id),
        "name": person.name,
        "title": profile.title,
        "company": profile.company,
        "location": profile.location,
        "summary": _excerpt(profile.summary, 400),
        "emails": [
            {"email": r.email, "kind": r.kind, "status": r.status}
            for r in addresses.ordered(person.emails)
        ],
        "do_not_contact": person.do_not_contact,
        "in_searches": [
            {
                "candidate_id": str(c.id),
                "search_id": str(s.id),
                "search": s.title,
                "stage": c.stage,
                "fit": c.fit,
                "verdicts": dump(c.verdicts),
                "paused": c.paused_at is not None,
                "next_step": dump(c.next_step) if c.next_step else None,
                "open_decision": {"id": str(d.id), "kind": d.kind, "payload": d.payload}
                if (d := open_.get(c.id))
                else None,
            }
            for c, s in found
        ],
        "timeline": [
            {
                "message_id": str(m.id),
                "search": by_id[m.candidate_id][1].title,
                "direction": m.direction,
                "channel": m.channel,
                "status": m.status,
                "intent": m.intent,
                "subject": m.subject or "",
                "body": _excerpt(m.body),
                "at": (m.sent_at or m.created_at).isoformat(),
            }
            for m in messages
        ],
    }


async def read_activity(ctx: RunContext, args: ActivityInput) -> JsonObject:
    limit = max(1, min(READ_LIMIT, args.limit))
    query = select(Activity).where(
        Activity.user_id == ctx.user.id, Activity.verb != activity.RUN_FINISHED
    )
    if args.search_id.strip() or ctx.search is not None:
        search = await target(ctx, args.search_id)
        query = query.where(Activity.search_id == search.id)
    rows = (
        await ctx.session.scalars(query.order_by(Activity.created_at.desc()).limit(limit))
    ).all()
    texts = await activity.describe(ctx.session, rows)
    return {
        "events": [
            {"at": r.created_at.isoformat(), "by": r.actor, "what": texts[r.id]}
            for r in reversed(rows)
            if texts.get(r.id)
        ]
    }


async def decision_view(ctx: RunContext, d: Decision) -> JsonObject:
    name = None
    if d.candidate_id is not None:
        name = await ctx.session.scalar(
            select(Person.name)
            .join(Candidate, Candidate.person_id == Person.id)
            .where(Candidate.id == d.candidate_id)
        )
    title = await ctx.session.scalar(select(Search.title).where(Search.id == d.search_id))
    card_type, ref = decisions.card_of(d)
    channel = await resolving.channel_of(ctx.session, d)
    return {
        "decision_id": str(d.id),
        "kind": d.kind,
        "search_id": str(d.search_id) if d.search_id else None,
        "search": title,
        "candidate_id": str(d.candidate_id) if d.candidate_id else None,
        "person": name,
        "message_id": str(d.message_id) if d.message_id else None,
        "channel": channel,
        "answers": resolving.answers_for(d.kind, channel) if d.status == "open" else [],
        "payload": d.payload,
        "card": f"{card_type}:{ref}",
        "asked_at": d.created_at.isoformat(),
    }


async def read_decisions(ctx: RunContext, args: DecisionsInput) -> JsonObject:
    search_id = uuid.UUID(args.search_id) if args.search_id.strip() else None
    found = await decisions.needs(ctx.session, ctx.user.id, search_id=search_id)
    ids = [i.decision_id for i in found.items() if i.decision_id is not None]
    rows = (
        (await ctx.session.scalars(select(Decision).where(Decision.id.in_(ids)))).all()
        if ids
        else []
    )
    by_id = {d.id: d for d in rows}
    out = []
    for item in found.items():
        d = by_id.get(item.decision_id) if item.decision_id else None
        if d is None or (args.kind and d.kind != args.kind):
            continue
        out.append(await decision_view(ctx, d))
    failed = [
        {"connection": i.ref, "search": None} for i in found.groups["connections"] if not args.kind
    ]
    return {"open": out, "failed_connections": failed}


async def read_stats(ctx: RunContext, args: SearchInput) -> JsonObject:
    ref = await _stats_ref(ctx, args.search_id)
    card = await stats_card.load(ctx.session, ctx.user, parse_ref(ref))
    return stats_card.view(card)


async def _stats_ref(ctx: RunContext, search_id: str) -> str:
    if search_id.strip() or ctx.search is not None:
        return stats_card.ref_of_search(await target(ctx, search_id))
    return stats_card.ref_of_user(ctx.user)


def holds_description(f: storage.StoredFile) -> bool:
    """Whether a file the recruiter attached can be a brief's source: a CSV is a list of people,
    imported as people and kept out of the brief."""
    return f.content_type != "text/csv"


async def _holds_description(ctx: RunContext, ref: FileRef) -> bool:
    stored = await run_in_threadpool(storage.get, ctx.user.id, ref.key)
    return stored is not None and holds_description(stored)


async def write_brief(ctx: RunContext, args: WriteBriefInput) -> JsonObject:
    text = ctx.inputs.text.strip()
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
    files = [f for f in ctx.inputs.files if await _holds_description(ctx, f)]
    source = Source(
        kind="file" if files else "paste",
        text=ctx.inputs.source_text or text,
        file=files[0] if files else None,
    )

    search = ctx.search
    if search is None:
        search = await searches.create(
            ctx.session,
            ctx.user,
            draft.title.strip() or "New search",
            actor="parley",
            run_id=ctx.run_id,
        )
        ctx.search = search
    else:
        # The recruiter may have saved a section on the card while the description was being
        # read: write over the brief as it is now, and keep what they set.
        await searches.lock(ctx.session, search)
        if search.status == "closed":
            raise ToolFailed("This search is closed, so its plan can't change.")
    await ctx.spend("brief", parsed.usage)

    before = search.brief
    applied = apply_draft(before, draft, source)
    search.brief = applied.brief
    await people.adopt_source(ctx.session, search)
    await searches.withdraw_overtaken(ctx.session, search, applied.written)
    if any(
        getattr(before, key).value != getattr(applied.brief, key).value for key in searches.SCORED
    ):
        await searches.rescored(ctx.session, search)
    searches.follow_role_title(search, before, name=draft.title)
    await record(
        ctx.session,
        user_id=ctx.user.id,
        actor="parley",
        verb="brief.drafted",
        search_id=search.id,
        run_id=ctx.run_id,
        data={
            "written": list(applied.written),
            "kept": list(applied.kept),
            "source": source.kind,
        },
    )
    return {
        "search_id": str(search.id),
        "title": search.title,
        "brief": brief_view(search.brief),
        "missing": searches.missing(applied.brief),
        "written": applied.written,
        "kept_because_the_recruiter_set_them": applied.kept,
    }


async def set_brief_section(ctx: RunContext, args: SetSectionInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    try:
        value: JsonValue = json.loads(args.value_json)
    except json.JSONDecodeError as e:
        raise ToolFailed(f"value_json isn't valid JSON: {e.msg}") from None
    await searches.lock(ctx.session, search)
    current = search.brief
    if getattr(current, args.section).by == "you" and not args.confirmed:
        raise ToolFailed(
            f"The recruiter set {args.section} themselves. Change it only if they asked for "
            "this change, and then pass confirmed=true and tell them you changed it."
        )
    try:
        await searches.edit_section(
            ctx.session, search, args.section, value, by="parley", run_id=ctx.run_id
        )
    except (BadArgs, ActionRefused) as e:
        raise _refused(e) from None
    words = activity.SECTIONS.get(args.section, args.section)
    ctx.note_change(search, f"Changed the {words}.")
    return {"search_id": str(search.id), "brief": brief_view(search.brief)}


async def set_rules(ctx: RunContext, args: SetRulesInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    changes = args.model_dump(mode="json", exclude_none=True, exclude={"search_id"})
    if not changes:
        raise ToolFailed("Name at least one rule to change.")
    try:
        await searches.set_rules(ctx.session, search, changes, actor="parley", run_id=ctx.run_id)
    except (BadArgs, ActionRefused) as e:
        raise _refused(e) from None
    words = ", ".join(activity.RULE_FIELDS.get(k, k) for k in changes)
    ctx.note_change(search, f"Changed the {words}.")
    effective = dump(effective_rules(ctx.user.rules, search.rules))
    return {
        "search_id": str(search.id),
        "effective_rules": {k: v for k, v in effective.items() if k in SEARCH_RULE_KEYS},
    }


async def start_search(ctx: RunContext, args: SearchInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    try:
        await searches.start(ctx.session, search, actor="parley", run_id=ctx.run_id)
    except ActionRefused as e:
        raise _refused(e) from None
    ctx.note_change(search, "Started the search.")
    return {"search_id": str(search.id), "status": search.status}


async def _on_person(
    ctx: RunContext, candidate_id: str, verb: str
) -> tuple[Candidate, Person, Search]:
    """Run a person card action, the same one the person sheet's button runs."""
    c, p, s = await candidates.owned(ctx.session, ctx.user, candidate_id)
    try:
        await cards.act(
            ctx.session, ctx.user, verb, f"person:candidate:{c.id}", {}, run_id=ctx.run_id
        )
    except (ActionRefused, BadArgs) as e:
        raise _refused(e) from None
    return c, p, s


async def _person_action(ctx: RunContext, candidate_id: str, verb: str) -> JsonObject:
    c, p, s = await _on_person(ctx, candidate_id, verb)
    words = "Paused" if verb == "pause" else "Resumed"
    ctx.note_change(s, f"{words} {p.name}.")
    return {"candidate_id": str(c.id), "name": p.name, "paused": c.paused_at is not None}


async def send_now(ctx: RunContext, args: CandidateInput) -> JsonObject:
    c, p, s = await _on_person(ctx, args.candidate_id, "send_now")
    ctx.note_change(s, f"Asked for the next message to {p.name} to go now.")
    return {"candidate_id": str(c.id), "name": p.name, "sending": "now"}


async def pause(ctx: RunContext, args: PauseInput) -> JsonObject:
    if args.candidate_id.strip():
        return await _person_action(ctx, args.candidate_id, "pause")
    search = await target(ctx, args.search_id)
    try:
        await searches.pause(ctx.session, search, actor="parley", run_id=ctx.run_id)
    except ActionRefused as e:
        raise _refused(e) from None
    ctx.note_change(search, "Paused the search.")
    return {"search_id": str(search.id), "status": search.status}


async def resume(ctx: RunContext, args: PauseInput) -> JsonObject:
    if args.candidate_id.strip():
        return await _person_action(ctx, args.candidate_id, "resume")
    search = await target(ctx, args.search_id)
    try:
        await searches.resume(ctx.session, search, actor="parley", run_id=ctx.run_id)
    except ActionRefused as e:
        raise _refused(e) from None
    ctx.note_change(search, "Resumed the search.")
    return {"search_id": str(search.id), "status": search.status}


async def close_search(ctx: RunContext, args: CloseInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    await searches.close(ctx.session, search, args.reason, actor="parley", run_id=ctx.run_id)
    ctx.note_change(search, f"Closed the search ({args.reason}).")
    return {"search_id": str(search.id), "status": search.status, "reason": args.reason}


DONE_WORDS = {
    "approve": "Approved",
    "skip": "Skipped",
    "discard": "Discarded",
    "mark_sent": "Marked sent the note to",
    "send": "Sent the answer for",
    "take_over": "Took over",
    "not_now": "Closed without an answer",
    "handled": "Marked handled",
    "accept": "Accepted",
    "dismiss": "Dismissed",
    "resume": "Resumed",
}
MAX_DECIDE = 25


async def decide(ctx: RunContext, args: DecideInput) -> JsonObject:
    ids = list(dict.fromkeys(i.strip() for i in args.decision_ids if i.strip()))
    if not ids:
        raise ToolFailed("Name at least one decision.")
    if len(ids) > MAX_DECIDE:
        raise ToolFailed(f"Resolve up to {MAX_DECIDE} decisions at a time.")
    results: list[JsonObject] = []
    found: list[Decision] = []
    for raw in ids:
        d = await ctx.session.scalar(
            select(Decision).where(Decision.id == uuid.UUID(raw), Decision.user_id == ctx.user.id)
        )
        assert d is not None
        found.append(d)
    await resolving.hold(ctx.session, found)
    for d in found:
        view = await decision_view(ctx, d)
        try:
            async with ctx.session.begin_nested():
                await resolving.answer(ctx.session, ctx.user, d, args.answer, run_id=ctx.run_id)
        except (ActionRefused, BadArgs, CardNotFound, DecisionRefused) as e:
            results.append({**view, "done": False, "error": str(e)})
            continue
        results.append({**view, "done": True})
        if d.search_id is not None:
            search = await ctx.session.get(Search, d.search_id)
            if search is not None:
                who = view["person"] or "a suggestion"
                ctx.note_change(search, f"{DONE_WORDS[args.answer]} {who}.")
    done = sum(1 for r in results if r["done"])
    return {"resolved": done, "results": results}


async def find_more(ctx: RunContext, args: FindMoreInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    if search.status != "running":
        raise ToolFailed("The search isn't running, so it can't look for people. Start it first.")
    hints = [h.strip() for h in args.hints if h.strip()][:10]
    added: list[str] = []
    if hints:
        criteria = search.brief.criteria.value
        known = {n.lower() for n in criteria.nice}
        added = [h for h in hints if h.lower() not in known]
        if added:
            wider = dump(criteria.model_copy(update={"nice": [*criteria.nice, *added]}))
            try:
                await searches.edit_section(
                    ctx.session, search, "criteria", wider, by="parley", run_id=ctx.run_id
                )
            except (BadArgs, ActionRefused) as e:
                raise _refused(e) from None
    await record(
        ctx.session,
        user_id=ctx.user.id,
        actor="parley",
        verb="search.find_more",
        search_id=search.id,
        run_id=ctx.run_id,
        data={"hints": list(added)},
    )
    signals.queue(ctx.session, signals.search_workflow(search.id), "find_more", {"hints": added})
    ctx.note_change(search, "Asked for more people" + (f" ({', '.join(added)})." if added else "."))
    return {
        "search_id": str(search.id),
        "asked": True,
        "hints_added": added,
        "note": "The search looks for people now and posts in its thread if it finds anyone "
        "above the line.",
    }


async def rewrite_draft(ctx: RunContext, args: RewriteInput) -> JsonObject:
    """Run the Writer inline on one draft: it rewrites the text in place and any open decision
    on it stays open. An approved message goes through the gate again (`writer._gate_again`)."""
    from app.agents.work import rewrite

    m = await ctx.session.get(Message, uuid.UUID(args.message_id))
    assert m is not None
    if m.direction != "out":
        raise ToolFailed("That's a message the person sent. Give the id of the drafted answer.")
    if m.status not in ("draft", "approved", "failed"):
        raise ToolFailed("That message has already gone, so it can't be rewritten.")
    _, p, s = await candidates.owned(ctx.session, ctx.user, str(m.candidate_id))
    if s.status == "closed":
        raise ToolFailed("This search is closed, so its messages can't change.")
    before = (m.subject, m.body)
    ctx.status(f"Rewriting the message to {first_name(p.name)}")
    result = await rewrite(ctx, m, args.instructions)
    await ctx.session.refresh(m)
    rewritten = (m.subject, m.body) != before
    if rewritten:
        ctx.note_change(s, f"Rewrote the message to {p.name}.")
    return {
        "candidate": p.name,
        "message_id": str(m.id),
        "rewritten": rewritten,
        "message": {"subject": m.subject or "", "body": m.body, "status": m.status},
        "writer_status": result.status,
        "writer_note": result.text or result.error or "",
    }


async def propose(ctx: RunContext, args: ProposeInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    try:
        change: JsonValue = json.loads(args.change_json)
    except json.JSONDecodeError as e:
        raise ToolFailed(f"change_json isn't valid JSON: {e.msg}") from None
    if not isinstance(change, dict) or not change:
        raise ToolFailed("change_json is an object with at least one key.")
    unknown = sorted(set(change) - set(EDITABLE) - set(SEARCH_RULE_KEYS))
    if unknown:
        raise ToolFailed(f"{', '.join(unknown)} can't be proposed for a search.")
    if search.status == "closed":
        raise ToolFailed("This search is closed, so its plan can't change.")
    n = await ctx.session.scalar(
        select(func.count())
        .select_from(Decision)
        .where(Decision.workflow_id == signals.search_workflow(search.id))
    )
    d = await decisions.ask(
        ctx.session,
        user_id=ctx.user.id,
        kind="proposal",
        workflow_id=signals.search_workflow(search.id),
        key=f"chat:{ctx.run_id}:{n}",
        search_id=search.id,
        payload={"change": change, "why": " ".join(args.why.split())},
    )
    await record(
        ctx.session,
        user_id=ctx.user.id,
        actor="parley",
        verb="proposal.made",
        search_id=search.id,
        run_id=ctx.run_id,
        data={"decision_id": str(d.id)},
    )
    ctx.show(proposal_card.TYPE, proposal_card.ref_of(d))
    return {"decision_id": str(d.id), "shown": f"proposal:{proposal_card.ref_of(d)}"}


async def show_plan(ctx: RunContext, args: SearchInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    ctx.show(plan.TYPE, plan.ref_of(search))
    return {"shown": f"{plan.TYPE}:{plan.ref_of(search)}"}


async def show_people(ctx: RunContext, args: ShowPeopleInput) -> JsonObject:
    search = await target(ctx, args.search_id)
    limit = None if args.limit is None else max(1, min(people_card.MAX_LIMIT, args.limit))
    ref = people_card.ref_of(search, args.filter, limit)
    ctx.show(people_card.TYPE, ref)
    card = await people_card.load(ctx.session, ctx.user, parse_ref(ref))
    return {
        "shown": f"{people_card.TYPE}:{ref}",
        "total": card.total,
        "counts": card.counts.model_dump(),
    }


async def show_person(ctx: RunContext, args: CandidateInput) -> JsonObject:
    c, p, _ = await candidates.owned(ctx.session, ctx.user, args.candidate_id)
    ctx.show(person_card.TYPE, person_card.ref_of(c))
    return {"shown": f"{person_card.TYPE}:{person_card.ref_of(c)}", "name": p.name}


async def show_stats(ctx: RunContext, args: SearchInput) -> JsonObject:
    ref = await _stats_ref(ctx, args.search_id)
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


async def show_draft(ctx: RunContext, args: MessageInput) -> JsonObject:
    m = await ctx.session.get(Message, uuid.UUID(args.message_id))
    assert m is not None
    if m.direction != "out":
        raise ToolFailed(f"{args.message_id} is a reply, not a draft. Use show_reply.")
    if ctx.candidate_id is not None and m.candidate_id != ctx.candidate_id:
        raise ToolFailed("That message is to another candidate.")
    ref = draft_card.ref_of(m.id)
    ctx.show(draft_card.TYPE, ref)
    return {"shown": f"{draft_card.TYPE}:{ref}"}


async def show_reply(ctx: RunContext, args: ReplyInput) -> JsonObject:
    m = await ctx.session.get(Message, uuid.UUID(args.reply_id))
    assert m is not None
    if m.direction != "in":
        raise ToolFailed(f"{args.reply_id} isn't a reply from the person.")
    if ctx.candidate_id is not None and m.candidate_id != ctx.candidate_id:
        raise ToolFailed("That reply is from another candidate.")
    ref = reply_card.ref_of(m.id)
    ctx.show(reply_card.TYPE, ref)
    return {"shown": f"{reply_card.TYPE}:{ref}"}


TOOLS: list[AnyTool] = [
    Tool(
        "read_search",
        "Read a search: its status, brief, rules, counts by stage, open decisions and the next "
        "steps due soonest. On Today with no search_id, lists every search with its id.",
        SearchInput,
        read_search,
        READ,
    ),
    Tool(
        "read_pipeline",
        "Read the people in a search, best fit first: stage, fit, the reason, next step and any "
        "open decision with its id.",
        PipelineInput,
        read_pipeline,
        READ,
    ),
    Tool(
        "read_person",
        "Read one person: profile, every search they're in with stage and fit, their open "
        "decisions, and the timeline of everything sent and received.",
        PersonInput,
        read_person,
        READ,
    ),
    Tool(
        "read_activity",
        "Read what Parley and the recruiter did recently, for a search or across every search.",
        ActivityInput,
        read_activity,
        READ,
    ),
    Tool(
        "read_decisions",
        "Read the open decisions waiting on the recruiter, with their ids, kinds and who they're "
        "about, and any connection that stopped working.",
        DecisionsInput,
        read_decisions,
        READ,
    ),
    Tool(
        "read_stats",
        "Read the funnel, reply rate and 12-day trend: for a search, or on Today for every open "
        "search.",
        SearchInput,
        read_stats,
        READ,
    ),
    Tool(
        "write_brief",
        "Draft every section of the brief from the job description in the recruiter's latest "
        "message and any files attached to it, and save it. Creates the search when the "
        "conversation has none. Sections the recruiter set themselves are kept.",
        WriteBriefInput,
        write_brief,
        frozenset({"write"}),
    ),
    Tool(
        "set_brief_section",
        "Replace one section of a search's brief: role, objective, criteria, rubric, line or "
        "guidance (standing instructions the Writer follows).",
        SetSectionInput,
        set_brief_section,
        WRITE_SIGNAL,
    ),
    Tool(
        "set_rules",
        "Change how Parley runs a search: autonomy, target, sequence, the replies it may answer "
        "alone, hand-off triggers or the provider credit allowance.",
        SetRulesInput,
        set_rules,
        WRITE_SIGNAL,
    ),
    Tool(
        "start_search",
        "Start a search so Parley begins looking for people. Refuses when the brief is missing "
        "what sourcing needs, and says what.",
        SearchInput,
        start_search,
        WRITE_SIGNAL,
    ),
    Tool(
        "pause",
        "Pause a search, or one person in it. Nothing is sent or sourced until it's resumed.",
        PauseInput,
        pause,
        WRITE_SIGNAL,
    ),
    Tool(
        "resume",
        "Resume a paused search, or one paused person, from where it stopped.",
        PauseInput,
        resume,
        WRITE_SIGNAL,
    ),
    Tool(
        "close_search",
        "Close a search as filled or cancelled. Every sequence stops.",
        CloseInput,
        close_search,
        WRITE_SIGNAL,
    ),
    Tool(
        "send_now",
        "Send one person's next message now, as Send now on their sheet does: an approved "
        "email, the next step of their sequence or the check-in a not-now reply asked for goes "
        "without waiting for its day or the grace period. Quiet hours and the daily limit "
        "still hold: while either would hold the email it refuses, and says when it goes.",
        CandidateInput,
        send_now,
        WRITE_SIGNAL,
    ),
    Tool(
        "decide",
        "Resolve open decisions the recruiter named, the way the buttons on their cards do. "
        "Approving a draft doesn't send it: the person's sequence sends it after its checks.",
        DecideInput,
        decide,
        WRITE_SIGNAL,
    ),
    Tool(
        "find_more",
        "Ask a running search to look for more people now, optionally adding criteria hints.",
        FindMoreInput,
        find_more,
        WRITE_SIGNAL,
    ),
    Tool(
        "rewrite_draft",
        "Have the Writer rewrite one draft now, a message or an answer to a reply, with the "
        "recruiter's instructions. The text changes in place and its decision stays open; an "
        "approved message goes back for approval unless Parley would send it alone.",
        RewriteInput,
        rewrite_draft,
        frozenset({"write"}),
    ),
    Tool(
        "propose",
        "Suggest a change to a search for the recruiter to accept or dismiss, and show it.",
        ProposeInput,
        propose,
        frozenset({"write"}),
    ),
    Tool("show_plan", "Show a search's plan card in your reply.", SearchInput, show_plan, NONE),
    Tool(
        "show_people",
        "Show a search's people card in your reply, filtered and sorted by fit.",
        ShowPeopleInput,
        show_people,
        NONE,
    ),
    Tool(
        "show_person",
        "Show one person's card: profile, fit, timeline and next step.",
        CandidateInput,
        show_person,
        NONE,
    ),
    Tool(
        "show_stats",
        "Show the stats card: a search's, or on Today every open search's.",
        SearchInput,
        show_stats,
        NONE,
    ),
    Tool(
        "show_needs",
        "Show the needs card: what's waiting on the recruiter, with a count and a line each.",
        NoInput,
        show_needs,
        NONE,
    ),
    Tool(
        "show_draft", "Show a draft message's card in your reply.", MessageInput, show_draft, NONE
    ),
    Tool(
        "show_reply",
        "Show the reply card: the person's reply and the answer drafted for it.",
        ReplyInput,
        show_reply,
        NONE,
    ),
]
