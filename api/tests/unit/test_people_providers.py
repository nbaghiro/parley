"""The People Data Labs adapter, against `respx` (`.docs/testing.md`), the query built from a
brief, and the in-process fake used by tests and `make e2e`. Nothing calls a provider."""

import asyncio
import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
import respx
from httpx import ConnectError, Headers, ReadTimeout, Response

from app.providers import fake_people, pdl
from app.providers.fake_people import POOL, FakePeople
from app.providers.people import ProviderError, Query, people_search, query_from_brief
from app.settings import get_settings
from app.shapes import Brief, CareerItem, Criteria, Role, Section
from app.tables import User

PDL_SEARCH = "https://api.peopledatalabs.com/v5/person/search"
PDL_ENRICH = "https://api.peopledatalabs.com/v5/person/enrich"

QUERY = Query(
    titles=["Senior Backend Engineer"],
    locations=["Toronto"],
    keywords=["payments"],
    exclude=["Acme"],
)

# The titles a payments brief searches for (`app.demo.payments_brief`).
PAYMENTS = replace(QUERY, titles=["Senior Backend Engineer", "Staff Engineer", "Backend Lead"])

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
    assert hit.emails == ["jane@lumenpay.example"]
    assert hit.linkedin == "https://www.linkedin.com/in/janedoe"
    assert hit.years == 9.0
    assert hit.skills == ["go", "payments"]
    assert hit.career[0].from_ == "2021-03"
    assert hit.career[0].company == "Lumen Pay"
    assert (page.total, page.cursor) == (40, "next-1")

    sent = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["X-Api-Key"] == "k"
    assert sent["size"] == 10
    must = sent["query"]["bool"]["must"]
    assert must[0] == {"terms": {"location_country": ["canada", "united states"]}}
    backend = ["*backend*", "*back end*", "*back-end*"]
    engineer = ["*engineer*", "*developer*"]
    assert must[1] == {
        "bool": {
            "should": [
                {
                    "bool": {
                        "must": [
                            {"bool": {"should": [{"wildcard": {"job_title": p}} for p in words]}}
                            for words in (backend, engineer)
                        ]
                    }
                }
            ]
        }
    }
    assert must[2] == {"bool": {"should": [{"match": {"location_locality": "toronto"}}]}}
    # A keyword is one whole skill, or every word of it in the summary.
    assert must[3] == {
        "bool": {
            "should": [
                {"match": {"skills": "payments"}},
                {"bool": {"must": [{"match": {"summary": "payments"}}]}},
            ]
        }
    }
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
    assert hit.emails == []
    assert hit.years is not None
    assert hit.years >= 9.2


@respx.mock
async def test_a_withheld_location_is_only_the_country_when_several_cities_were_searched() -> None:
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"total": 1, "data": [WITHHELD]}))
    two = Query(titles=["Engineer"], locations=["Toronto", "Waterloo"])
    [hit] = (await pdl.PDLProvider("k").search(two, limit=1)).hits
    assert hit.location == "Canada"


def test_career_years_count_from_the_first_start_date() -> None:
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
async def test_pdl_keeps_every_address_it_gives_and_no_match_is_empty() -> None:
    personal = {"personal_emails": ["Jane.Doe@gmail.com", "jd@yahoo.com"]}
    both = {**PDL_RECORD, **personal, "recommended_personal_email": "jane.doe@gmail.com"}
    personal_only = {**PDL_RECORD, **personal, "work_email": None}
    withheld = {**PDL_RECORD, "work_email": True, "personal_emails": True}
    respx.post(PDL_SEARCH).mock(
        return_value=Response(200, json={"data": [both, personal_only, withheld]})
    )
    hits = (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits
    assert [h.emails for h in hits] == [
        ["jane@lumenpay.example", "jane.doe@gmail.com", "jd@yahoo.com"],
        ["jane.doe@gmail.com", "jd@yahoo.com"],
        [],
    ]
    respx.post(PDL_SEARCH).mock(return_value=Response(404, json={"error": "no records"}))
    assert (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits == []


@respx.mock
async def test_pdl_says_which_addresses_are_personal() -> None:
    record = {**PDL_RECORD, "personal_emails": ["jane@doe.example"]}
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"data": [record]}))
    [hit] = (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits
    # A personal address at a domain no list of mail providers knows is still personal.
    assert hit.kinds == {"jane@lumenpay.example": "work", "jane@doe.example": "personal"}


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
async def test_an_answer_pdl_sent_that_isnt_readable_raises_rather_than_look_like_no_one() -> None:
    for answer in (
        Response(200, text="<html>Service Unavailable</html>"),
        Response(200, json=["not", "an", "object"]),
        Response(200, json={"data": "nobody"}),
    ):
        respx.post(PDL_SEARCH).mock(return_value=answer)
        with pytest.raises(ProviderError) as unread:
            await pdl.PDLProvider("k").search(QUERY, limit=5)
        assert not unread.value.rejected
        respx.get(PDL_ENRICH).mock(return_value=answer)
        with pytest.raises(ProviderError):
            await pdl.PDLProvider("k").enrich(linkedin="https://www.linkedin.com/in/janedoe")


@respx.mock
async def test_an_odd_value_in_one_record_costs_that_field_and_not_the_page() -> None:
    odd = {
        **PDL_RECORD,
        "id": 7,
        "full_name": "sam lee",
        "skills": ["go", None, True],
        "experience": [None, {"title": {"name": True}, "company": True, "start_date": "2019"}],
    }
    respx.post(PDL_SEARCH).mock(
        return_value=Response(200, json={"total": 3, "data": [PDL_RECORD, odd, None]})
    )
    good, kept = (await pdl.PDLProvider("k").search(QUERY, limit=5)).hits
    assert good.name == "Jane Doe"
    assert kept.name == "Sam Lee"
    assert kept.provider_id is None
    assert kept.skills == ["go"]
    assert [(c.title, c.company, c.from_) for c in kept.career] == [("", "", "2019")]


@respx.mock
async def test_pdl_enrich() -> None:
    route = respx.get(PDL_ENRICH).mock(return_value=Response(200, json={"data": PDL_RECORD}))
    hit = await pdl.PDLProvider("k").enrich(linkedin="https://www.linkedin.com/in/janedoe")
    assert hit is not None
    assert hit.name == "Jane Doe"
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
    assert q.remote
    assert q.keywords == ["Go or Java", "payments"]
    assert q.exclude == ["Acme"]


def test_a_role_open_to_remote_people_searches_every_city() -> None:
    # What the live test's brief gave: the role says remote, the criteria name only Toronto.
    brief = Brief(
        role=Section[Role](
            value=Role(title="Backend Engineer", location="Toronto or remote in Canada")
        ),
        criteria=Section[Criteria](value=Criteria(locations=["Toronto"])),
    )
    q = query_from_brief(brief)
    assert (q.locations, q.remote) == (["Toronto"], True)
    assert pdl.searched_places(q) == []
    # "Remote" has to be the word, not part of one.
    brief = Brief(role=Section[Role](value=Role(location="Remoteville, ON")))
    assert not query_from_brief(brief).remote


def test_a_must_have_searches_for_its_terms() -> None:
    brief = Brief(
        criteria=Section[Criteria](
            value=Criteria(must=["PostgreSQL at scale", "Payments, billing or ledger systems"])
        )
    )
    q = query_from_brief(brief)
    assert q.keywords == ["PostgreSQL", "Payments, billing or ledger systems"]
    assert [t for k in q.keywords for t in pdl.keyword_terms(k)] == [
        "postgresql",
        "payments",
        "billing",
        "ledger systems",
    ]
    assert pdl.keyword_terms("Experience with the Go runtime") == ["experience go runtime"]
    # Every word of a term has to be in the summary.
    query = pdl.es_query(Query(keywords=["ledger systems"]))
    assert {
        "bool": {"must": [{"match": {"summary": "ledger"}}, {"match": {"summary": "systems"}}]}
    } in (json.loads(json.dumps(query))["bool"]["must"][1]["bool"]["should"])


async def test_the_fake_ranks_pages_and_steers_by_mode() -> None:
    fake = FakePeople("on")
    wide = replace(PAYMENTS, remote=True)
    first = await fake.search(wide, limit=3)
    assert len(first.hits) == 3
    assert first.cursor == "3"
    assert all(h.provider == "pdl" for h in first.hits)
    assert "Payments" in first.hits[0].title or "payments" in first.hits[0].skills
    second = await fake.search(wide, limit=3, cursor=first.cursor)
    assert not {h.provider_id for h in first.hits} & {h.provider_id for h in second.hits}
    assert all(e.endswith(".example") for h in POOL for e in h.emails)
    theo = await fake.enrich(linkedin="https://www.linkedin.com/in/theo-novak-fake")
    assert theo is not None
    assert theo.emails == ["theo.novak@personal.example"]
    lucas = await fake.enrich(linkedin="https://www.linkedin.com/in/lucas-bergeron-fake")
    assert lucas is not None
    assert lucas.emails == ["lucas@brightledger.example", "lucas.bergeron@personal.example"]

    with pytest.raises(ProviderError) as refused:
        await FakePeople("refused").search(QUERY, limit=3)
    assert refused.value.rejected
    with pytest.raises(ProviderError) as down:
        await FakePeople("unreachable").enrich(linkedin="https://www.linkedin.com/in/x")
    assert not down.value.rejected
    assert (await FakePeople("empty").search(QUERY, limit=3)).hits == []
    no_lumen = await fake.search(Query(titles=["Staff Engineer"], exclude=["LUMEN PAY"]), limit=20)
    assert no_lumen.hits
    assert all(h.company != "Lumen Pay" for h in no_lumen.hits)
    enriched = await fake.enrich(linkedin="https://www.linkedin.com/in/ada-lovelace")
    assert enriched is not None
    assert enriched.name == "Ada Lovelace"


async def test_the_fake_matches_every_group_of_the_query_like_pdl() -> None:
    fake = FakePeople("on")

    async def names(query: Query) -> set[str]:
        return {h.name for h in (await fake.search(query, limit=25)).hits}

    # Each group has to match: a title with one of the titles' core words, the city, and
    # "payments" as a skill or in the summary.
    assert await names(PAYMENTS) == {"Amara Osei", "Jonah Whitfield", "Owen Fraser", "Grace Kim"}
    # The Greater Toronto Area takes in Mississauga.
    gta = await names(replace(PAYMENTS, locations=["Greater Toronto Area"]))
    assert "Tomás Silva" in gta
    assert await names(replace(PAYMENTS, companies=["Harbour Bank"])) == {"Owen Fraser"}
    # A company is its whole name, as PDL matches `job_company_name`.
    assert await names(replace(PAYMENTS, companies=["Harbour"])) == set()
    # A remote role searches every city.
    everywhere = await names(replace(PAYMENTS, remote=True))
    assert {"Amara Osei", "Lucas Bergeron", "Chloé Martin"} <= everywhere
    assert "Priyanka Rao" not in everywhere
    # A term is one whole skill or every word of it in the summary, so "at" finds no one, and
    # either side of an "or" will do.
    assert await names(replace(PAYMENTS, keywords=["Rust at scale"])) == set()
    assert await names(replace(PAYMENTS, keywords=["idempotent payment flows"])) == {"Amara Osei"}
    assert await names(replace(PAYMENTS, keywords=["Kafka or Java"])) == {
        "Amara Osei",
        "Jonah Whitfield",
        "Owen Fraser",
    }
    # Nobody in Halifax is PDL's 404, read as an empty page, not everyone else.
    nobody = await fake.search(replace(PAYMENTS, locations=["Halifax, NS"]), limit=5)
    assert nobody.hits == []
    assert nobody.cursor is None


async def test_the_fake_runs_out_of_credits_and_rate_limits_like_pdl() -> None:
    with pytest.raises(ProviderError) as spent:
        await FakePeople("out-of-credits").search(QUERY, limit=3)
    assert spent.value.out_of_credits
    assert not spent.value.rejected
    assert str(spent.value) == "People Data Labs: answered 402"


async def test_the_fake_rate_limits_like_pdl_until_its_minute_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fake_people, "RATE_WINDOW", 0.2)
    user = uuid.uuid4()
    fake_people.set_mode(user, "rate-limited")
    fake = FakePeople(fake_people.mode_for(user), user)
    assert fake.rate_window == 0.2
    # PDL's 429 says nothing about how long to wait, and asking again at once is refused too.
    for _ in range(2):
        with pytest.raises(ProviderError) as limited:
            await fake.search(QUERY, limit=3)
        assert limited.value.rate_limited
        assert limited.value.retry_after is None
    await asyncio.sleep(0.25)
    assert (await fake.search(QUERY, limit=3)).hits
    assert fake_people.mode_for(user) == "on"


@respx.mock
async def test_pdl_out_of_credits_and_rate_limits_say_so() -> None:
    respx.post(PDL_SEARCH).mock(return_value=Response(402, json={"error": {"type": "payment"}}))
    with pytest.raises(ProviderError) as spent:
        await pdl.PDLProvider("k").search(QUERY, limit=5)
    assert spent.value.out_of_credits
    assert not spent.value.rate_limited
    respx.post(PDL_SEARCH).mock(return_value=Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(ProviderError) as limited:
        await pdl.PDLProvider("k").search(QUERY, limit=5)
    assert limited.value.rate_limited
    assert limited.value.retry_after == 30.0
    # PDL's documented 429: no wait given, so the caller waits out the minute.
    respx.get(PDL_ENRICH).mock(
        return_value=Response(
            429, json={"status": 429, "error": {"type": "rate_limit_error", "message": "slow"}}
        )
    )
    with pytest.raises(ProviderError) as unsaid:
        await pdl.PDLProvider("k").enrich(email="x@y.example")
    assert unsaid.value.retry_after is None
    assert pdl.PDLProvider("k").rate_window == 60.0


def test_a_pdl_429_reads_any_reset_header_it_carries() -> None:
    now = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)

    def wait(**headers: str) -> float | None:
        return pdl.rate_wait(Headers({k.replace("_", "-"): v for k, v in headers.items()}), now)

    assert wait() is None
    assert wait(retry_after="12") == 12.0
    assert wait(retry_after="Sat, 02 Jan 2027 12:00:30 GMT") == 30.0
    assert wait(x_ratelimit_reset="20") == 20.0
    assert wait(x_ratelimit_reset=str(int(now.timestamp()) + 45)) == 45.0
    assert wait(x_ratelimit_reset="2027-01-02T12:00:15Z") == 15.0
    assert wait(x_ratelimit_reset="soon") is None


@respx.mock
async def test_a_later_round_asks_pdl_to_leave_out_the_people_the_search_has() -> None:
    route = respx.post(PDL_SEARCH).mock(return_value=Response(404))
    await pdl.PDLProvider("k").search(replace(QUERY, skip_ids=["p1", "p2", "p1"]), limit=5)
    sent = json.loads(route.calls[0].request.content)
    assert {"terms": {"id": ["p1", "p2"]}} in sent["query"]["bool"]["must_not"]
    # PDL takes at most 1,000 elements in an array: the newest 1,000 go.
    ids = [f"p{i}" for i in range(1200)]
    capped = json.loads(json.dumps(pdl.es_query(replace(QUERY, skip_ids=ids))))
    [kept] = [c["terms"]["id"] for c in capped["bool"]["must_not"] if "terms" in c]
    assert kept == ids[200:]


async def test_the_fake_leaves_out_skipped_ids_and_ends_like_pdl() -> None:
    fake = FakePeople("on")
    wide = replace(PAYMENTS, remote=True)
    everyone = await fake.search(wide, limit=25)
    # The last page still carries a scroll token, and the page after it is PDL's 404.
    assert everyone.cursor is not None
    after = await fake.search(wide, limit=25, cursor=everyone.cursor)
    assert (after.hits, after.cursor) == ([], None)
    first = everyone.hits[0].provider_id
    assert first is not None
    rest = await fake.search(replace(wide, skip_ids=[first]), limit=25)
    assert [h.provider_id for h in rest.hits] == [h.provider_id for h in everyone.hits[1:]]


def test_a_remote_role_searches_every_city() -> None:
    q = Query(titles=["Engineer"], locations=["Toronto"], remote=True)
    assert pdl.searched_places(q) == []
    must = pdl.es_query(q)["bool"]
    assert isinstance(must, dict)
    assert "location_locality" not in json.dumps(must)
    brief = Brief(
        criteria=Section[Criteria](
            value=Criteria(titles=["Engineer"], locations=["Toronto", "Remote, Canada"])
        )
    )
    q = query_from_brief(brief)
    assert (q.locations, q.remote) == (["Toronto"], True)
    q = query_from_brief(Brief(criteria=Section[Criteria](value=Criteria(locations=["Toronto"]))))
    assert (q.locations, q.remote) == (["Toronto"], False)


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
    user = User(id=uuid.uuid4(), auth_id="dev:sam@example.com", email="sam@example.com")
    assert people_search(user) is None
    fake_people.set_mode(user.id, "empty")
    found = people_search(user)
    assert isinstance(found, FakePeople)
    assert found.mode == "empty"
    fake_people.set_mode(user.id, "off")
    assert people_search(user) is None

    # Without the fakes it's PDL on Parley's key, or nothing when the key isn't set.
    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", frozenset())
    monkeypatch.setattr(settings, "pdl_api_key", "")
    assert people_search(user) is None
    monkeypatch.setattr(settings, "pdl_api_key", "platform-key")
    assert isinstance(people_search(user), pdl.PDLProvider)


def test_locations_match_the_city_on_pdl() -> None:
    q = Query(titles=["Engineer"], locations=["Toronto, ON", "Waterloo"])
    query = pdl.es_query(q)["bool"]
    assert isinstance(query, dict)
    must = query["must"]
    assert isinstance(must, list)
    assert must[2] == {
        "bool": {
            "should": [
                {"match": {"location_locality": "toronto"}},
                {"match": {"location_locality": "waterloo"}},
            ]
        }
    }


@pytest.mark.parametrize(
    ("location", "localities"),
    [
        ("Toronto, ON", ["toronto"]),
        (
            "Greater Toronto Area",
            [
                "toronto",
                "mississauga",
                "brampton",
                "markham",
                "vaughan",
                "richmond hill",
                "oakville",
            ],
        ),
        (
            "GTA",
            [
                "toronto",
                "mississauga",
                "brampton",
                "markham",
                "vaughan",
                "richmond hill",
                "oakville",
            ],
        ),
        (
            "San Francisco Bay Area",
            [
                "san francisco",
                "oakland",
                "san jose",
                "palo alto",
                "mountain view",
                "sunnyvale",
                "santa clara",
                "redwood city",
                "berkeley",
            ],
        ),
        ("New York City", ["new york", "brooklyn"]),
        ("NYC", ["new york", "brooklyn"]),
        ("New York, NY", ["new york"]),
        ("Kitchener-Waterloo", ["kitchener", "waterloo", "cambridge"]),
        ("Metro Vancouver", ["vancouver", "burnaby", "surrey", "richmond", "north vancouver"]),
        ("Greater Seattle Area", ["seattle", "bellevue", "redmond"]),
        ("Seattle, WA", ["seattle"]),
        ("USA", []),
        ("United States", []),
        ("Canada", []),
    ],
)
def test_a_metro_covers_the_cities_pdl_files_people_under(
    location: str, localities: list[str]
) -> None:
    # PDL's `location_locality` is an exact city: "greater toronto" or "san francisco bay"
    # finds nobody, and a country is already in every query.
    places = pdl.searched_places(Query(locations=[location]))
    assert [p.locality for p in places] == localities
    # A metro's cities are held to its region: "cambridge" alone is also in Massachusetts.
    assert [p.region is not None for p in places] == [len(localities) > 1] * len(localities)


@pytest.mark.parametrize(
    ("title", "same_as"),
    [
        ("Senior Backend Engineer, Payments", "backend engineer"),
        ("Sr. Back-end Developer - Payments", "backend developer"),
        ("Staff Software Engineer (Platform)", "software engineer"),
        ("Principal Back End Engineer | Ledger", "backend engineer"),
    ],
)
def test_a_title_drops_its_qualifiers_and_seniority(title: str, same_as: str) -> None:
    assert pdl.title_patterns(title) == pdl.title_patterns(same_as)


def test_a_title_needs_each_core_word_or_a_spelling_of_it() -> None:
    assert pdl.title_patterns("Senior Backend Engineer") == [
        ["*backend*", "*back end*", "*back-end*"],
        ["*engineer*", "*developer*"],
    ]
    # A short word matches only as a whole word, so "ml" doesn't match "html".
    assert pdl.title_patterns("ML Engineer")[0] == ["ml", "ml *", "* ml", "* ml *"]
    assert pdl.title_patterns("VP of Engineering") == [
        ["vp", "vp *", "* vp", "* vp *"],
        ["*engineering*"],
    ]
    # A level stays when dropping it would leave one word, so "Staff Engineer" isn't every
    # engineer.
    assert pdl.title_patterns("Staff Engineer") == [["*staff*"], ["*engineer*", "*developer*"]]
    assert pdl.title_patterns("Sr Designer")[0] == ["sr", "sr *", "* sr", "* sr *", "*senior*"]


async def test_the_fake_finds_titles_that_have_the_core_words_like_pdl() -> None:
    fake = FakePeople("on")

    async def titles(title: str) -> set[str]:
        hits = (await fake.search(Query(titles=[title], remote=True), limit=25)).hits
        return {h.title for h in hits}

    # What a brief's title "Senior Backend Engineer, Payments" finds on PDL: the backend
    # engineers and developers at any level, on any team and however "backend" is spelled, and
    # not a staff engineer or a backend lead.
    assert await titles("Senior Backend Engineer, Payments") == {
        "Senior Backend Engineer",
        "Senior Backend Engineer, Ledger",
        "Backend Engineer",
        "Backend Developer",
        "Senior Back-End Engineer",
    }
    assert await titles("Backend Lead") == {"Backend Lead"}
    assert await titles("Staff Engineer") == {"Staff Engineer, Payments", "Staff Software Engineer"}
    # "Engineer" also finds developers, "full stack" is spelled three ways, and the words can
    # come in any order.
    assert "Full-Stack Developer" in await titles("Fullstack Engineer")
    assert "Staff Engineer, Payments" in await titles("Payments Engineer")


@respx.mock
async def test_pdl_enrich_asks_by_every_identifier_it_was_given() -> None:
    route = respx.get(PDL_ENRICH).mock(return_value=Response(200, json={"data": PDL_RECORD}))
    hit = await pdl.PDLProvider("k").enrich(
        provider_id="pdl-1", email="jane@lumenpay.example", name="Jane Doe", company="Lumen Pay"
    )
    assert hit is not None
    assert hit.provider_id == "pdl-1"
    assert dict(route.calls.last.request.url.params) == {
        "pdl_id": "pdl-1",
        "email": "jane@lumenpay.example",
        "name": "Jane Doe",
        "company": "Lumen Pay",
    }
    # A name alone doesn't identify anyone, so nothing is asked.
    assert await pdl.PDLProvider("k").enrich(name="Jane Doe") is None
    assert route.call_count == 1


@respx.mock
async def test_a_plan_that_withholds_fields_enriches_to_no_address_and_the_country() -> None:
    # The free plan's enrichment answers `true` for every contact and location field.
    flagged = {
        **PDL_RECORD,
        "work_email": True,
        "recommended_personal_email": True,
        "personal_emails": True,
        "mobile_phone": True,
        "phone_numbers": True,
        "location_name": True,
        "location_locality": True,
        "location_country": "canada",
    }
    respx.get(PDL_ENRICH).mock(return_value=Response(200, json={"data": flagged}))
    hit = await pdl.PDLProvider("k").enrich(provider_id="pdl-1")
    assert hit is not None
    assert (hit.emails, hit.kinds, hit.location) == ([], {}, "Canada")
    assert (hit.name, hit.title) == ("Jane Doe", "Staff Engineer")


@respx.mock
async def test_pdl_enrich_with_no_record_is_no_one() -> None:
    answers: list[dict[str, object]] = [{"data": None}, {"data": {}}, {"status": 200}]
    for answer in answers:
        respx.get(PDL_ENRICH).mock(return_value=Response(200, json=answer))
        assert await pdl.PDLProvider("k").enrich(email="x@y.example") is None


@respx.mock
async def test_pdl_enrich_failures_raise_rather_than_look_like_no_one() -> None:
    respx.get(PDL_ENRICH).mock(return_value=Response(403))
    with pytest.raises(ProviderError) as refused:
        await pdl.PDLProvider("k").enrich(email="x@y.example")
    assert refused.value.rejected
    respx.get(PDL_ENRICH).mock(return_value=Response(429))
    with pytest.raises(ProviderError) as limited:
        await pdl.PDLProvider("k").enrich(email="x@y.example")
    assert not limited.value.rejected
    assert str(limited.value) == "People Data Labs: answered 429"


@respx.mock
async def test_pdl_down_raises_rather_than_look_like_no_one() -> None:
    respx.post(PDL_SEARCH).mock(side_effect=ConnectError("refused"))
    with pytest.raises(ProviderError) as down:
        await pdl.PDLProvider("k").search(QUERY, limit=5)
    assert str(down.value) == "People Data Labs: couldn't be reached (ConnectError)"
    assert not down.value.rejected
    respx.get(PDL_ENRICH).mock(side_effect=ReadTimeout("slow"))
    with pytest.raises(ProviderError):
        await pdl.PDLProvider("k").enrich(email="x@y.example")


@respx.mock
async def test_a_record_with_no_usable_career_has_no_career_or_years() -> None:
    bare = {**PDL_RECORD, "inferred_years_experience": True, "experience": "withheld"}
    respx.post(PDL_SEARCH).mock(return_value=Response(200, json={"data": [bare]}))
    [hit] = (await pdl.PDLProvider("k").search(QUERY, limit=1)).hits
    assert hit.career == []
    assert hit.years is None


def test_career_years_skip_start_dates_that_arent_dates() -> None:
    def started(when: str) -> CareerItem:
        return CareerItem(**{"from": when, "to": None, "title": "", "company": "", "detail": ""})

    today = date(2026, 9, 1)
    assert pdl.career_years([started("2020-13"), started("soon"), started("2022-03")], today) == 4.5
    assert pdl.career_years([started("2020-00"), started("  ")], today) is None
    # A start PDL dates in the future counts as no experience yet, not a negative amount.
    assert pdl.career_years([started("2027-01")], today) == 0.0


def test_the_query_only_has_the_groups_the_brief_gives() -> None:
    query = pdl.es_query(Query(companies=["Lumen Pay", "Northwind"]))
    assert query == {
        "bool": {
            "must": [
                {"terms": {"location_country": ["canada", "united states"]}},
                {
                    "bool": {
                        "should": [
                            {"match": {"job_company_name": "Lumen Pay"}},
                            {"match": {"job_company_name": "Northwind"}},
                        ]
                    }
                },
            ]
        }
    }
