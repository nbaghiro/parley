"""The agents' work outside chat, as functions a workflow activity calls
(`.docs/agents.md` section 2):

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
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import get_args

from sqlalchemy import ColumnElement, Select, SQLColumnExpression, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import addresses, candidates, outreach, replies, scoring, signals, turns
from app.activity import RUN_FINISHED, record, tokens_today
from app.agents import card_text, scorer
from app.agents.classify import classify
from app.agents.engine import Msg, RunStatus, UserText
from app.agents.llm import llm_for
from app.agents.roles import REWRITE, SOURCER, WRITER, Role
from app.agents.runtime import (
    AgentLLM,
    LLMError,
    RunContext,
    RunFinished,
    RunInputs,
    SystemBlock,
    TextDelta,
    run_agent,
)
from app.cards import people as people_card
from app.cards import person as person_card
from app.cards import proposal as proposal_card
from app.db import get_sessionmaker
from app.people import elsewhere, excluded
from app.providers.people import people_search
from app.replies import Thread
from app.settings import get_settings
from app.shapes import (
    SEARCH_RULE_KEYS,
    Brief,
    CardRef,
    Intent,
    Rules,
    brief_view,
    dump,
    effective_rules,
)
from app.stage import ENDED
from app.status import first_name
from app.tables import Activity, Candidate, Decision, Json, Message, Person, Search, User

log = logging.getLogger("parley.agents")
THREAD_LIMIT = 20
SKIPS_SHOWN = 10


async def worker_context(session: AsyncSession, user: User, search: Search, role: Role) -> str:
    """What a worker sees besides its trigger: the brief (with its guidance), the effective
    rules and the recruiter's exclusions. The Sourcer also sees who was skipped recently."""
    rules = effective_rules(user.rules, search.rules)
    lines = [
        "# The search",
        f'"{search.title}" (id {search.id}), status {search.status}.',
        "Brief: " + json.dumps(brief_view(search.brief), sort_keys=True),
        "Guidance from the recruiter: " + json.dumps(search.brief.guidance.value),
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
        recent = [{"title": profile.title, "company": profile.company} for _, profile in skipped]
        lines.append("Recently skipped by the recruiter: " + json.dumps(recent))
    return "\n".join(lines)


async def _run(
    ctx: RunContext, role: Role, search: Search, trigger: str
) -> tuple[str, RunFinished]:
    system = [
        SystemBlock(role.system, cache=True),
        SystemBlock(await worker_context(ctx.session, ctx.user, search, role), cache=True),
    ]
    history: list[Msg] = [UserText(trigger)]
    body: list[str] = []
    finished: RunFinished | None = None
    async for event in run_agent(
        ctx, system=system, history=history, tools=list(role.tools), effort=role.effort
    ):
        if isinstance(event, TextDelta):
            body.append(event.text)
        elif isinstance(event, RunFinished):
            finished = event
    assert finished is not None
    return card_text.strip("".join(body)), finished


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
    if not asked and not approved and not waiting:
        return f"{found}. Nobody reached your line."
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
    scored = ctx.inputs.scored
    above = any(v in ("asked", "approved", "waiting") for v in scored.values())
    # A round that paid for a new search says what it found, even when nobody reached the line.
    searched_now = ctx.inputs.searched and not ctx.inputs.searched_before
    if above or (searched_now and "below" in scored.values()):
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
            ]
            if above
            else [],
            key=key,
            run_id=ctx.run_id,
        )
        posted = round_turn.id
    for decision_id in ctx.inputs.proposals:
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
    note = _search_note(ctx, search)
    if note is not None and not scored:
        body, note_key = note
        turn = await turns.write_turn(
            session,
            user_id=search.user_id,
            search_id=search.id,
            speaker="parley",
            kind="update",
            body=body,
            key=note_key,
            run_id=ctx.run_id,
        )
        posted = posted or turn.id
    return posted


def _search_note(ctx: RunContext, search: Search) -> tuple[str, str] | None:
    """What to say about a people search that found nobody, and the key that says it once: once
    a month while PDL has no credits, and once for each version of the plan that matches no
    one."""
    if ctx.inputs.pdl_out_of_credits:
        month = datetime.now(UTC).strftime("%Y-%m")
        body = (
            "People Data Labs has no credits left on Parley's account this month, so I can't "
            "look for new people right now. I'll try again at the next round, and you can still "
            "add people from LinkedIn here."
        )
        return body, f"pdl-credits:{search.id}:{month}"
    if ctx.inputs.no_match:
        brief = search.brief
        version = max((s.at for s in (brief.role, brief.criteria) if s.at), default=None)
        body = (
            "People Data Labs found no one who matches this plan. Widen the titles, locations or "
            "must-haves on the plan, then ask me to find more."
        )
        return body, f"no-match:{search.id}:{version.isoformat() if version else ''}"
    return None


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
        scored, proposals = data.get("scored"), data.get("proposals")
        if isinstance(scored, dict) and scored:
            found.scored = {**(found.scored or {}), **{k: str(v) for k, v in scored.items()}}
        for decision_id in proposals if isinstance(proposals, list) else []:
            found.proposals = found.proposals or []
            if str(decision_id) not in found.proposals:
                found.proposals.append(str(decision_id))
    return found


# How long a Find more whose signal never reached the search workflow is still acted on
# (`pending_more`): reconcile wakes the workflow within the hour, well inside it.
PENDING_FOR = timedelta(days=1)


def _last_ask(
    search_id: uuid.UUID | SQLColumnExpression[uuid.UUID], within: timedelta | None
) -> Select[datetime]:
    """When the recruiter last asked for more people (Find more), counting only an ask made
    since the search last searched a provider (and within `within`, when given)."""
    ask, run = aliased(Activity), aliased(Activity)
    searched = (
        select(func.max(run.created_at))
        .where(
            run.search_id == search_id,
            run.verb == RUN_FINISHED,
            run.data["searched"].astext == "true",
        )
        .scalar_subquery()
    )
    query = select(func.max(ask.created_at)).where(
        ask.search_id == search_id,
        ask.verb == "search.find_more",
        or_(searched.is_(None), ask.created_at > searched),
    )
    if within is not None:
        query = query.where(ask.created_at > func.now() - within)
    return query


async def asked_for_more(session: AsyncSession, search: Search) -> bool:
    """Whether the recruiter asked for more people (Find more) since the search last searched a
    provider."""
    return await session.scalar(_last_ask(search.id, None)) is not None


async def pending_more(session: AsyncSession, search_id: uuid.UUID) -> datetime | None:
    """The Find more the search workflow still has to act on, if any: the ask is stored with the
    search (its `search.find_more` row, written with the request), so it's answered even when
    its signal was lost. The workflow keeps the time of the last one it acted on, so a delivered
    signal and the stored ask run one round."""
    return await session.scalar(_last_ask(search_id, PENDING_FOR))


def has_pending_more(search_id: SQLColumnExpression[uuid.UUID]) -> ColumnElement[bool]:
    """`pending_more` as a condition on a query over searches, for reconcile."""
    return _last_ask(search_id, PENDING_FOR).scalar_subquery().is_not(None)


async def may_search(session: AsyncSession, user: User, search: Search, waiting: int) -> bool:
    """Whether a round may pay for a people search. Scoring people already in the search (an
    import, or a round that ran out of time) isn't asking for more: a round searches when the
    recruiter asked for more, or when the pipeline is below its target and there isn't a full
    batch still waiting to be scored."""
    if await asked_for_more(session, search):
        return True
    target = effective_rules(user.rules, search.rules).target
    return waiting < scorer.BATCH and await candidates.in_outreach(session, search.id) < target


async def still_running(session: AsyncSession, search: Search, user: User) -> bool:
    """Re-reads the search and the recruiter, so each batch works to the rules as they are now.
    False once the search isn't running or the recruiter paused everything."""
    await session.flush()
    fresh = await session.get(Search, search.id, populate_existing=True)
    who = await session.get(User, user.id, populate_existing=True)
    return (
        fresh is not None
        and fresh.status == "running"
        and who is not None
        and who.paused_at is None
        and not who.plan_ended(datetime.now(UTC))
    )


# How long a round keeps starting batches, from its start. The round activity's timeout
# (`app.workflows.search.ROUND`, 15 minutes) leaves room for the batch in flight.
SCORING_TIME = timedelta(minutes=10)


async def _score_the_rest(
    ctx: RunContext, search: Search, model: AgentLLM, key: str | None, until: float
) -> RunContext:
    """A round scores everyone still waiting, a batch per Sourcer run, rather than leaving a
    large import for the next round a day later. It stops when nobody is left, when the search
    stops running or everything is paused, when the day's tokens are spent, or when a batch
    scores nobody (the model failed, or the brief has no rubric). When the next batch wouldn't
    start and finish before `until`, it asks for another round, which only scores. Returns the
    last run's context, which carries the round's outcomes."""
    session = ctx.session
    tz = ctx.user.rules.quiet_hours.tz
    longest = 0.0
    before = await unscored(session, search, scorer.BATCH)
    while before and await tokens_today(session, ctx.user.id, tz) < get_settings().daily_tokens:
        if not await still_running(session, search, ctx.user):
            break
        if time.monotonic() + longest > until:
            signals.queue(session, signals.search_workflow(search.id), "find_more")
            break
        started = time.monotonic()
        ctx = RunContext(
            session=session,
            user=ctx.user,
            search=search,
            run_id=uuid.uuid4(),
            role=SOURCER.name,
            llm=model,
            commit_steps=True,
            inputs=RunInputs(
                round=key,
                searched=ctx.inputs.searched,
                searched_before=True,
                scored=dict(ctx.inputs.scored),
                proposals=list(ctx.inputs.proposals),
                no_match=ctx.inputs.no_match,
                pdl_out_of_credits=ctx.inputs.pdl_out_of_credits,
            ),
        )
        await _run(ctx, SOURCER, search, source_trigger(search, [], [str(c.id) for c in before]))
        longest = max(longest, time.monotonic() - started)
        after = await unscored(session, search, scorer.BATCH)
        if {c.id for c in after} == {c.id for c in before}:
            break
        before = after
    return ctx


async def source_round(
    search_id: uuid.UUID, *, llm: AgentLLM | None = None, key: str | None = None
) -> uuid.UUID | None:
    """One sourcing round. Returns the id of the update it posted in the search's thread, if
    any. `key` makes the round safe to run again (the search workflow passes the round's key):
    the update is posted once, and a retry after an attempt that died part way doesn't search
    People Data Labs again when that attempt already had (the credits were spent and are on
    its ledger row). It scores whoever that attempt added and left unscored, and its update
    counts the people the earlier attempt proposed too."""
    until = time.monotonic() + SCORING_TIME.total_seconds()
    model = llm or llm_for("source")
    async with get_sessionmaker()() as session:
        search = await session.get(Search, search_id)
        if search is None or search.status != "running":
            return None
        user = await session.get(User, search.user_id)
        if user is None or user.paused_at is not None or user.plan_ended(datetime.now(UTC)):
            return None
        tz = user.rules.quiet_hours.tz
        if await tokens_today(session, user.id, tz) >= get_settings().daily_tokens:
            return None
        earlier = await earlier_attempts(session, search, key) if key else Earlier()
        waiting = await unscored(session, search, scorer.BATCH)
        connected = (
            ["People Data Labs"]
            if people_search(user)
            and not earlier.searched
            and await may_search(session, user, search, len(waiting))
            else []
        )
        unposted = earlier.scored or earlier.proposals
        if not connected and not waiting and not unposted:
            return None
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=uuid.uuid4(),
            role=SOURCER.name,
            llm=model,
            commit_steps=True,
            inputs=RunInputs(
                round=key,
                searched=earlier.searched,
                searched_before=earlier.searched,
                scored=dict(earlier.scored or {}),
                proposals=list(earlier.proposals or []),
            ),
        )
        if connected or waiting:
            trigger = source_trigger(search, connected, [str(c.id) for c in waiting])
            await _run(ctx, SOURCER, search, trigger)
            ctx = await _score_the_rest(ctx, search, model, key, until)
        posted = await post_round(session, ctx, search, key)
        await session.commit()
        await signals.deliver(session)
        return posted


def _met(c: Candidate, brief: Brief) -> list[dict[str, str]]:
    lines = scoring.lines(c.verdicts, brief.rubric.value)
    return [{"line": x.line, "evidence": x.evidence} for x in lines if x.result == "met"]


def _role_block(user: User, brief: Brief) -> str:
    role = brief.role.value
    view = {
        "title": role.title,
        "company": role.company,
        "location": role.location,
        "salary": role.salary,
        "recruiter": first_name(user.name),
    }
    return f"<role>{json.dumps(view)}</role>"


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
    brief = search.brief
    profile = p.profile
    address = await addresses.next_for(session, c.id, p, datetime.now(UTC))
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
        "email": address.email if address else None,
        "email_status": outreach.email_status(address),
        "emails": [
            {"email": r.email, "kind": r.kind, "status": outreach.email_status(r)}
            for r in addresses.ordered(p.emails)
        ],
        "linkedin": p.linkedin,
        "fit": c.fit,
        "met": _met(c, brief),
    }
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
    what = "the intro" if step.number == 0 else f"follow-up {step.number} of {step.total - 1}"
    fresh = (
        [
            (
                "Earlier emails went to an address that bounced, so this one goes to "
                f"{address.email}, which hasn't heard from the recruiter. Write it to stand on its"
                " own: introduce the role again rather than follow up on an earlier note."
            )
        ]
        if step.number > 0
        and step.channel == "email"
        and address is not None
        and any(m.channel == "email" for m in sent)
        and all(m.address != address.email for m in sent if m.channel == "email")
        else []
    )
    asked: Json | None = (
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
            *fresh,
            _role_block(user, brief),
            f"<candidate>{json.dumps(candidate)}</candidate>",
            "<step>"
            + json.dumps(
                {
                    "number": step.number,
                    "of": step.total,
                    "day": step.day,
                    "channel": step.channel,
                    "label": step.label,
                    **({"inmail": True} if step.inmail else {}),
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
    model = llm or llm_for("write")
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
        if p.do_not_contact is not None or excluded(rules, p) is not None:
            return None
        held = await elsewhere(session, c) if number == 0 else None
        if held is not None:
            await candidates.set_aside(
                session, c, p, why=held.note(p.name, user.rules.quiet_hours.tz)
            )
            await session.commit()
            await signals.deliver(session)
            return None
        pending = await outreach.pending_for(session, c.id)
        if pending is not None:
            # Run again after a run that drafted this step (the activity was retried after it
            # committed): that draft is the answer, not "nothing was drafted".
            return pending.id if pending.key == outreach.step_key(number) else None
        ctx = RunContext(
            session=session,
            user=user,
            search=search,
            run_id=uuid.uuid4(),
            role=WRITER.name,
            llm=model,
            commit_steps=True,
            candidate_id=c.id,
        )
        trigger = await write_trigger(session, user, search, c, p, info, instructions)
        await _run(ctx, WRITER, search, trigger)
        drafted = await session.scalar(
            select(Message.id).where(
                Message.candidate_id == c.id, Message.key == outreach.step_key(number)
            )
        )
        await session.commit()
        await signals.deliver(session)
        return drafted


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
    asked: Json | None = None,
    steps_left: bool = True,
) -> str:
    """`steps_left`: the sequence has a step left for a check-in after a not-now."""
    c, p, reply = t.candidate, t.person, t.reply
    profile = p.profile
    lead = (
        f"The recruiter asked for a new version of the answer to {p.name}'s reply. Write it "
        "with draft_answer, then show the reply card."
        if asked is not None
        else f"{p.name} replied"
        + (" on LinkedIn" if reply.channel == "linkedin" else "")
        + ". Draft the answer for the recruiter to send, or hand it over."
    )
    no_check_in = (
        [
            (
                "Every step of the sequence has gone, so Parley won't check back later. Thank "
                "them without offering to."
            )
        ]
        if reading.intent == "not_now" and not steps_left
        else []
    )
    return "\n".join(
        [
            lead,
            *no_check_in,
            _role_block(user, brief),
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


async def steps_left(session: AsyncSession, t: Thread, rules: Rules) -> bool:
    """The sequence has a step left to send. A not-now's check-in is that step, so with none
    left there's no check-in."""
    sent = await outreach.sent_steps(session, t.candidate.id)
    return outreach.step_info(rules.sequence, sent) is not None


async def read_reply(
    reply_id: uuid.UUID, *, llm: AgentLLM | None = None, quiet: bool = False
) -> str | None:
    """Read a reply and act on it. Returns what happened (`app.replies.apply_reading`'s
    outcome), or None when the reply is gone or couldn't be read. `quiet`: Parley has stopped
    working with the person (or they're handed to the recruiter and not yet handled), so
    nothing is drafted or asked and only an opt-out or decline is acted on."""
    model = llm or llm_for("write")
    async with get_sessionmaker()() as session:
        reply = await session.get(Message, reply_id)
        user = await session.get(User, reply.user_id) if reply else None
        t = await replies.owned_reply(session, user, reply_id) if user and reply else None
        if reply is None or user is None or t is None:
            return None
        quiet = quiet or await replies.handed_over(session, t.candidate)
        brief = t.search.brief
        rules = effective_rules(user.rules, t.search.rules)
        thread = await thread_of(session, t.candidate, until=reply)
        try:
            reading, usage = await classify(
                model,
                role=role_text(brief),
                candidate=t.person.name,
                thread=thread,
                reply=reply.body,
                rules=list(rules.handoff),
            )
        except (LLMError, ValueError) as e:
            log.warning("reading reply %s failed: %s", reply_id, e)
            if quiet:
                # The recruiter owns this conversation, so there's nothing to ask them: the
                # reading is retried in case it's an opt-out, a few times, and then it's left
                # to them with a line in the thread.
                if not await _gave_up_reading(session, t):
                    raise
                return None
            await replies.ask_about_reply(
                session,
                t,
                replies.Reading(intent="question", summary="", handoff=None),
                None,
            )
            await session.commit()
            await signals.deliver(session)
            return None
        # The reading is a structured call outside any run: its own ledger row counts it
        # against the day's allowance.
        await record(
            session,
            user_id=user.id,
            actor="parley",
            verb=RUN_FINISHED,
            search_id=t.search.id,
            candidate_id=t.candidate.id,
            run_id=uuid.uuid4(),
            data={"role": "classify", "status": "done", "steps": 0, "tokens": usage.total},
        )
        answer = None
        if (
            not quiet
            and reading.intent in ANSWERED_INTENTS
            and not reading.handoff
            and t.candidate.stage not in ("handed_off", *ENDED)
            and t.search.status != "closed"
            and not await replies.superseded(session, reply)
        ):
            ctx = RunContext(
                session=session,
                user=user,
                search=t.search,
                run_id=uuid.uuid4(),
                role=WRITER.name,
                llm=model,
                candidate_id=t.candidate.id,
            )
            trigger = answer_trigger(
                user, brief, t, reading, thread, steps_left=await steps_left(session, t, rules)
            )
            await _run(ctx, WRITER, t.search, trigger)
            answer = await replies.answer_for(session, reply)
            if answer is not None and ctx.inputs.confident:
                reading = replies.Reading(
                    reading.intent, reading.summary, reading.handoff, confident=True
                )
        outcome = await replies.apply_reading(session, user, t, reading, answer=answer, quiet=quiet)
        await session.commit()
        await signals.deliver(session)
        return outcome


async def _gave_up_reading(session: AsyncSession, t: Thread) -> bool:
    """Note a failed quiet reading. After `replies.READ_ATTEMPTS` of them, Parley stops
    trying and says so in the search's thread. True when it has given up."""
    reply, c = t.reply, t.candidate
    data = {"reply_id": str(reply.id), "name": t.person.name}
    failed = await replies.failed_readings(session, reply) + 1
    if failed < replies.READ_ATTEMPTS:
        await record(
            session,
            user_id=c.user_id,
            actor="parley",
            verb=replies.READ_FAILED,
            search_id=t.search.id,
            candidate_id=c.id,
            data=data,
        )
        await session.commit()
        return False
    if not await replies.gave_up_reading(session, reply):
        await record(
            session,
            user_id=c.user_id,
            actor="parley",
            verb=replies.UNREADABLE,
            search_id=t.search.id,
            candidate_id=c.id,
            data=data,
        )
        await turns.write_turn(
            session,
            user_id=c.user_id,
            search_id=t.search.id,
            speaker="parley",
            kind="update",
            body=(
                f"Parley couldn't read {t.person.name}'s latest reply, so it hasn't acted on it. "
                "Please read it yourself."
            ),
            cards=[CardRef(type="person", ref=person_card.ref_of(c))],
            key=f"unreadable:{reply.id}",
        )
        await session.commit()
    return True


@dataclass(frozen=True)
class Rewritten:
    status: RunStatus
    # What the Writer said about the new version, for the Planner to pass on.
    text: str
    error: str | None


async def _answer_trigger(
    session: AsyncSession, user: User, t: Thread, current: Message, instructions: str
) -> str:
    brief = t.search.brief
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
    asked: Json = {
        "again": True,
        "instructions": instructions.strip(),
        "current": {"subject": current.subject or "", "body": current.body},
    }
    rules = effective_rules(user.rules, t.search.rules)
    return answer_trigger(
        user, brief, t, reading, thread, asked=asked, steps_left=await steps_left(session, t, rules)
    )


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
        return Rewritten("error", "", "That draft couldn't be found.")
    c, p, search = found
    reply_id = outreach.answer_reply_id(message.key)
    if reply_id is not None:
        t = await replies.owned_reply(session, user, reply_id)
        if t is None:
            return Rewritten("error", "", "The reply this answers couldn't be found.")
        trigger = await _answer_trigger(session, user, t, message, instructions)
    else:
        rules = effective_rules(user.rules, search.rules)
        number = outreach.step_number(message.key) or 0
        info = outreach.step_info(rules.sequence, number)
        if info is None:
            return Rewritten("error", "", "That step isn't in the sequence any more.")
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
        inputs=RunInputs(rewrite=message.id),
    )
    text, finished = await _run(ctx, REWRITE, search, trigger)
    for card in ctx.cards:
        outer.show(card.type, card.ref)
    outer.spent += finished.tokens
    outer.child_tokens += finished.tokens
    return Rewritten(finished.status, text, finished.error)
