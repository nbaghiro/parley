"""The People Data Labs adapter, against `respx` (plan section 12), the query built from a
brief, and the in-process fake used by tests and `make e2e`. Nothing calls a provider."""

import json
import uuid

import pytest
import respx
from httpx import Response

from app.providers import fake_people, pdl
from app.providers.fake_people import POOL, FakePeople
from app.providers.people import ProviderError, Query, people_search, query_from_brief
from app.shapes import Brief, Criteria, Role, Section

PDL_SEARCH = "https://api.peopledatalabs.com/v5/person/search"
PDL_ENRICH = "https://api.peopledatalabs.com/v5/person/enrich"

QUERY = Query(
    titles=["Senior Backend Engineer"],
    locations=["Toronto"],
    keywords=["payments"],
    exclude=["Acme"],
)

PDL_RECORD = {
    "id": "pdl-1",
    "full_name": "jane doe",
    "job_title": "staff engineer",
    "job_company_name": "lumen pay",
    "location_name": "toronto, ontario, canada",
    "work_email": "jane@lumenpay.example",
    "linkedin_url": "linkedin.com/in/janedoe",
    "skills": ["go", "payments"],
    "inferred_years_experience": 9,
    "summary": "Ledgers.",
    "experience": [
        {
            "company": {"name": "lumen pay"},
            "title": {"name": "staff engineer"},
            "start_date": "2021-03",
            "end_date": None,
            "summary": "Ledger rewrite.",
        }
    ],
}


@respx.mock
async def test_pdl_search_maps_records_and_sends_the_query() -> None:
    route = respx.post(PDL_SEARCH).mock(
        return_value=Response(
            200, json={"total": 40, "scroll_token": "next-1", "data": [PDL_RECORD]}
        )
    )
    page = await pdl.PDLProvider("k").search(QUERY, limit=10)
    [hit] = page.hits
    assert (hit.name, hit.title, hit.company) == ("Jane Doe", "Staff Engineer", "Lumen Pay")
    assert hit.email == "jane@lumenpay.example"
    assert hit.linkedin == "https://www.linkedin.com/in/janedoe"
    assert hit.years == 9.0 and hit.skills == ["go", "payments"]
    assert hit.career[0].from_ == "2021-03" and hit.career[0].company == "Lumen Pay"
    assert (page.total, page.cursor) == (40, "next-1")

    sent = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["X-Api-Key"] == "k"
    assert sent["size"] == 10
    must = sent["query"]["bool"]["must"]
    assert must[0] == {"terms": {"location_country": ["canada", "united states"]}}
    assert {"match": {"job_title": "Senior Backend Engineer"}} in must[1]["bool"]["should"]
    assert sent["query"]["bool"]["must_not"][0]["bool"]["should"] == [
        {"match_phrase": {"job_company_name": "Acme"}}
    ]
    # PDL refuses minimum_should_match anywhere in the query.
    assert "minimum_should_match" not in json.dumps(sent)

    await pdl.PDLProvider("k").search(QUERY, limit=10, cursor="next-1")
    assert json.loads(route.calls[1].request.content)["scroll_token"] == "next-1"


# How a plan that withholds locations and contacts answers: `true` in place of each value.
WITHHELD = {
    **PDL_RECORD,
    "location_name": True,
    "location_locality": True,
    "location_country": "canada",
    "work_email": True,
    "inferred_years_experience": None,
    "experience": [
        {
            "company": {"name": "lumen pay"},
            "title": {"name": "staff engineer"},
            "start_date": "2021-03",
        },
        {
            "company": {"name": "northwind"},
            "title": {"name": "engineer"},
            "start_date": "2016-09",
            "end_date": "2021-02",
        },
    ],
}


@respx.mock
async def test_a_withheld_location_is_the_one_city_searched_and_years_come_from_the_career() -> (
    None
):
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"total": 1, "data": [WITHHELD]}))
    [hit] = (await pdl.PDLProvider("k").search(QUERY, limit=1)).hits
    assert hit.location == "Toronto, Canada"
    assert hit.email is None
    assert hit.years is not None and hit.years >= 9.2


@respx.mock
async def test_a_withheld_location_is_only_the_country_when_several_cities_were_searched() -> None:
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"total": 1, "data": [WITHHELD]}))
    two = Query(titles=["Engineer"], locations=["Toronto", "Waterloo"])
    [hit] = (await pdl.PDLProvider("k").search(two, limit=1)).hits
    assert hit.location == "Canada"


def test_career_years_count_from_the_first_start_date() -> None:
    from datetime import date

    from app.shapes import CareerItem

    career = [
        CareerItem(**{"from": "2021-03", "to": None, "title": "", "company": "", "detail": ""}),
        CareerItem(
            **{"from": "2016-09", "to": "2021-02", "title": "", "company": "", "detail": ""}
        ),
        CareerItem(**{"from": None, "to": None, "title": "", "company": "", "detail": ""}),
    ]
    assert pdl.career_years(career, today=date(2026, 9, 1)) == 10.0
    assert pdl.career_years(career[2:], today=date(2026, 9, 1)) is None
    assert (
        pdl.career_years(
            [CareerItem(**{"from": "2019", "to": None, "title": "", "company": "", "detail": ""})],
            today=date(2026, 1, 1),
        )
        == 7.0
    )


@respx.mock
async def test_pdl_personal_addresses_are_dropped_and_no_match_is_empty() -> None:
    record = {**PDL_RECORD, "work_email": "jane@gmail.com"}
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"data": [record]}))
    [hit] = (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits
    assert hit.email is None
    respx.post(PDL_SEARCH).mock(return_value=Response(404, json={"error": "no records"}))
    assert (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits == []


@respx.mock
async def test_pdl_failures_raise_rather_than_look_like_no_one() -> None:
    respx.post(PDL_SEARCH).mock(return_value=Response(401))
    with pytest.raises(ProviderError) as refused:
        await pdl.PDLProvider("k").search(QUERY, limit=5)
    assert refused.value.rejected
    respx.post(PDL_SEARCH).mock(return_value=Response(500))
    with pytest.raises(ProviderError) as broken:
        await pdl.PDLProvider("k").search(QUERY, limit=5)
    assert not broken.value.rejected
    assert str(broken.value) == "People Data Labs: answered 500"


@respx.mock
async def test_pdl_enrich() -> None:
    route = respx.get(PDL_ENRICH).mock(return_value=Response(200, json={"data": PDL_RECORD}))
    hit = await pdl.PDLProvider("k").enrich(linkedin="https://www.linkedin.com/in/janedoe")
    assert hit is not None and hit.name == "Jane Doe"
    assert route.calls[0].request.url.params["profile"] == "https://www.linkedin.com/in/janedoe"
    respx.get(PDL_ENRICH).mock(return_value=Response(404))
    assert await pdl.PDLProvider("k").enrich(email="x@y.example") is None
    assert await pdl.PDLProvider("k").enrich() is None


def test_the_query_comes_from_the_brief() -> None:
    brief = Brief(
        role=Section[Role](
            value=Role(title="Senior Backend Engineer", location="Toronto or remote in Canada")
        ),
        criteria=Section[Criteria](
            value=Criteria(
                must=[
                    "Go or Java in production",
                    "6+ years backend",
                    "payments experience",
                    "A long requirement that reads like a sentence and isn't a keyword",
                ],
                exclude=["Acme"],
            )
        ),
    )
    q = query_from_brief(brief)
    assert q.titles == ["Senior Backend Engineer"]
    assert q.locations == ["Toronto"]
    assert q.keywords == ["Go or Java", "payments"]
    assert q.exclude == ["Acme"]


async def test_the_fake_ranks_pages_and_steers_by_mode() -> None:
    fake = FakePeople("on")
    first = await fake.search(QUERY, limit=3)
    assert len(first.hits) == 3 and first.cursor == "3"
    assert all(h.provider == "pdl" for h in first.hits)
    assert "Payments" in first.hits[0].title or "payments" in first.hits[0].skills
    second = await fake.search(QUERY, limit=3, cursor=first.cursor)
    assert not {h.provider_id for h in first.hits} & {h.provider_id for h in second.hits}
    assert all((h.email or "").endswith(".example") for h in POOL if h.email)

    with pytest.raises(ProviderError) as refused:
        await FakePeople("refused").search(QUERY, limit=3)
    assert refused.value.rejected
    with pytest.raises(ProviderError) as down:
        await FakePeople("unreachable").enrich(linkedin="https://www.linkedin.com/in/x")
    assert not down.value.rejected
    assert (await FakePeople("empty").search(QUERY, limit=3)).hits == []
    no_lumen = await fake.search(Query(titles=["Staff Engineer"], exclude=["LUMEN PAY"]), limit=20)
    assert no_lumen.hits and all(h.company != "Lumen Pay" for h in no_lumen.hits)
    enriched = await fake.enrich(linkedin="https://www.linkedin.com/in/ada-lovelace")
    assert enriched is not None and enriched.name == "Ada Lovelace"


async def test_slow_mode_waits_before_every_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.providers.fake_people.asyncio.sleep", wait)
    slow = FakePeople("slow")
    assert (await slow.search(QUERY, limit=3)).hits
    assert await slow.enrich(linkedin="https://www.linkedin.com/in/ada-lovelace") is not None
    await FakePeople("on").search(QUERY, limit=3)
    assert waits == [fake_people.SLOW_SECONDS, fake_people.SLOW_SECONDS]


def test_the_fake_is_switched_per_account(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.settings import get_settings

    class Someone:
        id = uuid.uuid4()

    user = Someone()
    assert people_search(user) is None  # type: ignore[arg-type]
    fake_people.set_mode(user.id, "empty")
    found = people_search(user)  # type: ignore[arg-type]
    assert isinstance(found, FakePeople) and found.mode == "empty"
    fake_people.set_mode(user.id, "off")
    assert people_search(user) is None  # type: ignore[arg-type]

    # Without the fakes it's PDL on Parley's key, or nothing when the key isn't set.
    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", frozenset())
    monkeypatch.setattr(settings, "pdl_api_key", "")
    assert people_search(user) is None  # type: ignore[arg-type]
    monkeypatch.setattr(settings, "pdl_api_key", "platform-key")
    assert isinstance(people_search(user), pdl.PDLProvider)  # type: ignore[arg-type]


def test_locations_match_the_city_on_pdl() -> None:
    q = Query(titles=["Engineer"], locations=["Toronto, ON", "Greater Toronto Area", "Waterloo"])
    must = pdl.es_query(q)["bool"]["must"]
    assert must[2] == {
        "bool": {
            "should": [
                {"match": {"location_locality": "Toronto"}},
                {"match": {"location_locality": "Waterloo"}},
            ]
        }
    }
