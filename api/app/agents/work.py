"""The agents' work outside chat, as functions a workflow activity calls
(`.docs/agent-runtime.md` section 2):

- `source_round(search_id)`: the Sourcer finds and scores people for one round; each new
  candidate at or above the fit line is asked about or approved (`app.candidates.propose`).
  The Sourcer never writes in the thread: this function posts one templated update when the
  round found people above the line or the credits ran out.
- `write_step(candidate_id)`: the Writer drafts the candidate's next step (keyed `step:{n}`),
  and the gate asks the recruiter or approves it (`app.drafts.gate`).
- `read_reply(reply_id)`: the reply is classified (a structured call), a question or not-now
  gets a drafted answer, and what the reply says is acted on (`app.replies.apply_reading`).
- `rewrite(...)`: the Writer rewrites one draft inline, from the Planner's run, as a sub-run
  with its own run id and the Planner's as its parent.

Workers run in clean contexts: the role prompt and `worker_context` (the brief with its
guidance, the effective rules and the exclusions), never the search's thread.

Each opens its own session and commits what it did; each is safe to run again, because every
write is keyed.
"""

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, get_args

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import outreach, replies, scoring, signals, turns
from app.activity import RUN_FINISHED
from app.agents import card_text
from app.agents.classify import classify
from app.agents.llm import default_llm
from app.agents.roles import REWRITE, SOURCER, WRITER, Role
from app.agents.runtime import (
    AgentLLM,
    LLMError,
    Msg,
    RunContext,
    RunFinished,
    RunStatus,
    SystemBlock,
    TextDelta,
    UserText,
    daily_tokens,
    run_agent,
)
from app.cards import people as people_card
from app.cards import proposal as proposal_card
from app.db import get_sessionmaker
from app.providers.people import people_search
from app.replies import Thread
from app.settings import get_settings
from app.shapes import (
    SEARCH_RULE_KEYS,
    Brief,
    CardRef,
    Intent,
    Profile,
    Rules,
    dump,
    effective_rules,
)
from app.tables import Activity, Candidate, Decision, Message, Person, Search, User

log = logging.getLogger("parley.agents")
BATCH = 25
THREAD_LIMIT = 20


SKIPS_SHOWN = 10


async def worker_context(session: AsyncSession, user: User, search: Search, role: Role) -> str:
    """What a worker sees besides its trigger: the brief (with its guidance), the effective
    rules and the recruiter's exclusions. The Sourcer also sees who was skipped recently."""
    brief = Brief.model_validate(search.brief)
    rules = effective_rules(user.rules, search.rules)
    view = dump(brief)
    view["source"] = {"kind": brief.source.value.kind}
    lines = [
        "# The search",
        f'"{search.title}" (id {search.id}), status {search.status}.',
        "Brief: " + json.dumps(view, sort_keys=True),
        "Guidance from the recruiter: " + json.dumps(brief.guidance.value),
        "Rules: "
        + json.dumps(
            {k: v for k, v in dump(rules).items() if k in SEARCH_RULE_KEYS}, sort_keys=True
        ),
        "Never contact: " + json.dumps(dump(rules.exclude), sort_keys=True),
    ]
    if role is SOURCER:
        skipped = (
            await session.execute(
                select(Person.name, Person.profile)
                .join(Candidate, Candidate.person_id == Person.id)
                .where(Candidate.search_id == search.id, Candidate.stage == "skipped")
                .order_by(Candidate.created_at.desc())
                .limit(SKIPS_SHOWN)
            )
        ).all()
        recent = [
            {
                "title": (profile or {}).get("title", ""),
                "company": (profile or {}).get("company", ""),
            }
            for _, profile in skipped
        ]
        lines.append("Recently skipped by the recruiter: " + json.dumps(recent))
    return "\n".join(lines)


async def _run(
    ctx: RunContext, role: Role, user: User, search: Search, trigger: str, tools: list[Any]
) -> tuple[str, RunFinished | None]:
    system = [
        SystemBlock(role.system, cache=True),
        SystemBlock(await worker_context(ctx.session, user, search, role), cache=True),
    ]
    history: list[Msg] = [UserText(trigger)]
    body: list[str] = []
    finished: RunFinished | None = None
    async for event in run_agent(
        ctx, system=system, history=history, tools=tools, effort=role.effort
    ):
        if isinstance(event, TextDelta):
            body.append(event.text)
        elif isinstance(event, RunFinished):
            finished = event
    return card_text.strip("".join(body)), finished


# --- sourcing --------------------------------------------------------------------------------


def source_trigger(search: Search, connected: list[str], backlog: list[str]) -> str:
    lines = [f'Look for people for the search "{search.title}" and score them.']
    if connected:
        lines.append(f"People search: available ({', '.join(connected)}).")
    else:
        lines.append("People search: not available, so only score the people listed below.")
    if backlog:
        lines.append(f"Not scored yet: {', '.join(backlog)}")
    else:
        lines.append("Everyone already in the search is scored.")
    return "\n".join(lines)


async def unscored(session: AsyncSession, search: Search, limit: int) -> list[Candidate]:
    rows = await session.scalars(
        select(Candidate)
        .where(
            Candidate.search_id == search.id,
            Candidate.stage == "new",
            func.jsonb_array_length(Candidate.verdicts) == 0,
        )
        .order_by(Candidate.created_at, Candidate.id)
        .limit(limit)
    )
    return list(rows.all())


def round_line(search: Search, scored: dict[str, str]) -> str:
    asked = sum(1 for v in scored.values() if v == "asked")
    approved = sum(1 for v in scored.values() if v == "approved")
    waiting = sum(1 for v in scored.values() if v == "waiting")
    n = len(scored)
    found = f"Scored {'1 new person' if n == 1 else f'{n} new people'} for {search.title}"
    later = (
        f" {waiting} more reached your line. I'll start on them when the pipeline has room."
        if waiting
        else ""
    )
    if approved and not asked:
        return f"{found}. {approved} reached your line, and I've started on them.{later}"
    if not asked:
        return f"{found}.{later}"
    above = f"{asked} {'is' if asked == 1 else 'are'} above your line and waiting for you"
    if approved:
        return f"{found}. {above}, and I've started on {approved} more.{later}"
    return f"{found}. {above}.{later}"


async def post_round(
    session: AsyncSession, ctx: RunContext, search: Search, key: str | None
) -> uuid.UUID | None:
    """The round's update in the search's thread, if it found anything worth saying."""
    posted: uuid.UUID | None = None
    scored: dict[str, str] = ctx.inputs.get("scored", {})
    if any(v in ("asked", "approved", "waiting") for v in scored.values()):
        asked = any(v == "asked" for v in scored.values())
        round_turn = await turns.write_turn(
            session,
            user_id=search.user_id,
            search_id=search.id,
            speaker="parley",
            kind="update",
            body=round_line(search, scored),
            cards=[
                CardRef(
                    type=people_card.TYPE,
                    ref=people_card.ref_of(search, "proposed" if asked else "approved"),
                )
            ],
            key=key,
            run_id=ctx.run_id,
        )
        posted = round_turn.id
    for decision_id in ctx.inputs.get("proposals", []):
        d = await session.get(Decision, uuid.UUID(decision_id))
        if d is None:
            continue
        turn = await turns.write_turn(
            session,
            user_id=search.user_id,
            search_id=search.id,
            speaker="parley",
            kind="update",
            body="This search has used its provider credits, so I've stopped looking for people "
            "until you decide whether to raise the allowance.",
            cards=[CardRef(type=proposal_card.TYPE, ref=proposal_card.ref_of(d))],
            key=f"proposal:{d.id}",
            run_id=ctx.run_id,
        )
        posted = posted or turn.id
    return posted


# What a sourcing round's run keeps on its ledger row, so a retry of the round carries on.
ROUND_CARRY = ("round", "searched", "scored", "proposals")


@dataclass
class Earlier:
    """What earlier attempts at a sourcing round got through, from their ledger rows."""

    searched: bool = False
    scored: dict[str, str] | None = None
    proposals: list[str] | None = None


async def earlier_attempts(session: AsyncSession, search: Search, key: str) -> Earlier:
    """A round's activity can be retried after a run that died part way (the worker stopped,
    the activity timed out). Every committed step of that run is on its ledger row, keyed by
    the round."""
    rows = await session.scalars(
        select(Activity.data).where(
            Activity.search_id == search.id,
            Activity.verb == RUN_FINISHED,
            Activity.data["round"].astext == key,
        )
    )
    found = Earlier()
    for data in rows.all():
        found.searched = found.searched or bool(data.get("searched"))
        if data.get("scored"):
            found.scored = {**(found.scored or {}), **data["scored"]}
        for decision_id in data.get("proposals") or []:
            found.proposals = found.proposals or []
            if decision_id not in found.proposals:
                found.proposals.append(decision_id)
    return found


async def source_round(
    search_id: uuid.UUID, *, llm: AgentLLM | None = None, key: str | None = None
) -> uuid.UUID | None:
    """One sourcing round. Returns the id of the update it posted in the search's thread, if
    any. `key` makes the round safe to run again (the search workflow passes the round's key):
    the update is posted once, and a retry after an attempt that died part way doesn't search
    People Data Labs again when that attempt already had (the credits were spent and are on
    its ledger row). It scores whoever that attempt added and left unscored, and its update
    counts the people the earlier attempt proposed too."""
    model = llm or default_llm("source")
    async with get_sessionmaker()() as session:
        search = await session.get(Search, search_id)
        if search is None or search.status != "running":
            return None
        user = await session.get(User, search.user_id)
        if user is None or user.paused_at is not None:
            return None
        tz = Rules.model_validate(user.rules).quiet_hours.tz
        if await daily_tokens(session, user, tz) >= get_settings().daily_tokens:
            return None
        earlier = await earlier_attempts(session, search, key) if key else Earlier()
        waiting = await unscored(session, search, BATCH)
        connected = ["People Data Labs"] if people_search(user) and not earlier.searched else []
        unposted = earlier.scored or earlier.proposals
        if not connected and not waiting and not unposted:
            return None
        run_id = uuid.uuid4()
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=run_id,
            role=SOURCER.name,
            llm=model,
            commit_steps=True,
            carry=ROUND_CARRY if key else (),
        )
        if key:
            ctx.inputs.update(
                round=key, searched=earlier.searched, searched_before=earlier.searched
            )
        if earlier.scored:
            ctx.inputs["scored"] = dict(earlier.scored)
        if earlier.proposals:
            ctx.inputs["proposals"] = list(earlier.proposals)
        if connected or waiting:
            trigger = source_trigger(search, connected, [str(c.id) for c in waiting])
            await _run(ctx, SOURCER, user, search, trigger, list(SOURCER.tools))
        posted = await post_round(session, ctx, search, key)
        await session.commit()
        await signals.deliver(session)
        return posted


# --- writing a step --------------------------------------------------------------------------


def _met(c: Candidate, brief: Brief) -> list[dict[str, str]]:
    lines = scoring.lines(scoring.verdicts_of(c.verdicts), brief.rubric.value)
    return [{"line": x.line, "evidence": x.evidence} for x in lines if x.result == "met"]


async def write_trigger(
    session: AsyncSession,
    user: User,
    search: Search,
    c: Candidate,
    p: Person,
    step: outreach.StepInfo,
    instructions: str = "",
    *,
    current: Message | None = None,
) -> str:
    brief = Brief.model_validate(search.brief)
    profile = Profile.model_validate(p.profile)
    candidate = {
        "id": str(c.id),
        "name": p.name,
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
        "email": p.email,
        "email_status": outreach.email_status(p),
        "linkedin": p.linkedin,
        "fit": c.fit,
        "met": _met(c, brief),
    }
    role = brief.role.value
    sent = (
        await session.scalars(
            select(Message)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                outreach.steps_only(),
                Message.status == "sent",
            )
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
    asked: dict[str, Any] | None = (
        {"again": True, "after_failure": False, "instructions": instructions}
        if instructions or current is not None
        else None
    )
    if asked is not None and current is not None:
        asked["current"] = {
            "message_id": str(current.id),
            "channel": current.channel,
            "subject": current.subject or "",
            "body": current.body,
        }
    return "\n".join(
        [
            f"Write {what} to {p.name}, a candidate the recruiter approved.",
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


async def write_step(
    candidate_id: uuid.UUID, *, llm: AgentLLM | None = None, instructions: str = ""
) -> uuid.UUID | None:
    """Draft the candidate's next step. Returns the message id, or None when nothing was
    drafted (the sequence is done, the candidate can't be written to, or the Writer failed).
    Safe to run again: a step that's already drafted is returned, not drafted twice."""
    model = llm or default_llm("write")
    async with get_sessionmaker()() as session:
        found = (
            await session.execute(
                select(Candidate, Person, Search, User)
                .join(Person, Person.id == Candidate.person_id)
                .join(Search, Search.id == Candidate.search_id)
                .join(User, User.id == Candidate.user_id)
                .where(Candidate.id == candidate_id)
            )
        ).first()
        if found is None:
            return None
        c, p, search, user = found
        rules = effective_rules(user.rules, search.rules)
        number = await outreach.sent_steps(session, c.id)
        info = outreach.step_info(rules.sequence, number)
        if info is None or search.status != "running" or c.stage not in ("approved", "contacted"):
            return None
        pending = await outreach.pending_for(session, c.id)
        if pending is not None:
            # Run again after a run that drafted this step (the activity was retried after it
            # committed): that draft is the answer, not "nothing was drafted".
            return pending.id if pending.key == outreach.step_key(number) else None
        run_id = uuid.uuid4()
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=run_id,
            role=WRITER.name,
            llm=model,
            commit_steps=True,
            candidate_id=c.id,
            inputs={"candidate_id": str(c.id), "step": number},
        )
        trigger = await write_trigger(session, user, search, c, p, info, instructions)
        await _run(ctx, WRITER, user, search, trigger, list(WRITER.tools))
        drafted = await session.scalar(
            select(Message.id).where(
                Message.candidate_id == c.id, Message.key == outreach.step_key(number)
            )
        )
        await session.commit()
        await signals.deliver(session)
        return drafted


# --- reading a reply -------------------------------------------------------------------------


async def thread_of(session: AsyncSession, c: Candidate, *, until: Message) -> list[dict[str, str]]:
    """The emails and notes with the person up to the reply, oldest first."""
    rows = (
        await session.scalars(
            select(Message)
            .where(
                Message.candidate_id == c.id,
                Message.created_at <= until.created_at,
                Message.id != until.id,
                (Message.direction == "in") | (Message.status == "sent"),
            )
            .order_by(Message.created_at.desc())
            .limit(THREAD_LIMIT)
        )
    ).all()
    return [
        {
            "from": "candidate" if m.direction == "in" else "recruiter",
            "channel": m.channel,
            "subject": m.subject or "",
            "body": m.body[:2000],
        }
        for m in reversed(rows)
    ]


def role_text(brief: Brief) -> str:
    role = brief.role.value
    at = f" at {role.company}" if role.company else ""
    where = f", {role.location}" if role.location else ""
    return f"{role.title or 'A role'}{at}{where}"


def answer_trigger(
    user: User,
    brief: Brief,
    t: Thread,
    reading: replies.Reading,
    thread: list[dict[str, str]],
    *,
    asked: dict[str, Any] | None = None,
) -> str:
    role = brief.role.value
    c, p, reply = t.candidate, t.person, t.reply
    profile = Profile.model_validate(p.profile)
    first_name = user.name.split()[0] if user.name.split() else user.name
    lead = (
        f"The recruiter asked for a new version of the answer to {p.name}'s reply. Write it "
        "with draft_answer, then show the reply card."
        if asked is not None
        else f"{p.name} replied"
        + (" on LinkedIn" if reply.channel == "linkedin" else "")
        + ". Draft the answer for the recruiter to send, or hand it over."
    )
    return "\n".join(
        [
            lead,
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
            "<candidate>"
            + json.dumps(
                {
                    "id": str(c.id),
                    "name": p.name,
                    "title": profile.title,
                    "company": profile.company,
                    "stage": c.stage,
                    "fit": c.fit,
                }
            )
            + "</candidate>",
            f"<thread>{json.dumps(thread)}</thread>",
            "<reply>"
            + json.dumps(
                {
                    "id": str(reply.id),
                    "channel": "linkedin" if reply.channel == "linkedin" else "email",
                    "subject": reply.subject or "",
                    "body": reply.body,
                    "intent": reading.intent,
                    "summary": reading.summary,
                }
            )
            + "</reply>",
            *([f"<asked>{json.dumps(asked)}</asked>"] if asked is not None else []),
        ]
    )


ANSWERED_INTENTS = frozenset({"question", "not_now"})


async def read_reply(
    reply_id: uuid.UUID, *, llm: AgentLLM | None = None, quiet: bool = False
) -> str | None:
    """Read a reply and act on it. Returns what happened (`app.replies.apply_reading`'s
    outcome), or None when the reply is gone or couldn't be read. `quiet`: Parley has stopped
    working with the person, so nothing is drafted and only an opt-out or decline is acted on."""
    model = llm or default_llm("write")
    async with get_sessionmaker()() as session:
        reply = await session.get(Message, reply_id)
        user = await session.get(User, reply.user_id) if reply else None
        t = await replies.owned_reply(session, user, reply_id) if user and reply else None
        if reply is None or user is None or t is None:
            return None
        brief = Brief.model_validate(t.search.brief)
        rules = effective_rules(user.rules, t.search.rules)
        thread = await thread_of(session, t.candidate, until=reply)
        try:
            reading, _ = await classify(
                model,
                role=role_text(brief),
                candidate=t.person.name,
                thread=thread,
                reply=reply.body,
                rules=list(rules.handoff),
            )
        except (LLMError, ValueError) as e:
            log.warning("reading reply %s failed: %s", reply_id, e)
            await replies.ask_about_reply(
                session,
                t,
                replies.Reading(intent="question", summary="", handoff=None),
                None,
            )
            await session.commit()
            await signals.deliver(session)
            return None
        answer = None
        if (
            not quiet
            and reading.intent in ANSWERED_INTENTS
            and not reading.handoff
            and t.candidate.stage not in ("declined", "handed_off")
            and t.search.status != "closed"
        ):
            ctx = RunContext(
                session=session,
                user=user,
                search=t.search,
                run_id=uuid.uuid4(),
                role=WRITER.name,
                llm=model,
                candidate_id=t.candidate.id,
                inputs={"reply_id": str(reply.id), "candidate_id": str(t.candidate.id)},
            )
            trigger = answer_trigger(user, brief, t, reading, thread)
            await _run(ctx, WRITER, user, t.search, trigger, list(WRITER.tools))
            answer = await replies.answer_for(session, reply)
            if answer is not None and bool(ctx.inputs.get("confident")):
                reading = replies.Reading(
                    reading.intent, reading.summary, reading.handoff, confident=True
                )
        outcome = await replies.apply_reading(session, user, t, reading, answer=answer, quiet=quiet)
        await session.commit()
        await signals.deliver(session)
        return outcome


@dataclass(frozen=True)
class Rewritten:
    status: RunStatus
    # What the Writer said about the new version, for the Planner to pass on.
    text: str
    tokens: int
    error: str | None


async def _answer_trigger(
    session: AsyncSession, user: User, t: Thread, current: Message, instructions: str
) -> str:
    brief = Brief.model_validate(t.search.brief)
    thread = await thread_of(session, t.candidate, until=t.reply)
    d = await replies.reply_decision(session, t.reply)
    intent: Intent = next(
        (known for known in get_args(Intent) if known == t.reply.intent), "question"
    )
    reading = replies.Reading(
        intent=intent,
        summary=str((d.payload or {}).get("summary") or "") if d else "",
        handoff=None,
    )
    asked: dict[str, Any] = {
        "again": True,
        "instructions": instructions.strip(),
        "current": {"subject": current.subject or "", "body": current.body},
    }
    return answer_trigger(user, brief, t, reading, thread, asked=asked)


async def rewrite(outer: RunContext, message: Message, instructions: str) -> Rewritten:
    """Run the Writer on one draft with the recruiter's instructions, inside the Planner's run:
    same session and model, its own run id with the Planner's as its parent, and the narrowed
    `REWRITE` tools. The draft's text changes in place. Cards the Writer shows join the
    Planner's turn."""
    session, user = outer.session, outer.user
    found = (
        await session.execute(
            select(Candidate, Person, Search)
            .join(Person, Person.id == Candidate.person_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(Candidate.id == message.candidate_id, Candidate.user_id == user.id)
        )
    ).first()
    if found is None:
        return Rewritten("error", "", 0, "That draft couldn't be found.")
    c, p, search = found
    reply_id = outreach.answer_reply_id(message.key)
    if reply_id is not None:
        t = await replies.owned_reply(session, user, reply_id)
        if t is None:
            return Rewritten("error", "", 0, "The reply this answers couldn't be found.")
        trigger = await _answer_trigger(session, user, t, message, instructions)
    else:
        rules = effective_rules(user.rules, search.rules)
        number = outreach.step_number(message.key) or 0
        info = outreach.step_info(rules.sequence, number)
        if info is None:
            return Rewritten("error", "", 0, "That step isn't in the sequence any more.")
        trigger = await write_trigger(
            session, user, search, c, p, info, instructions, current=message
        )
    ctx = RunContext(
        session=session,
        user=user,
        search=search,
        run_id=uuid.uuid4(),
        role=REWRITE.name,
        llm=outer.llm,
        candidate_id=c.id,
        parent_run_id=outer.run_id,
        inputs={"rewrite": str(message.id), "candidate_id": str(c.id)},
    )
    text, finished = await _run(ctx, REWRITE, user, search, trigger, list(REWRITE.tools))
    for card in ctx.cards:
        outer.show(card["type"], card["ref"])
    if finished is None:
        return Rewritten("error", "", 0, "The Writer's run ended without finishing.")
    outer.spent += finished.tokens
    outer.child_tokens += finished.tokens
    return Rewritten(finished.status, text, finished.tokens, finished.error)
