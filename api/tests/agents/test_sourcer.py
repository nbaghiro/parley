"""The Sourcer's tools where they spend People Data Labs credits (`app.agents.tools.sourcer`).

Every record a search returns and every enrichment that matches is charged to the search, so
these tests pin down what is charged, what is not (a failed lookup, a refusal, a lookup that
finds nothing), how the remaining allowance caps a search, and that a recruiter can never
enrich, and so spend credits on, another recruiter's candidate (`.docs/testing-plan.md`
section 3.3). People Data Labs is the in-process fake, switched on per recruiter.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import SOURCER
from app.agents.runtime import JsonObject, RunContext, ToolResults, run_agent
from app.providers import fake_people
from app.tables import Candidate, Person, Search
from tests import outreach
from tests.conftest import MakeUser

AMARA = fake_people.POOL[0]


async def run_tool(
    session: AsyncSession,
    setup: outreach.Setup,
    tool: str,
    args: dict[str, Any],
    *,
    inputs: dict[str, Any] | None = None,
) -> tuple[RunContext, JsonObject, bool]:
    """Run the Sourcer for one tool call on the setup's search. Returns the run's context (its
    `credits` are what the call charged), the result the model got back and whether it failed."""
    llm = FakeLLM([tool_turn(tool, args), text_turn("Done.")])
    ctx = RunContext(
        session=session,
        user=setup.user,
        search=setup.search,
        run_id=uuid.uuid4(),
        role=SOURCER.name,
        llm=llm,
        inputs=inputs or {},
    )
    async for _ in run_agent(ctx, system=[], history=[], tools=list(SOURCER.tools), effort="low"):
        pass
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults)
    return ctx, results.results[0].content, results.results[0].is_error


async def with_pdl(
    session: AsyncSession, make_user: MakeUser, mode: fake_people.Mode = "on", **kw: Any
) -> outreach.Setup:
    setup = await outreach.ready(session, make_user, **kw)
    fake_people.set_mode(setup.user.id, mode)
    return setup


# --- search_people --------------------------------------------------------------------------


async def test_a_search_charges_every_record_and_skips_people_already_in_the_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    ctx, out, failed = await run_tool(session, setup, "search_people", {"limit": 3})
    assert not failed and len(out["found"]) == 3 and out["searched"] == ["People Data Labs"]
    assert ctx.credits == 3
    first = out["found"][0]["name"]

    # Once that person is in the search, a new search doesn't offer them again, though the
    # record PDL returned is still charged.
    await outreach.candidate(
        session,
        setup,
        name=first,
        linkedin=next(p.linkedin for p in fake_people.POOL if p.name == first),
    )
    ctx, out, failed = await run_tool(session, setup, "search_people", {"limit": 3})
    assert not failed and first not in {f["name"] for f in out["found"]}
    assert ctx.credits >= 3


async def test_a_search_leaves_out_the_companies_and_domains_in_ground_rules(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    _, out, _ = await run_tool(session, setup, "search_people", {"limit": 5})
    first, second = out["found"][0]["name"], out["found"][1]["name"]
    hit = {p.name: p for p in fake_people.POOL}
    address = hit[second].email
    assert address
    domain = address.rsplit("@", 1)[1]
    # Leave out is account-wide; the brief excludes nothing.
    setup.user.rules = {
        **setup.user.rules,
        "exclude": {"companies": [hit[first].company.upper()], "domains": [f"@{domain}"]},
    }
    await session.commit()

    _, out, failed = await run_tool(session, setup, "search_people", {"limit": 5})
    names = {f["name"] for f in out["found"]}
    assert not failed and names
    assert first not in names and second not in names
    assert all(hit[n].company != hit[first].company for n in names)


async def test_a_search_is_capped_by_the_credits_left_after_the_outreach_reserve(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = {**search.rules, "credits": 5}
    await session.commit()
    # Five left, a fifth kept for finding and verifying addresses: four records at most.
    ctx, out, failed = await run_tool(session, setup, "search_people", {"limit": 20})
    assert not failed and len(out["found"]) == 4
    assert ctx.credits == 4


async def test_a_search_with_no_people_search_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user, "off")
    ctx, out, failed = await run_tool(session, setup, "search_people", {"limit": 5})
    assert failed and out["error"].startswith("People search isn't available")
    assert ctx.credits == 0


async def test_a_search_pdl_fails_is_reported_not_charged(
    session: AsyncSession, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    setup = await with_pdl(session, make_user, "unreachable")
    with caplog.at_level("WARNING", logger="parley.agents"):
        ctx, out, failed = await run_tool(session, setup, "search_people", {"limit": 5})
    assert not failed and out["found"] == [] and out["searched"] == []
    assert out["errors"] and "couldn't be reached" in out["errors"][0]
    assert ctx.credits == 0
    assert any("People Data Labs failed" in r.getMessage() for r in caplog.records)


# --- enrich_profile -------------------------------------------------------------------------


async def test_enriching_charges_one_credit_and_fills_in_the_address(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, out, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert not failed and out["email"] == AMARA.email
    assert ctx.credits == 1
    person = await session.get(Person, c.person_id)
    assert person is not None and person.email == AMARA.email
    assert "ledger" in person.profile["skills"]


async def test_enriching_never_takes_an_address_another_of_the_recruiters_people_has(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    await outreach.candidate(session, setup, name="Amara O.", email=AMARA.email, linkedin=None)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, out, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert not failed and out["email"] is None
    assert ctx.credits == 1


async def test_a_pasted_url_is_renamed_from_the_profile_it_finds(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    c = await outreach.candidate(
        session, setup, name="Jo Park", email=None, linkedin="https://www.linkedin.com/in/jo-park"
    )
    person = await session.get(Person, c.person_id)
    assert person is not None
    person.profile = {}
    await session.commit()
    ctx, out, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert not failed and out["profile"]["title"] == "Senior Software Engineer"
    assert ctx.credits == 1


async def test_enriching_someone_pdl_doesnt_know_fails_and_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    c = await outreach.candidate(
        session, setup, name="Nobody Known", email=None, linkedin=None, company="Nowhere"
    )
    ctx, out, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert failed and out["error"] == "People Data Labs had nothing more on Nobody Known."
    assert ctx.credits == 0


@pytest.mark.parametrize("mode", ["unreachable", "refused"])
async def test_enriching_while_pdl_fails_charges_nothing(
    session: AsyncSession, make_user: MakeUser, mode: fake_people.Mode
) -> None:
    setup = await with_pdl(session, make_user, mode)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, _, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert failed and ctx.credits == 0


async def test_enriching_needs_people_search(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await with_pdl(session, make_user, "off")
    c = await outreach.candidate(session, setup)
    ctx, out, failed = await run_tool(session, setup, "enrich_profile", {"candidate_id": str(c.id)})
    assert failed and out["error"].startswith("People search isn't available")
    assert ctx.credits == 0


async def test_a_recruiter_cant_enrich_another_recruiters_candidate(
    session: AsyncSession, make_user: MakeUser
) -> None:
    mine = await with_pdl(session, make_user, email="avery@example.com")
    theirs = await with_pdl(session, make_user, email="blake@example.com")
    their_candidate = await outreach.candidate(
        session, theirs, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    # The runtime refuses the other recruiter's id before the tool runs, as if it didn't exist.
    for candidate_id, error in (
        (str(their_candidate.id), f"There's no candidate {their_candidate.id}."),
        ("not-an-id", "not-an-id isn't a candidate id."),
    ):
        ctx, out, failed = await run_tool(
            session, mine, "enrich_profile", {"candidate_id": candidate_id}
        )
        assert failed and out["error"] == error
        assert ctx.credits == 0
    person = await session.get(Person, their_candidate.person_id)
    assert person is not None
    await session.refresh(person)
    assert person.email is None


# --- import_people --------------------------------------------------------------------------


async def test_importing_a_bare_profile_url_fills_it_in_for_one_credit(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    ctx, out, failed = await run_tool(
        session,
        setup,
        "import_people",
        {"notes": ""},
        inputs={"body": AMARA.linkedin},
    )
    assert not failed and out["added"] == 1 and out["enriched"] == 1
    assert ctx.credits == 1
    [cid] = out["candidate_ids"]
    c = await session.get(Candidate, uuid.UUID(cid))
    assert c is not None
    person = await session.get(Person, c.person_id)
    assert person is not None and person.name == AMARA.name
    assert person.profile["title"] == AMARA.title


async def test_importing_without_people_search_adds_the_url_uncharged(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user, "off")
    ctx, out, failed = await run_tool(
        session, setup, "import_people", {"notes": ""}, inputs={"body": AMARA.linkedin}
    )
    assert not failed and out["added"] == 1 and out["enriched"] == 0
    assert ctx.credits == 0


async def test_enriching_is_scoped_to_the_runs_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    other = Search(
        user_id=setup.user.id, title="Data Engineer", brief=setup.search.brief, status="running"
    )
    session.add(other)
    await session.commit()
    elsewhere = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin, search=other
    )
    ctx, out, failed = await run_tool(
        session, setup, "enrich_profile", {"candidate_id": str(elsewhere.id)}
    )
    assert failed and out["error"] == f"{elsewhere.id} isn't a candidate in this search."
    assert ctx.credits == 0
