"""The search workflow's activities (`.docs/agents.md` section 2.1)."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity

from app import candidates, decisions, signals
from app.activities.common import post, uid
from app.agents import work
from app.agents.llm import llm_for
from app.cards import proposal as proposal_card
from app.db import get_sessionmaker
from app.people import elsewhere_for, excluded
from app.shapes import CardRef, effective_rules
from app.stage import IN_CONVERSATION
from app.tables import Activity, Candidate, Decision, Person, Search, User
from app.workflows.shared import SearchView, SourceIn


@activity.defn(name="search.look")
async def look(search_id: str) -> SearchView:
    """What the search workflow decides on. `waiting` counts the people at the line who were
    never proposed, in every mode: on Autopilot those kept back while the pipeline was full,
    and in any mode those a rubric or line change brought up whose `rubric_changed` signal was
    lost. The workflow rescores and proposes them once the pipeline has room. `more_asked` is a
    Find more still to be answered, so one whose signal was lost runs a round too."""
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
        asked = await work.pending_more(session, search.id)
        return SearchView(
            status=search.status,
            paused=user.paused_at is not None or user.plan_ended(datetime.now(UTC)),
            active=await candidates.in_outreach(session, search.id),
            target=rules.target,
            waiting=len(await _unproposed(session, user, search)),
            more_asked=asked.isoformat() if asked else None,
        )


async def _unproposed(
    session: AsyncSession, user: User, search: Search
) -> list[tuple[Candidate, Person]]:
    """People at or above the line who were never proposed: after the rubric changed, or kept
    back on Autopilot because the pipeline was full. Anyone the exclusions rule out, or another
    search has (`people.elsewhere_for`), isn't, as `candidates.propose` leaves them out. An ask
    that was withdrawn counts as proposed, unless the recruiter picked the person up again since
    (Resume on a lifted exclusion's card)."""
    rules = effective_rules(user.rules, search.rules)
    line = search.brief.line.value
    resumed = select(Activity.id).where(
        Activity.candidate_id == Candidate.id,
        Activity.verb == "candidate.restarted",
        Activity.created_at > Decision.resolved_at,
    )
    asked = select(Decision.id).where(
        Decision.candidate_id == Candidate.id,
        Decision.kind == "person",
        (Decision.status != "withdrawn") | ~resumed.exists(),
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
    found = [(c, p) for c, p in rows.all() if excluded(rules, p) is None]
    held = await elsewhere_for(session, [c for c, _ in found], approved=True)
    return [(c, p) for c, p in found if c.id not in held]


@activity.defn(name="search.source_round")
async def source_round(inp: SourceIn) -> str | None:
    """One round of the Sourcer. A round that found people above the fit line posts one update
    in the search's thread, keyed by the round."""
    posted = await work.source_round(
        uid(inp.search_id),
        llm=llm_for("source"),
        key=f"round:{inp.search_id}:{inp.round}",
    )
    return str(posted) if posted else None


@activity.defn(name="search.rescore")
async def rescore(search_id: str) -> int:
    """The rubric or the fit line changed, or Autopilot has room for people it kept back: every
    fit is recomputed, the open asks about people now below the line are withdrawn, and people
    at the line who were never proposed are proposed (or approved, on Autopilot, up to the
    target)."""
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
        # An ask a round made as the line went up, after the edit's own clean-up ran.
        await candidates.withdraw_below(session, search)
        rows = await _unproposed(session, user, search)
        moved = 0
        for c, p in rows:
            # A fresh key: someone picked up again may hold a withdrawn ask under the old one.
            if await candidates.propose(session, user, search, c, p, again=True) in (
                "asked",
                "approved",
            ):
                moved += 1
        await session.commit()
        await signals.deliver(session)
        return moved


@activity.defn(name="search.close")
async def close(search_id: str) -> str | None:
    """The search closed: every candidate workflow still running is told to stop, and when
    people who replied are mid-conversation a proposal asks whether to send them a short
    closing note."""
    async with get_sessionmaker()() as session:
        found = (
            await session.execute(
                select(Search, User)
                .join(User, User.id == Search.user_id)
                .where(Search.id == uid(search_id))
            )
        ).first()
        if found is None:
            return None
        search, user = found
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
        n = len(await proposal_card.closing_recipients(session, user, search))
        if n:
            people = "person who replied is" if n == 1 else "people who replied are"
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
