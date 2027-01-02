"""The Sourcer's tools where they spend People Data Labs credits (`app.agents.tools.sourcer`).

Every record a search returns and every enrichment that matches is charged to the search, so
these tests pin down what is charged, what is not (a failed lookup, a refusal, a lookup that
finds nothing), how the remaining allowance caps a search, and that a recruiter can never
enrich, and so spend credits on, another recruiter's candidate (`.docs/testing.md`,
Coverage). People Data Labs is the in-process fake, switched on per recruiter.
"""

import asyncio
import uuid
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses
from app.agents.roles import SOURCER
from app.agents.runtime import RunInputs
from app.agents.tools import sourcer
from app.providers import fake_people, storage
from app.providers.people import (
    PeopleProvider,
    PersonHit,
    ProviderError,
    Query,
    SearchPage,
    query_from_brief,
)
from app.shapes import Exclude, FileRef, Profile
from app.tables import Candidate, Decision, Json, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import items, obj, run_tool, string

AMARA = fake_people.POOL[0]
FIXTURES = Path(__file__).parent.parent / "fixtures" / "imports"


async def with_pdl(
    session: AsyncSession,
    make_user: MakeUser,
    mode: fake_people.Mode = "on",
    *,
    email: str = "avery@example.com",
) -> outreach.Setup:
    setup = await outreach.ready(session, make_user, email=email)
    fake_people.set_mode(setup.user.id, mode)
    return setup


def found(out: Json) -> list[str]:
    """The names a search_people result offered."""
    return [string(obj(f)["name"]) for f in items(out["found"])]


async def test_a_search_charges_every_record_and_skips_people_already_in_the_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 3}, role=SOURCER
    )
    assert not failed
    assert len(found(out)) == 3
    assert out["searched"] == ["People Data Labs"]
    assert ctx.credits == 3
    first = found(out)[0]

    # Once that person is in the search, a new search doesn't offer them again, though the
    # record PDL returned is still charged.
    await outreach.candidate(
        session,
        setup,
        name=first,
        linkedin=next(p.linkedin for p in fake_people.POOL if p.name == first),
    )
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 3}, role=SOURCER
    )
    assert not failed
    assert first not in found(out)
    assert ctx.credits >= 3


async def test_a_later_round_pays_only_for_people_the_search_doesnt_have(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    inputs = RunInputs()
    ctx, out, _ = await run_tool(
        session,
        setup.user,
        setup.search,
        "search_people",
        {"limit": 3},
        role=SOURCER,
        inputs=inputs,
    )
    first = found(out)
    assert (len(first), ctx.credits) == (3, 3)
    _, added, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "add_candidates",
        {"hit_ids": ["h1", "h2", "h3"]},
        role=SOURCER,
        inputs=inputs,
    )
    assert not failed
    assert len(items(added["added"])) == 3

    # Find more: PDL is asked to leave those three out, so the round buys three new records
    # rather than the same first page again.
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 3}, role=SOURCER
    )
    assert not failed
    second = found(out)
    assert len(second) == 3
    assert not set(first) & set(second)
    assert ctx.credits == 3


async def test_a_search_leaves_out_the_companies_and_domains_in_ground_rules(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    _, out, _ = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
    )
    first, second = found(out)[:2]
    hit = {p.name: p for p in fake_people.POOL}
    address = next(iter(hit[second].emails), None)
    assert address
    domain = address.rsplit("@", 1)[1]
    # Leave out is account-wide; the brief excludes nothing.
    setup.user.rules = setup.user.rules.model_copy(
        update={"exclude": Exclude(companies=[hit[first].company.upper()], domains=[f"@{domain}"])}
    )
    await session.commit()

    _, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
    )
    names = set(found(out))
    assert not failed
    assert names
    assert first not in names
    assert second not in names
    assert all(hit[n].company != hit[first].company for n in names)


async def test_a_search_is_capped_by_the_credits_left_after_the_outreach_reserve(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = search.rules.model_copy(update={"credits": 5})
    await session.commit()
    # Five left, a fifth kept for finding and verifying addresses: four records at most.
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 20}, role=SOURCER
    )
    assert not failed
    assert len(found(out)) == 4
    assert ctx.credits == 4


async def test_records_skipped_as_already_in_the_search_still_count_toward_the_cap(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    first = await fake_people.FakePeople().search(query_from_brief(search.brief), limit=2)
    for hit in first.hits:
        await outreach.candidate(session, setup, name=hit.name, linkedin=hit.linkedin)
    search.rules = search.rules.model_copy(update={"credits": 5})
    await session.commit()
    # Four records may be read; the first two returned are already in the search, so the
    # search stops at the four it paid for rather than reading another page.
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 20}, role=SOURCER
    )
    assert not failed
    assert len(found(out)) == 2
    assert ctx.credits == 4


async def test_a_search_with_no_people_search_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user, "off")
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
    )
    assert failed
    assert string(out["error"]).startswith("People search isn't available")
    assert ctx.credits == 0


async def test_a_search_pdl_fails_is_reported_not_charged(
    session: AsyncSession, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    setup = await with_pdl(session, make_user, "unreachable")
    with caplog.at_level("WARNING", logger="parley.agents"):
        ctx, out, failed = await run_tool(
            session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
        )
    assert not failed
    assert out["found"] == []
    assert out["searched"] == []
    assert out["errors"]
    assert "couldn't be reached" in string(items(out["errors"])[0])
    assert ctx.credits == 0
    assert any("People Data Labs failed" in r.getMessage() for r in caplog.records)


async def test_pdl_out_of_credits_is_an_error_for_parley_and_charges_nothing(
    session: AsyncSession, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    setup = await with_pdl(session, make_user, "out-of-credits")
    with caplog.at_level("INFO", logger="parley.agents"):
        ctx, out, failed = await run_tool(
            session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
        )
    assert not failed
    assert out["found"] == []
    assert ctx.credits == 0
    assert ctx.inputs.pdl_out_of_credits
    assert not ctx.inputs.searched
    [logged] = [r for r in caplog.records if "People Data Labs" in r.getMessage()]
    assert logged.levelname == "ERROR"
    assert "no credits left" in logged.getMessage()


async def test_a_rate_limited_search_waits_out_the_minute_and_isnt_an_outage(
    session: AsyncSession,
    make_user: MakeUser,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # PDL's 429 gives no wait, and asking again within the minute is refused again: the search
    # waits until the fake's stand-in for that minute is up.
    monkeypatch.setattr(fake_people, "RATE_WINDOW", 0.3)
    setup = await with_pdl(session, make_user, "rate-limited")
    waits: list[float] = []
    sleep = asyncio.sleep

    async def wait(seconds: float) -> None:
        waits.append(seconds)
        await sleep(seconds)

    monkeypatch.setattr("app.agents.tools.sourcer.asyncio.sleep", wait)
    with caplog.at_level("INFO", logger="parley.agents"):
        ctx, out, failed = await run_tool(
            session, setup.user, setup.search, "search_people", {"limit": 3}, role=SOURCER
        )
    assert not failed
    assert len(found(out)) == 3
    assert out["errors"] == []
    # One wait, the rest of the minute and a second over (asyncio.sleep(0) elsewhere aside).
    [waited] = [w for w in waits if w]
    assert 0.3 <= waited <= 1.31
    assert ctx.credits == 3
    assert not [r for r in caplog.records if "People Data Labs" in r.getMessage()]


class _AlwaysLimited:
    """People Data Labs refusing every search for its per-minute limit, with no wait given."""

    rate_window = 0.2

    async def search(self, query: Query, *, limit: int, cursor: str | None) -> SearchPage:
        raise ProviderError("pdl", "answered 429", status=429)


async def test_a_run_waits_out_rate_limits_only_up_to_its_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three searches in one run against a limit that never lifts wait no longer than the
    run's budget in total, so the round ends well inside its activity timeout. The search past
    the budget gets the refusal at once."""
    monkeypatch.setattr(sourcer, "RATE_BUDGET", 3.0)
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.agents.tools.sourcer.asyncio.sleep", wait)
    inputs = RunInputs()
    provider = cast(PeopleProvider, _AlwaysLimited())
    for _ in range(3):
        with pytest.raises(ProviderError) as refused:
            await sourcer.search_page(
                provider, cast(Query, None), limit=5, cursor=None, inputs=inputs
            )
        assert refused.value.rate_limited
    assert sum(waits) <= 3.0
    assert len(waits) == 2
    assert inputs.rate_waited == pytest.approx(sum(waits))


async def test_a_search_pdl_matches_no_one_in_says_so_and_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    # A role in Halifax only: a remote one would search every city.
    criteria = search.brief.criteria.value.model_copy(update={"locations": ["Halifax"]})
    role = search.brief.role.value.model_copy(update={"location": "Halifax, NS"})
    search.brief = search.brief.model_copy(
        update={
            "criteria": search.brief.criteria.model_copy(update={"value": criteria}),
            "role": search.brief.role.model_copy(update={"value": role}),
        }
    )
    await session.commit()
    ctx, out, failed = await run_tool(
        session, setup.user, setup.search, "search_people", {"limit": 5}, role=SOURCER
    )
    assert not failed
    assert out["found"] == []
    assert out["errors"] == []
    assert ctx.inputs.no_match
    assert ctx.credits == 0


async def test_enriching_charges_one_credit_and_fills_in_the_address(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert not failed
    assert out["emails"] == AMARA.emails
    assert ctx.credits == 1
    person = await session.get(Person, c.person_id)
    assert person is not None
    assert addresses.emails_of(person) == AMARA.emails
    assert "ledger" in person.profile.skills


async def test_enriching_never_takes_an_address_another_of_the_recruiters_people_has(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    await outreach.candidate(session, setup, name="Amara O.", email=AMARA.emails[0], linkedin=None)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert not failed
    assert out["emails"] == []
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
    person.profile = Profile()
    await session.commit()
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert not failed
    assert obj(out["profile"])["title"] == "Senior Software Engineer"
    assert ctx.credits == 1


async def test_enriching_someone_pdl_doesnt_know_fails_and_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    c = await outreach.candidate(
        session, setup, name="Nobody Known", email=None, linkedin=None, company="Nowhere"
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert failed
    assert out["error"] == "People Data Labs had nothing more on Nobody Known."
    assert ctx.credits == 0


@pytest.mark.parametrize("mode", ["unreachable", "refused"])
async def test_enriching_while_pdl_fails_charges_nothing(
    session: AsyncSession, make_user: MakeUser, mode: fake_people.Mode
) -> None:
    setup = await with_pdl(session, make_user, mode)
    c = await outreach.candidate(
        session, setup, name=AMARA.name, email=None, linkedin=AMARA.linkedin
    )
    ctx, _, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert failed
    assert ctx.credits == 0


async def test_enriching_needs_people_search(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await with_pdl(session, make_user, "off")
    c = await outreach.candidate(session, setup)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(c.id)},
        role=SOURCER,
    )
    assert failed
    assert string(out["error"]).startswith("People search isn't available")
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
            session,
            mine.user,
            mine.search,
            "enrich_profile",
            {"candidate_id": candidate_id},
            role=SOURCER,
        )
        assert failed
        assert out["error"] == error
        assert ctx.credits == 0
    person = await session.get(Person, their_candidate.person_id)
    assert person is not None
    await session.refresh(person)
    assert person.emails == []


async def test_importing_a_bare_profile_url_fills_it_in_for_one_credit(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(body=AMARA.linkedin or ""),
    )
    assert not failed
    assert out["added"] == 1
    assert out["enriched"] == 1
    assert ctx.credits == 1
    [cid] = items(out["candidate_ids"])
    c = await session.get(Candidate, uuid.UUID(string(cid)))
    assert c is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    assert person.name == AMARA.name
    assert person.profile.title == AMARA.title


async def test_importing_without_people_search_adds_the_url_uncharged(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user, "off")
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(body=AMARA.linkedin or ""),
    )
    assert not failed
    assert out["added"] == 1
    assert out["enriched"] == 0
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
        session,
        setup.user,
        setup.search,
        "enrich_profile",
        {"candidate_id": str(elsewhere.id)},
        role=SOURCER,
    )
    assert failed
    assert out["error"] == f"{elsewhere.id} isn't a candidate in this search."
    assert ctx.credits == 0


async def _with_credits(session: AsyncSession, search: Search, n: int) -> None:
    row = await session.get(Search, search.id)
    assert row is not None
    row.rules = row.rules.model_copy(update={"credits": n})
    await session.commit()


async def test_pasted_urls_fill_in_only_as_many_profiles_as_the_credits_allow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    await _with_credits(session, setup.search, 2)
    urls = [f"https://www.linkedin.com/in/pasted-person-{n}" for n in range(4)]
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(body="\n".join(urls)),
    )
    assert not failed
    assert (out["added"], out["enriched"], out["waiting_for_credits"]) == (4, 2, 2)
    assert ctx.credits == 2
    assert string(items(out["problems"])[0]).startswith(
        "This search ran out of provider credits after filling in 2 people, so 2 people are "
        "added without a profile."
    )
    [asked] = ctx.inputs.proposals
    decision = await session.get(Decision, uuid.UUID(asked))
    assert decision is not None
    assert decision.kind == "proposal"
    assert decision.resolved_at is None
    assert any(card.type == "proposal" for card in ctx.cards)


async def test_a_search_out_of_credits_still_imports_a_csv(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    await _with_credits(session, setup.search, 0)
    text = (FIXTURES / "sales-navigator.csv").read_text()
    stored = storage.put(
        setup.user.id,
        name="sales-navigator.csv",
        content_type="text/csv",
        data=text.encode(),
        pages=None,
        text=text,
        search_id=setup.search.id,
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(files=[FileRef(key=stored.key, name=stored.name)]),
    )
    assert not failed
    assert out["added"] == 2
    assert out["waiting_for_credits"] == 0
    assert ctx.credits == 0


class _Untitled(fake_people.FakePeople):
    """PDL matches the URL but has no current job for the person."""

    async def enrich(
        self,
        *,
        linkedin: str | None = None,
        email: str | None = None,
        name: str | None = None,
        company: str | None = None,
        provider_id: str | None = None,
    ) -> PersonHit | None:
        hit = await super().enrich(
            linkedin=linkedin, email=email, name=name, company=company, provider_id=provider_id
        )
        return None if hit is None else replace(hit, title="", company="")


async def test_a_pasted_url_is_looked_up_once_even_when_pdl_has_no_title_for_it(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await with_pdl(session, make_user)
    monkeypatch.setattr(sourcer, "people_search", lambda _user: _Untitled())
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(body="https://www.linkedin.com/in/between-jobs"),
    )
    assert not failed
    assert out["added"] == 1
    assert ctx.credits == 1


async def test_a_person_pdl_labels_personal_keeps_that_address_first(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await with_pdl(session, make_user)
    lucas = next(p for p in fake_people.POOL if p.name == "Lucas Bergeron")
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "import_people",
        {"notes": ""},
        role=SOURCER,
        inputs=RunInputs(body=lucas.linkedin or ""),
    )
    assert not failed
    [cid] = items(out["candidate_ids"])
    c = await session.get(Candidate, uuid.UUID(string(cid)))
    assert c is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    await session.refresh(person)
    assert [(r.email, r.kind) for r in addresses.ordered(person.emails)] == [
        ("lucas.bergeron@personal.example", "personal"),
        ("lucas@brightledger.example", "work"),
    ]
