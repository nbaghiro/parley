"""The search workflow's activities (`.docs/agent-runtime.md` section 2.1)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity

from app import candidates, decisions, signals
from app.activities.common import post, uid
from app.agents import work
from app.agents.llm import default_llm
from app.cards import proposal as proposal_card
from app.db import get_sessionmaker
from app.shapes import Brief, CardRef, effective_rules
from app.tables import Candidate, Decision, Person, Search, User
from app.workflows.shared import SearchView, SourceIn

IN_OUTREACH = ("approved", "contacted", "replied", "interested")
IN_CONVERSATION = ("contacted", "replied", "interested")


@activity.defn(name="search.look")
async def look(search_id: str) -> SearchView:
    async with get_sessionmaker()() as session:
        found = (
            await session.execute(
                select(Search, User)
                .join(User, User.id == Search.user_id)
                .where(Search.id == uid(search_id))
            )
        ).first()
        if found is None:
            return SearchView(exists=False)
        search, user = found
        rules = effective_rules(user.rules, search.rules)
        waiting = 0
        if rules.autonomy == "autopilot":
            waiting = len(await _unproposed(session, search))
        return SearchView(
            status=search.status,
            paused=user.paused_at is not None,
            active=await candidates.in_outreach(session, search.id),
            target=rules.target,
            waiting=waiting,
        )


async def _unproposed(session: AsyncSession, search: Search) -> list[tuple[Candidate, Person]]:
    """People at or above the line who were never proposed: after the rubric changed, or kept
    back on Autopilot because the pipeline was full."""
    line = Brief.model_validate(search.brief).line.value
    asked = select(Decision.id).where(
        Decision.candidate_id == Candidate.id, Decision.kind == "person"
    )
    rows = await session.execute(
        select(Candidate, Person)
        .join(Person, Person.id == Candidate.person_id)
        .where(
            Candidate.search_id == search.id,
            Candidate.stage == "new",
            Candidate.fit >= line,
            Person.do_not_contact.is_(None),
            ~asked.exists(),
        )
        .order_by(Candidate.fit.desc(), Candidate.created_at, Candidate.id)
    )
    return [(c, p) for c, p in rows.all()]


@activity.defn(name="search.source_round")
async def source_round(inp: SourceIn) -> str | None:
    """One round of the Sourcer. A round that found people above the fit line posts one update
    in the search's thread, keyed by the round."""
    posted = await work.source_round(
        uid(inp.search_id),
        llm=default_llm("source"),
        key=f"round:{inp.search_id}:{inp.round}",
    )
    return str(posted) if posted else None


@activity.defn(name="search.rescore")
async def rescore(search_id: str) -> int:
    """The rubric or the fit line changed, or Autopilot has room for people it kept back: every
    fit is recomputed, and people at the line who were never proposed are proposed (or approved,
    on Autopilot, up to the target)."""
    async with get_sessionmaker()() as session:
        found = (
            await session.execute(
                select(Search, User)
                .join(User, User.id == Search.user_id)
                .where(Search.id == uid(search_id))
            )
        ).first()
        if found is None or found[0].status == "closed":
            return 0
        search, user = found
        await candidates.rescore(session, search)
        rows = await _unproposed(session, search)
        moved = 0
        for c, p in rows:
            if await candidates.propose(session, user, search, c, p) in ("asked", "approved"):
                moved += 1
        await session.commit()
        await signals.deliver(session)
        return moved


@activity.defn(name="search.close")
async def close(search_id: str) -> str | None:
    """The search closed: every candidate workflow still running is told to stop, and when
    people are mid-conversation a proposal asks whether to send them a short closing note."""
    async with get_sessionmaker()() as session:
        search = await session.get(Search, uid(search_id))
        if search is None:
            return None
        talking = (
            await session.scalars(
                select(Candidate.id).where(
                    Candidate.search_id == search.id, Candidate.stage.in_(IN_CONVERSATION)
                )
            )
        ).all()
        for candidate_id in talking:
            signals.queue(
                session, signals.candidate_workflow(candidate_id), "stop", {"why": "Search closed"}
            )
        decision_id = None
        if talking:
            n = len(talking)
            people = "person is" if n == 1 else "people are"
            d = await decisions.ask(
                session,
                user_id=search.user_id,
                kind="proposal",
                workflow_id=signals.search_workflow(search.id),
                key="closing_note",
                search_id=search.id,
                payload={
                    "change": {},
                    "why": (
                        f"{n} {people} still in conversation. Send each a short note saying "
                        "the role is closed."
                    ),
                },
            )
            await post(
                session,
                user_id=search.user_id,
                search_id=search.id,
                body=f"The search is closed, and {n} {people} still in conversation.",
                cards=[CardRef(type="proposal", ref=proposal_card.ref_of(d))],
                key=f"proposal:{d.id}",
            )
            decision_id = str(d.id)
        await session.commit()
        await signals.deliver(session)
        return decision_id


ACTIVITIES = [look, source_round, rescore, close]
