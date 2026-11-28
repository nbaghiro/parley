"""The People Data Labs and Apollo adapters, against `respx` (plan section 12), the query built
from a brief, and the in-process fake used by tests and `make e2e`. Nothing calls a provider."""

import json

import pytest
import respx
from httpx import Response

from app.providers import apollo, fake_people, pdl
from app.providers.fake_people import POOL, FakePeople
from app.providers.people import ProviderError, Query, adapter, hint, query_from_brief
from app.shapes import Brief, Criteria, Role, Section

PDL_SEARCH = "https://api.peopledatalabs.com/v5/person/search"
PDL_ENRICH = "https://api.peopledatalabs.com/v5/person/enrich"
APOLLO_SEARCH = "https://api.apollo.io/api/v1/mixed_people/api_search"
APOLLO_MATCH = "https://api.apollo.io/api/v1/people/match"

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
        {"match": {"job_company_name": "Acme"}}
    ]

    await pdl.PDLProvider("k").search(QUERY, limit=10, cursor="next-1")
    assert json.loads(route.calls[1].request.content)["scroll_token"] == "next-1"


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
async def test_pdl_enrich_and_key_check() -> None:
    route = respx.get(PDL_ENRICH).mock(return_value=Response(200, json={"data": PDL_RECORD}))
    hit = await pdl.PDLProvider("k").enrich(linkedin="https://www.linkedin.com/in/janedoe")
    assert hit is not None and hit.name == "Jane Doe"
    assert route.calls[0].request.url.params["profile"] == "https://www.linkedin.com/in/janedoe"
    respx.get(PDL_ENRICH).mock(return_value=Response(404))
    assert await pdl.PDLProvider("k").enrich(email="x@y.example") is None
    assert await pdl.PDLProvider("k").enrich() is None

    respx.get("https://api.peopledatalabs.com/v5/autocomplete").mock(
        side_effect=[Response(200, json={"data": []}), Response(401)]
    )
    assert await pdl.PDLProvider("k").verify_key() is True
    assert await pdl.PDLProvider("bad").verify_key() is False


APOLLO_PERSON = {
    "id": "ap-1",
    "first_name": "Sam",
    "last_name_obfuscated": "Pa***l",
    "title": "Senior Backend Engineer",
    "organization": {"name": "Quill"},
    "city": "Montreal",
    "state": "Quebec",
    "country": "Canada",
}


@respx.mock
async def test_apollo_search_pages_and_maps_people() -> None:
    route = respx.post(APOLLO_SEARCH).mock(
        return_value=Response(
            200,
            json={
                "people": [APOLLO_PERSON],
                "pagination": {"total_entries": 120, "total_pages": 3},
            },
        )
    )
    page = await apollo.ApolloProvider("k").search(QUERY, limit=25)
    [hit] = page.hits
    assert (hit.name, hit.company, hit.location) == (
        "Sam Pa***l",
        "Quill",
        "Montreal, Quebec, Canada",
    )
    assert hit.email is None and hit.linkedin is None
    assert (page.total, page.cursor) == (120, "2")
    request = route.calls[0].request
    assert request.headers["x-api-key"] == "k"
    sent = json.loads(request.content)
    assert sent["person_titles"] == ["Senior Backend Engineer"]
    assert sent["person_locations"] == ["Toronto"]
    assert sent["q_keywords"] == "payments" and sent["page"] == 1
    # The brief's excluded companies are left out at Apollo, as People Data Labs' must_not does.
    assert sent["organization_not_names"] == ["Acme"]
    await apollo.ApolloProvider("k").search(QUERY, limit=25, cursor="3")
    assert json.loads(route.calls[1].request.content)["page"] == 3


@respx.mock
async def test_apollo_enrich_failures_and_key_check() -> None:
    full = {
        **APOLLO_PERSON,
        "last_name": "Patel",
        "email": "sam@quill.example",
        "linkedin_url": "http://www.linkedin.com/in/sam-patel",
    }
    respx.post(APOLLO_MATCH).mock(return_value=Response(200, json={"person": full}))
    hit = await apollo.ApolloProvider("k").enrich(provider_id="ap-1")
    assert hit is not None and hit.name == "Sam Patel" and hit.email == "sam@quill.example"
    assert hit.linkedin == "https://www.linkedin.com/in/sam-patel"

    respx.post(APOLLO_SEARCH).mock(return_value=Response(403))
    with pytest.raises(ProviderError) as refused:
        await apollo.ApolloProvider("k").search(QUERY, limit=5)
    assert refused.value.rejected

    respx.get("https://api.apollo.io/api/v1/auth/health").mock(
        side_effect=[
            Response(200, json={"healthy": True, "is_logged_in": True}),
            Response(401),
            Response(200, json={"healthy": True, "is_logged_in": False}),
        ]
    )
    assert await apollo.ApolloProvider("k").verify_key() is True
    assert await apollo.ApolloProvider("k").verify_key() is False
    assert await apollo.ApolloProvider("k").verify_key() is False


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


async def test_the_fake_ranks_pages_and_steers_by_key() -> None:
    fake = FakePeople("pdl", "a-good-key")
    first = await fake.search(QUERY, limit=3)
    assert len(first.hits) == 3 and first.cursor == "3"
    assert all(h.provider == "pdl" for h in first.hits)
    assert "Payments" in first.hits[0].title or "payments" in first.hits[0].skills
    second = await fake.search(QUERY, limit=3, cursor=first.cursor)
    assert not {h.provider_id for h in first.hits} & {h.provider_id for h in second.hits}
    assert all((h.email or "").endswith(".example") for h in POOL if h.email)

    assert await FakePeople("pdl", "bad-key-123").verify_key() is False
    with pytest.raises(ProviderError) as refused:
        await FakePeople("apollo", "bad-key-123").search(QUERY, limit=3)
    assert refused.value.rejected
    assert await FakePeople("pdl", "unreachable-key").verify_key() is True
    with pytest.raises(ProviderError):
        await FakePeople("pdl", "unreachable-key").search(QUERY, limit=3)
    assert (await FakePeople("pdl", "empty-key-123").search(QUERY, limit=3)).hits == []
    no_lumen = await fake.search(Query(titles=["Staff Engineer"], exclude=["LUMEN PAY"]), limit=20)
    assert no_lumen.hits and all(h.company != "Lumen Pay" for h in no_lumen.hits)
    enriched = await fake.enrich(linkedin="https://www.linkedin.com/in/ada-lovelace")
    assert enriched is not None and enriched.name == "Ada Lovelace"


async def test_a_slow_key_waits_before_every_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.providers.fake_people.asyncio.sleep", wait)
    slow = FakePeople("pdl", "e2e-pdl-slow-key")
    assert (await slow.search(QUERY, limit=3)).hits
    assert await slow.enrich(linkedin="https://www.linkedin.com/in/ada-lovelace") is not None
    assert await slow.verify_key() is True
    await FakePeople("pdl", "a-good-key").search(QUERY, limit=3)
    assert waits == [fake_people.SLOW_SECONDS, fake_people.SLOW_SECONDS]


def test_tests_get_the_fake_and_keys_are_labelled_by_their_end() -> None:
    assert isinstance(adapter("pdl", "k"), FakePeople)
    assert hint("sk-live-abcd1234") == "Key ending 1234"
    assert hint("short") == "Key saved"
