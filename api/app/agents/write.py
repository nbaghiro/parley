"""A writing run (plan sections 7.3 and 8): the Writer drafts a candidate's next message.

The write job in the worker picks up candidates who need their next message drafted:

- the candidate is `approved` (the intro) or `contacted` (a follow-up) on a live search;
- nothing to them is waiting to go (no draft or approved message);
- the sequence has a step left (sent messages are fewer than the brief's `sequence`);
- the Writer hasn't already been asked for this step since the candidate's stage last changed
  or the recruiter asked for another try (`draft.reset`, from a notice's Draft again or the
  Planner's `rewrite_draft` when the recruiter asks for a different version in chat).

Claiming writes a `draft.requested` log row for the step, which takes the candidate out of the
due set, then `write(candidate_id, step)` runs after the claim commits, so a run that takes a
minute never holds the candidate's row lock. Approving a candidate is all it takes: the next
worker tick drafts the intro, and each send leads to the next step being drafted (approved
straight away under `intro_only`, for its day).

The run gives the Writer the candidate, the step and what was already sent. It finds and
verifies a work email when the step is an email, drafts the message and shows the draft card;
the reply is posted in the search's conversation as a `writer` message. When it can't draft
(no way to reach the person, a provider down, the model failing), a notice with Draft again is
posted instead, and nothing is retried on its own. When the recruiter asked for another try, the
trigger says so (`<asked>`, with their instructions for a rewrite).

Discarding a draft on its card doesn't ask for a new one: discarding means "don't send this".
The recruiter asks for another version in the conversation, and the Planner hands it over.

A search that has used today's token allowance waits for tomorrow; a notice says so once a day.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, String, cast, exists, func, literal, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import outreach, scoring
from app.agents.llm import default_llm
from app.agents.reply import context_block
from app.agents.roles import WRITER
from app.agents.runtime import (
    AgentLLM,
    Msg,
    RunContext,
    RunFinished,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    day_start,
    run_agent,
)
from app.cards import notice
from app.db import get_sessionmaker
from app.log import subject, write_log
from app.settings import get_settings
from app.shapes import Brief, Profile, Rules
from app.tables import Candidate, Log, Message, Search, User

REQUESTED = "draft.requested"
DAILY_LIMIT = (
    "Parley has used today's allowance for this search, so it will write the next messages "
    "tomorrow."
)


def due_query() -> Select[Any]:
    """Candidates whose next message needs drafting (see the module docstring)."""
    sent_msg, pending_msg = aliased(Message), aliased(Message)
    changed, requested = aliased(Log), aliased(Log)
    sent = (
        select(func.count())
        .select_from(sent_msg)
        .where(
            sent_msg.candidate_id == Candidate.id,
            sent_msg.channel.in_(outreach.OUTBOUND_CHANNELS),
            sent_msg.speaker != "candidate",
            sent_msg.status == "sent",
            outreach.not_answer(sent_msg),
        )
        .correlate(Candidate)
        .scalar_subquery()
    )
    pending = exists().where(
        pending_msg.candidate_id == Candidate.id,
        pending_msg.channel.in_(outreach.OUTBOUND_CHANNELS),
        pending_msg.speaker != "candidate",
        pending_msg.status.in_(outreach.PENDING),
        outreach.not_answer(pending_msg),
    )
    steps = func.coalesce(func.jsonb_array_length(Search.brief["sequence"]["value"]), 2)
    subj = literal("candidate:") + cast(Candidate.id, String)
    since = (
        select(func.max(changed.created_at))
        .where(changed.subject == subj, changed.verb.in_(("stage.changed", notice.DRAFT_RESET)))
        .correlate(Candidate)
        .scalar_subquery()
    )
    asked = exists().where(
        requested.subject == subj,
        requested.verb == REQUESTED,
        requested.data["step"].astext == cast(sent, String),
        requested.created_at > func.coalesce(since, literal_column("'-infinity'::timestamptz")),
    )
    return (
        select(Candidate)
        .join(Search, Search.id == Candidate.search_id)
        .where(
            Search.status == "live",
            Candidate.stage.in_(("approved", "contacted")),
            ~pending,
            sent < steps,
            ~asked,
        )
        .order_by(Candidate.created_at, Candidate.id)
    )


async def _noticed_today(
    session: AsyncSession, user: User, search: Search, kind: str, tz: str
) -> bool:
    found = await session.scalar(
        select(Log.id)
        .where(
            Log.user_id == user.id,
            Log.verb == notice.RAISED,
            Log.subject == subject("search", search.id),
            Log.data["kind"].astext == kind,
            Log.created_at >= day_start(tz),
        )
        .limit(1)
    )
    return found is not None


async def post_notice(
    session: AsyncSession,
    user: User,
    search: Search,
    *,
    level: notice.Level,
    text: str,
    kind: str,
    fix: notice.FixVerb | None = None,
    body: str = "",
    cards: list[dict[str, str]] | None = None,
    run_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
    actor: str = WRITER.name,
) -> Message:
    """A notice in the search's conversation, as a `writer` message."""
    raised = await notice.raise_notice(
        session,
        user,
        level=level,
        text=text,
        fix=fix,
        search_id=search.id,
        actor=actor,
        run_id=run_id,
        data={"kind": kind, **(data or {})},
    )
    row = Message(
        user_id=user.id,
        search_id=search.id,
        channel="chat",
        speaker=WRITER.speaker,
        body=body,
        cards=[*(cards or []), {"type": notice.TYPE, "ref": notice.ref_of(raised)}],
    )
    session.add(row)
    await session.flush()
    return row


async def claim(session: AsyncSession, candidate: Candidate) -> uuid.UUID | None:
    """Record that the Writer is asked for the candidate's next step, in the claim's
    transaction. Returns None (and asks for nothing) when the search's allowance for today is
    spent."""
    search = await session.get(Search, candidate.search_id)
    user = await session.get(User, search.user_id) if search else None
    if search is None or user is None:
        return None
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    if await daily_tokens(session, user, search, tz) >= get_settings().search_daily_tokens:
        if not await _noticed_today(session, user, search, "writer_daily_limit", tz):
            await post_notice(
                session, user, search, level="warning", text=DAILY_LIMIT, kind="writer_daily_limit"
            )
        return None
    step = await outreach.sent_count(session, candidate.id)
    await write_log(
        session,
        user_id=user.id,
        actor="worker",
        verb=REQUESTED,
        subject=subject("candidate", candidate.id),
        data={"step": step, "search_id": str(search.id)},
    )
    return candidate.id


def _met(c: Candidate, brief: Brief) -> list[dict[str, str]]:
    lines = scoring.lines(scoring.verdicts_of(c.verdicts), brief.rubric.value)
    return [{"line": x.line, "evidence": x.evidence} for x in lines if x.result == "met"]


async def trigger_text(
    session: AsyncSession, user: User, search: Search, c: Candidate, step: outreach.StepInfo
) -> str:
    brief = Brief.model_validate(search.brief)
    profile = Profile.model_validate(c.profile)
    status = await outreach.email_status(session, user.id, c)
    candidate = {
        "id": str(c.id),
        "name": c.name,
        "title": profile.title,
        "company": profile.company,
        "location": profile.location,
        "years": profile.years,
        "summary": profile.summary[:600],
        "skills": profile.skills[:12],
        "career": [
            {"title": x.title, "company": x.company, "from": x.from_, "to": x.to}
            for x in profile.career[:4]
        ],
        "email": c.email,
        "email_status": status,
        "linkedin": c.linkedin,
        "fit": scoring.score(c.stage, c.verdicts, brief).fit,
        "met": _met(c, brief),
    }
    role = brief.role.value
    sent = (
        await session.scalars(
            select(Message)
            .where(*outreach.outbound(c.id), Message.status == "sent")
            .order_by(Message.sent_at)
        )
    ).all()
    history = [
        {
            "channel": m.channel,
            "subject": m.subject,
            "body": m.body,
            "sent_at": m.sent_at.isoformat() if m.sent_at else None,
        }
        for m in sent
    ]
    first_name = user.name.split()[0] if user.name.split() else user.name
    what = "the intro" if step.number == 0 else f"follow-up {step.number} of {step.total - 1}"
    asked = await asked_again(session, user, c)
    return "\n".join(
        [
            f"Write {what} to {c.name}, a candidate the recruiter approved.",
            "<role>"
            + json.dumps(
                {
                    "title": role.title,
                    "company": role.company,
                    "location": role.location,
                    "salary": role.salary,
                    "recruiter": first_name,
                }
            )
            + "</role>",
            f"<candidate>{json.dumps(candidate)}</candidate>",
            "<step>"
            + json.dumps(
                {
                    "number": step.number,
                    "of": step.total,
                    "day": step.day,
                    "channel": step.channel,
                    "label": step.label,
                }
            )
            + "</step>",
            f"<sent>{json.dumps(history)}</sent>",
            *([f"<asked>{json.dumps(asked)}</asked>"] if asked else []),
        ]
    )


async def asked_again(session: AsyncSession, user: User, c: Candidate) -> dict[str, Any] | None:
    """The recruiter's latest request for another try at this candidate's message (a notice's
    Draft again, or a rewrite asked for in chat), if it came after the candidate's stage last
    changed. Its instructions are in the recruiter's words."""
    subj = subject("candidate", c.id)
    changed = await session.scalar(
        select(func.max(Log.created_at)).where(
            Log.user_id == user.id, Log.subject == subj, Log.verb == "stage.changed"
        )
    )
    reset = await session.scalar(
        select(Log)
        .where(Log.user_id == user.id, Log.subject == subj, Log.verb == notice.DRAFT_RESET)
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )
    if reset is None or (changed is not None and reset.created_at <= changed):
        return None
    return {
        "again": True,
        "after_failure": bool(reset.data.get("notice_id")),
        "instructions": str(reset.data.get("instructions") or ""),
    }


async def write(
    candidate_id: uuid.UUID, step: int, *, llm: AgentLLM | None = None
) -> uuid.UUID | None:
    """Run the Writer for the candidate's step `step`. Returns the id of the conversation
    message it posted, if any."""
    model = llm or default_llm()
    async with get_sessionmaker()() as session:
        c = await session.get(Candidate, candidate_id)
        search = await session.get(Search, c.search_id) if c else None
        user = await session.get(User, search.user_id) if search else None
        if c is None or search is None or user is None:
            return None
        info = outreach.step_info(Brief.model_validate(search.brief), step)
        if (
            info is None
            or search.status != "live"
            or c.stage not in ("approved", "contacted")
            or await outreach.sent_count(session, c.id) != step
            or await outreach.pending_for(session, c.id) is not None
        ):
            return None

        run_id = uuid.uuid4()
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=run_id,
            role=WRITER.name,
            llm=model,
            commit_steps=True,
            inputs={"candidate_id": str(c.id), "step": step},
        )
        system = [
            SystemBlock(WRITER.system, cache=True),
            SystemBlock(context_block(user, search, datetime.now(UTC)), cache=True),
        ]
        history: list[Msg] = [UserText(await trigger_text(session, user, search, c, info))]
        body: list[str] = []
        finished: RunFinished | None = None
        async for event in run_agent(
            ctx, system=system, history=history, tools=list(WRITER.tools), effort=WRITER.effort
        ):
            if isinstance(event, TextDelta):
                body.append(event.text)
            elif isinstance(event, RunFinished):
                finished = event

        text = "".join(body).strip()
        # A draft the Writer saved but didn't show still goes in the reply.
        written = (
            await session.scalars(
                select(Log.subject).where(Log.run_id == run_id, Log.verb == "draft.written")
            )
        ).all()
        for subj in written:
            ctx.show("draft", subj)
        drafted = any(card["type"] == "draft" for card in ctx.cards)
        status = finished.status if finished else "error"
        if drafted:
            posted = Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker=WRITER.speaker,
                body=text,
                cards=list(ctx.cards),
            )
            session.add(posted)
            await session.flush()
        else:
            await session.refresh(c)
            first = c.name.split()[0] if c.name.split() else c.name
            what = "an intro" if step == 0 else "the next follow-up"
            posted = await post_notice(
                session,
                user,
                search,
                level="warning",
                text=f"Parley couldn't draft {what} for {first}. Check how to reach them, then "
                "try again.",
                kind="draft_failed",
                fix="draft_again",
                body=text if status == "done" else "",
                cards=list(ctx.cards),
                run_id=run_id,
                data={"candidate_id": str(c.id), "step": step, "status": status},
            )
        await write_log(
            session,
            user_id=user.id,
            actor=WRITER.name,
            verb="write.finished",
            subject=subject("candidate", c.id),
            run_id=run_id,
            data={
                "status": status,
                "step": step,
                "drafted": drafted,
                "search_id": str(search.id),
                "message_id": str(posted.id),
            },
        )
        await session.commit()
        return posted.id
