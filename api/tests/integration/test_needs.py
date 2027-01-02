"""Needs you (open decisions and failed connections), approving a batch, the needs and stats
cards, the never-contact list and the Activity screen."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, replies
from app.cards import MODULES
from app.cards.base import CARD_TYPES
from app.replies import Reading
from app.tables import Activity, Candidate, Person, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


def test_every_card_type_has_a_module() -> None:
    assert set(CARD_TYPES) == set(MODULES)


async def propose(session: AsyncSession, setup: outreach.Setup, c: Candidate) -> None:
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )


async def test_needs_you_is_the_open_decisions_hand_offs_first(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    maya = await outreach.candidate(session, setup, stage="new")
    await propose(session, setup, maya)
    keen = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    r = await outreach.reply(session, setup, keen, body="Keen!")
    t = await replies.owned_reply(session, user, r.id)
    assert t is not None
    await replies.apply_reading(session, user, t, Reading("interested", "Keen.", None))
    await session.commit()

    needs = (await client.get("/api/needs")).json()
    assert needs["total"] == 2
    keys = [g["key"] for g in needs["groups"]]
    assert keys == ["handoffs", "replies", "drafts", "people", "proposals", "connections"]
    [handoff] = needs["groups"][0]["items"]
    assert handoff["type"] == "person"
    assert handoff["data"]["handoff_why"] == "Keen."
    [person] = needs["groups"][3]["items"]
    assert person["key"] == f"person:candidate:{maya.id}"
    assert person["decision_id"]
    assert person["search_title"] == "Senior Backend Engineer, Payments"
    narrowed = (await client.get("/api/needs", params={"search": str(setup.search.id)})).json()
    assert narrowed["total"] == 2
    assert (await client.get("/api/needs/count")).json() == {"total": 2}

    [card] = (await client.get("/api/cards", params={"ref": f"needs:user:{user.id}"})).json()
    lines = {g["key"]: (g["count"], g["line"]) for g in card["groups"]}
    assert lines["handoffs"] == (1, "Elena Petrova")
    assert lines["people"] == (1, "Maya Okafor")
    assert card["groups"][0]["first"] == f"person:candidate:{keen.id}"


async def test_closed_searches_leave_needs_you(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await propose(session, setup, await outreach.candidate(session, setup, stage="new"))
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    await session.commit()
    assert (await client.get("/api/needs/count")).json()["total"] == 0


async def test_the_stats_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="replied")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC) - timedelta(days=1)
    )
    await outreach.reply(session, setup, c)
    await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    [card] = (
        await client.get("/api/cards", params={"ref": f"stats:search:{setup.search.id}"})
    ).json()
    assert card["funnel"] == {
        "sourced": 2,
        "qualified": 2,
        "contacted": 1,
        "replied": 1,
        "interested": 0,
        "handed_off": 0,
    }
    assert card["reply_rate"] == 100
    assert card["trend"][-1] == 1
    assert card["sent_trend"][-2] == 1


async def test_someone_contacted_who_then_declines_still_counts_as_qualified(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="declined")
    await outreach.message(session, setup, c, status="sent", sent_at=datetime.now(UTC))
    await outreach.candidate(session, setup, name="Dan Ray", stage="declined")
    [card] = (
        await client.get("/api/cards", params={"ref": f"stats:search:{setup.search.id}"})
    ).json()
    assert card["funnel"]["qualified"] == 1
    assert card["funnel"]["contacted"] == 1


async def test_the_never_contact_list(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="approved")
    assert (await client.get("/api/never-contact")).json() == []

    r = await client.post("/api/never-contact", json={"value": " MAYA@lumenpay.example "})
    assert r.status_code == 201, r.text
    entry = r.json()
    assert entry["reason"] == "by_you"
    assert entry["person_id"] == str(c.person_id)
    await session.refresh(c)
    assert c.stage == "declined"
    # Someone Parley hasn't met yet is added as a person, so finding them later matches.
    r = await client.post(
        "/api/never-contact", json={"value": "https://linkedin.com/in/new-person"}
    )
    assert r.status_code == 201
    assert r.json()["name"] == "New Person"
    assert (await client.post("/api/never-contact", json={"value": "nope"})).status_code == 422
    listed = (await client.get("/api/never-contact")).json()
    assert len(listed) == 2

    assert (await client.delete(f"/api/never-contact/{c.person_id}")).status_code == 204
    person = await session.get(Person, c.person_id)
    assert person is not None
    await session.refresh(person)
    assert person.do_not_contact is None
    person.do_not_contact = "opted_out"
    person.do_not_contact_at = datetime.now(UTC)
    await session.commit()
    r = await client.delete(f"/api/never-contact/{c.person_id}")
    assert r.status_code == 409


async def test_activity_reads_as_what_happened(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    await client.post("/api/act", json={"verb": "approve", "ref": f"person:candidate:{maya.id}"})
    await client.post(f"/api/searches/{setup.search.id}/pause")
    await client.post("/api/never-contact", json={"value": "dan@x.example"})
    page = (await client.get("/api/activity")).json()
    texts = [(e["who"], e["text"]) for e in page["entries"]]
    assert texts[:3] == [
        ("You", "dan is on your never-contact list"),
        ("You", "Paused Senior Backend Engineer, Payments"),
        ("You", "Approved Maya Okafor"),
    ]
    # The text already says why someone is on never contact; the stored code isn't shown.
    assert page["entries"][0]["why"] is None
    one = (await client.get("/api/activity", params={"candidate": str(maya.id)})).json()
    assert [e["text"] for e in one["entries"]] == ["Approved Maya Okafor"]
    two = (await client.get("/api/activity", params={"limit": 2})).json()
    assert len(two["entries"]) == 2
    assert two["before"] is not None
    rest = (await client.get("/api/activity", params={"before": two["before"]})).json()
    assert [e["text"] for e in rest["entries"]] == ["Approved Maya Okafor"]
    decisions_only = (await client.get("/api/activity", params={"decisions": True})).json()
    assert len(decisions_only["entries"]) == 3


async def test_taking_over_reads_once_in_activity(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Take over writes its own line, so the stage change under it adds none."""
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="replied")
    r = await client.post(
        "/api/act", json={"verb": "take_over", "ref": f"person:candidate:{maya.id}"}
    )
    assert r.status_code == 200, r.text
    page = (await client.get("/api/activity")).json()
    took = [e for e in page["entries"] if e["text"].startswith("Took over")]
    assert [e["text"] for e in took] == ["Took over the conversation with Maya Okafor"]


async def test_activity_pages_past_rows_with_no_wording(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    later = datetime(2100, 1, 1, tzinfo=UTC)
    for verb, minutes in (("search.paused", 2), ("run.finished", 1), ("search.resumed", 0)):
        session.add(
            Activity(
                user_id=setup.user.id,
                actor="you",
                verb=verb,
                search_id=setup.search.id,
                created_at=later + timedelta(minutes=minutes),
            )
        )
    await session.commit()
    first = (await client.get("/api/activity", params={"limit": 1})).json()
    assert [e["text"] for e in first["entries"]] == ["Paused Senior Backend Engineer, Payments"]
    assert first["before"] is not None
    params = {"limit": 1, "before": first["before"]}
    second = (await client.get("/api/activity", params=params)).json()
    assert [e["text"] for e in second["entries"]] == ["Resumed Senior Backend Engineer, Payments"]


async def test_activity_offers_no_older_page_when_only_rows_with_no_wording_are_left(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    later = datetime(2100, 1, 1, tzinfo=UTC)
    for verb, minutes in (("search.paused", 2), ("run.finished", 1), ("run.finished", 0)):
        session.add(
            Activity(
                user_id=setup.user.id,
                actor="you",
                verb=verb,
                search_id=setup.search.id,
                created_at=later + timedelta(minutes=minutes),
            )
        )
    await session.commit()
    params: dict[str, str | int] = {"limit": 1, "search": str(setup.search.id)}
    page = (await client.get("/api/activity", params=params)).json()
    assert [e["text"] for e in page["entries"]] == ["Paused Senior Backend Engineer, Payments"]
    assert page["before"] is None
