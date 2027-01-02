"""SearchWorkflow on the time-skipping test server: sourcing rounds up to the target, Autopilot
approving and starting candidate workflows, find more, rescoring, pause and close."""

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowExecutionStatus

from app import candidates, decisions, searches, signals
from app.cards import proposal as proposal_card
from app.cards.base import Ref
from app.providers.fake_outreach import FakeGmail
from app.shapes import CardRef
from app.tables import Candidate, Decision, Message, Person, Search, Turn, User
from tests.conftest import MakeUser
from tests.helpers import eventually, sign_in
from tests.workflows.conftest import (
    DAY,
    GRACE,
    Flow,
    count,
    fetch,
    fetch_all,
    ready,
    reply,
    rounds,
    search_wf,
    start,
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
    assert all(d.workflow_id == search_wf(setup.search) for d in asked)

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
    assert await flow.status(search_wf(setup.search)) == WorkflowExecutionStatus.RUNNING
    await flow.keep("search-rounds-and-approval", search_wf(setup.search))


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
    signals.queue(session, search_wf(setup.search), "find_more")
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
    await flow.keep("search-rescored", search_wf(setup.search))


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


async def test_closing_stops_candidates_and_offers_a_closing_note_only_to_people_who_replied(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await ready(session, make_user, autonomy="autopilot")
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    await flow.skip(GRACE)
    emailed = await eventually(
        lambda: fetch_all(
            select(Candidate).where(
                Candidate.search_id == setup.search.id, Candidate.stage == "contacted"
            )
        ),
        lambda rows: len(rows) >= 2,
    )
    replier = emailed[0]
    await reply(session, setup, replier, "Could you tell me more about the on-call rotation?")
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await session.refresh(search)
    await searches.close(session, search, "filled", actor="you")
    await flow.send(session)
    await flow.finished(search_wf(setup.search))
    talking = await fetch_all(
        select(Candidate.id).where(
            Candidate.search_id == setup.search.id,
            Candidate.stage.in_(("contacted", "replied", "interested")),
        )
    )
    assert replier.id in talking
    assert len(talking) >= 2
    proposal = await fetch(
        select(Decision).where(Decision.kind == "proposal", Decision.search_id == search.id)
    )
    assert proposal is not None
    assert proposal.key == "closing_note"
    assert proposal.payload["why"] == (
        "1 person who replied is still in conversation. Send each a short note saying the role "
        "is closed."
    )
    posted = await fetch(select(Turn).where(Turn.key == f"proposal:{proposal.id}"))
    assert posted is not None
    assert posted.cards == [CardRef(type="proposal", ref=f"decision:{proposal.id}")]
    for candidate_id in talking:
        await flow.finished(signals.candidate_workflow(candidate_id))
    # The closing note is still for the recruiter to answer, in Needs you.
    found = await decisions.needs(session, setup.user.id)
    assert [i.decision_id for i in found.groups["proposals"]] == [proposal.id]
    assert datetime.now(UTC) - (search.closed_at or datetime.now(UTC)) < timedelta(minutes=5)

    # Accepting it sends the note to the person who replied, and nothing to those who didn't.
    before = len(FakeGmail.sent)
    user = await session.get(User, setup.user.id)
    assert user is not None
    await proposal_card.accept(session, user, Ref("decision", str(proposal.id)), {})
    await flow.send(session)
    notes = await eventually(
        lambda: fetch_all(select(Message).where(Message.key == "closing")),
        lambda rows: len(rows) == 1 and rows[0].status == "sent",
    )
    assert notes[0].candidate_id == replier.id
    assert "role has been filled" in notes[0].body
    assert len(FakeGmail.sent) - before == 1
    for candidate_id in talking:
        await flow.finished(signals.candidate_workflow(candidate_id))
    await flow.keep("search-autopilot-closed", search_wf(setup.search))


async def test_two_autopilot_searches_after_the_same_people_write_to_each_from_one_only(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """A second search finds the people the first has just approved, before any intro has
    gone. Each person gets one intro, from one search; in the other search they wait, and
    nothing of theirs is asked about there."""
    setup = await ready(session, make_user, autonomy="autopilot")
    ledger = Search(
        user_id=setup.user.id,
        title="Staff Engineer, Ledger",
        brief=setup.search.brief,
        status="draft",
    )
    session.add(ledger)
    await session.commit()
    await start(session, flow, setup.search)
    await eventually(lambda: rounds(setup.search), lambda t: len(t) == 1)
    await start(session, flow, ledger)
    await eventually(lambda: rounds(ledger), lambda t: len(t) == 1)
    for workflow_id in [
        search_wf(setup.search),
        search_wf(ledger),
        *(signals.candidate_workflow(c) for c in await fetch_all(select(Candidate.id))),
    ]:
        await flow.settle(workflow_id)
    await flow.skip(GRACE)

    async def intros() -> dict[uuid.UUID, int]:
        found = await session.execute(
            select(Candidate.person_id, func.count())
            .join(Message, Message.candidate_id == Candidate.id)
            .where(Message.key == "step:0", Message.status.in_(("sending", "sent")))
            .group_by(Candidate.person_id)
        )
        return {person_id: int(n) for person_id, n in found.all()}

    await eventually(intros, lambda by: len(by) >= 1)
    for c in await fetch_all(select(Candidate.id)):
        await flow.settle(signals.candidate_workflow(c))
    per_person = await intros()
    assert set(per_person.values()) == {1}
    shared = await fetch_all(select(Candidate).where(Candidate.person_id.in_(per_person)))
    assert {c.search_id for c in shared} == {setup.search.id, ledger.id}
    asked = select(Decision.candidate_id).where(Decision.status == "open")
    written = select(Message.candidate_id).where(Message.status.in_(("sending", "sent")))
    waiting = [c for c in shared if c.id not in set(await fetch_all(written))]
    assert waiting
    assert {c.stage for c in waiting} == {"new"}
    assert not {c.id for c in waiting} & set(await fetch_all(asked))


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
