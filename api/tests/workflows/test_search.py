"""SearchWorkflow on the time-skipping test server: sourcing rounds up to the target, Autopilot
approving and starting candidate workflows, find more, rescoring, pause and close."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowExecutionStatus

from app import candidates, decisions, searches, signals
from app.cards import proposal as proposal_card
from app.cards.base import Ref
from app.providers import fake_people
from app.providers.fake_outreach import FakeGmail
from app.shapes import CardRef
from app.tables import Candidate, Decision, Message, Person, Search, Turn, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually, sign_in
from tests.workflows.conftest import GRACE, Flow, count, fetch, fetch_all

DAY = timedelta(days=1)


async def ready(session: AsyncSession, make_user: MakeUser, **rules: object) -> outreach.Setup:
    """A recruiter with people search on and a draft search, ready to start."""
    setup = await outreach.ready(session, make_user)
    setup.user.rules = outreach.rules(**rules)
    fake_people.set_mode(setup.user.id, "on")
    setup.search.status = "draft"
    setup.search.started_at = None
    await session.commit()
    return setup


async def start(session: AsyncSession, flow: Flow, search: Search) -> None:
    await session.refresh(search)
    await searches.start(session, search, actor="you")
    await flow.send(session)


def wf(search: Search) -> str:
    return signals.search_workflow(search.id)


async def rounds(search: Search) -> list[Turn]:
    return await fetch_all(
        select(Turn).where(Turn.search_id == search.id, Turn.kind == "update").order_by(Turn.key)
    )


async def person_decisions(search: Search, status: str = "open") -> list[Decision]:
    return await fetch_all(
        select(Decision).where(
            Decision.search_id == search.id, Decision.kind == "person", Decision.status == status
        )
    )


async def test_starting_a_search_sources_a_round_and_proposes(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Start on the plan card sources a round; approving someone in Needs you starts them."""
    setup = await ready(session, make_user)
    sign_in(client, setup.user)
    ref = f"plan:search:{setup.search.id}"
    r = await client.post("/api/act", json={"verb": "start", "ref": ref})
    assert r.status_code == 200, r.text
    posted = await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    assert posted[0].key == f"round:{setup.search.id}:0"
    assert [c.type for c in posted[0].cards] == ["people"]
    asked = await person_decisions(setup.search)
    assert asked
    assert all(d.workflow_id == wf(setup.search) for d in asked)

    # Approving one starts their candidate workflow.
    r = await client.post(
        "/api/decisions/resolve", json={"decision_ids": [str(asked[0].id)], "answer": "approve"}
    )
    assert r.status_code == 200, r.text
    candidate_id = asked[0].candidate_id
    assert candidate_id is not None
    await eventually(
        lambda: flow.status(signals.candidate_workflow(candidate_id)),
        lambda s: s == WorkflowExecutionStatus.RUNNING,
    )

    # The next round comes a day later, only while the pipeline is under its target.
    await flow.skip(DAY + timedelta(minutes=1))
    await eventually(lambda: rounds(setup.search), lambda t: len(t) >= 1)
    assert await flow.status(wf(setup.search)) == WorkflowExecutionStatus.RUNNING
    await flow.keep("search-rounds-and-approval", wf(setup.search))


async def test_autopilot_approves_and_starts_each_candidate(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot")
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    approved = await fetch_all(
        select(Candidate).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "approved"
        )
    )
    assert approved
    assert await person_decisions(setup.search) == []
    for c in approved:
        workflow_id = signals.candidate_workflow(c.id)

        async def started(workflow_id: str = workflow_id) -> WorkflowExecutionStatus | None:
            return await flow.status(workflow_id)

        await eventually(started, lambda s: s is not None)
    await flow.skip(GRACE)
    await eventually(
        lambda: count(
            select(func.count())
            .select_from(Candidate)
            .where(Candidate.search_id == setup.search.id, Candidate.stage == "contacted")
        ),
        lambda n: n >= 1,
    )


async def test_find_more_runs_another_round_now(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    before = await count(select(func.count()).select_from(Candidate))
    signals.queue(session, wf(setup.search), "find_more")
    await flow.send(session)
    await eventually(
        lambda: count(select(func.count()).select_from(Candidate)), lambda n: n > before
    )


async def test_a_full_pipeline_isnt_topped_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user, target=1)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    before = await count(select(func.count()).select_from(Candidate))
    await flow.skip(3 * DAY)
    assert await count(select(func.count()).select_from(Candidate)) == before


async def test_a_paused_search_doesnt_source_until_resumed(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await ready(session, make_user)
    sign_in(client, setup.user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    url = f"/api/searches/{setup.search.id}"
    assert (await client.post(f"{url}/pause")).status_code == 200
    before = await count(select(func.count()).select_from(Candidate))
    await flow.skip(3 * DAY)
    assert await count(select(func.count()).select_from(Candidate)) == before

    assert (await client.post(f"{url}/resume")).status_code == 200
    await eventually(
        lambda: count(select(func.count()).select_from(Candidate)), lambda n: n > before
    )


async def test_a_rubric_change_rescores_and_proposes_who_now_fits(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Lowering the fit line on the plan card proposes the people now above it."""
    setup = await ready(session, make_user)
    sign_in(client, setup.user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    below = await fetch_all(
        select(Candidate).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "new", Candidate.fit < 80
        )
    )
    assert below
    lowest = min(c.fit or 0 for c in below)
    edit = {
        "verb": "edit_section",
        "ref": f"plan:search:{setup.search.id}",
        "args": {"section": "line", "value": lowest},
    }
    r = await client.post("/api/act", json=edit)
    assert r.status_code == 200, r.text
    await eventually(
        lambda: person_decisions(setup.search),
        lambda asked: {d.candidate_id for d in asked} >= {c.id for c in below},
    )
    await flow.keep("search-rescored", wf(setup.search))


async def test_a_lost_rubric_change_is_picked_up_when_the_search_looks_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The line moved but `rubric_changed` never reached the workflow. Outside Autopilot the
    next look (by the next round at the latest) still reports the people now at the line, so
    they're proposed then."""
    setup = await ready(session, make_user)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    below = await fetch_all(
        select(Candidate).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "new", Candidate.fit < 80
        )
    )
    assert below
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.edit_section(session, search, "line", min(c.fit or 0 for c in below), by="you")
    await session.commit()
    signals.discard(session)
    await flow.skip(DAY + timedelta(minutes=1))
    await eventually(
        lambda: person_decisions(setup.search),
        lambda asked: {d.candidate_id for d in asked} >= {c.id for c in below},
    )


async def test_closing_stops_candidates_and_proposes_a_closing_note(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot")
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    await flow.skip(GRACE)
    await eventually(
        lambda: fetch_all(
            select(Candidate.id).where(
                Candidate.search_id == setup.search.id, Candidate.stage == "contacted"
            )
        ),
        lambda ids: len(ids) >= 1,
    )
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await session.refresh(search)
    await searches.close(session, search, "filled", actor="you")
    await flow.send(session)
    await flow.finished(wf(setup.search))
    talking = await fetch_all(
        select(Candidate.id).where(
            Candidate.search_id == setup.search.id,
            Candidate.stage.in_(("contacted", "replied", "interested")),
        )
    )
    proposal = await fetch(
        select(Decision).where(Decision.kind == "proposal", Decision.search_id == search.id)
    )
    assert proposal is not None
    assert proposal.key == "closing_note"
    # The count is taken when the search closes. A send that passed its gate just before the
    # close can still land after it, so the count may be behind by the sends in flight; accepting
    # the note (below) reaches everyone in conversation at that moment, which is what matters.
    why = proposal.payload["why"]
    assert isinstance(why, str)
    counted = int(why.split(" ", 1)[0])
    assert 1 <= counted <= len(talking)
    posted = await fetch(select(Turn).where(Turn.key == f"proposal:{proposal.id}"))
    assert posted is not None
    assert posted.cards == [CardRef(type="proposal", ref=f"decision:{proposal.id}")]
    for candidate_id in talking:
        await flow.finished(signals.candidate_workflow(candidate_id))
    # The closing note is still for the recruiter to answer, in Needs you.
    found = await decisions.needs(session, setup.user.id)
    assert [i.decision_id for i in found.groups["proposals"]] == [proposal.id]
    assert datetime.now(UTC) - (search.closed_at or datetime.now(UTC)) < timedelta(minutes=5)

    # Accepting it sends each of them a short note from the recruiter's Gmail.

    before = len(FakeGmail.sent)
    user = await session.get(User, setup.user.id)
    assert user is not None
    await proposal_card.accept(session, user, Ref("decision", str(proposal.id)), {})
    await flow.send(session)
    notes = await eventually(
        lambda: fetch_all(select(Message).where(Message.key == "closing")),
        lambda rows: len(rows) == len(talking) and all(m.status == "sent" for m in rows),
    )
    assert all("role has been filled" in m.body for m in notes)
    assert len(FakeGmail.sent) - before == len(talking)
    for candidate_id in talking:
        await flow.finished(signals.candidate_workflow(candidate_id))
    await flow.keep("search-autopilot-closed", wf(setup.search))


async def test_autopilot_stops_at_the_target_and_tops_up_when_someone_leaves(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot", target=2)
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)

    def in_stage(stage: str) -> Select[int]:
        return (
            select(func.count())
            .select_from(Candidate)
            .where(Candidate.search_id == setup.search.id, Candidate.stage == stage)
        )

    assert await count(in_stage("approved")) == 2
    found = await fetch(select(Search).where(Search.id == setup.search.id))
    assert found is not None
    line = found.brief.line.value
    kept = await count(
        select(func.count())
        .select_from(Candidate)
        .where(
            Candidate.search_id == setup.search.id,
            Candidate.stage == "new",
            Candidate.fit >= line,
        )
    )
    assert kept > 0, "the fake round should find more people above the line than the target"

    # One of them is skipped: the workflow approves the best person it kept back.
    first = await fetch(
        select(Candidate).where(
            Candidate.search_id == setup.search.id, Candidate.stage == "approved"
        )
    )
    assert first is not None
    p = await session.get(Person, first.person_id)
    c = await session.get(Candidate, first.id)
    search = await session.get(Search, setup.search.id)
    assert c is not None
    assert p is not None
    assert search is not None
    await candidates.decide(session, search, [(c, p)], "skip", actor="you", why="Not now")
    await flow.send(session)
    await eventually(lambda: count(in_stage("approved")), lambda n: n == 2)
    assert await count(in_stage("skipped")) == 1
