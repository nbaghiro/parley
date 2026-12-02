"""Needs you (open decisions and failed connections), approving a batch, the needs and stats
cards, the never-contact list and the Activity screen."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions, replies
from app.cards import MODULES
from app.cards.base import CARD_TYPES
from app.replies import Reading
from app.signals import RecordingClient
from app.tables import Candidate, Person, User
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
    assert handoff["type"] == "person" and handoff["data"]["handoff_why"] == "Keen."
    [person] = needs["groups"][3]["items"]
    assert person["key"] == f"person:candidate:{maya.id}" and person["decision_id"]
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


async def test_approving_a_batch_from_needs_you(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    people = [
        await outreach.candidate(session, setup, name=name, stage="new")
        for name in ("Maya Okafor", "Dan Ray", "Leah Park")
    ]
    for c in people:
        await propose(session, setup, c)
    await session.commit()
    open_ = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    ids = [str(d.id) for d in open_[:2]]
    r = await client.post("/api/needs/approve", json={"decision_ids": ids})
    assert r.status_code == 200 and r.json() == {"approved": 2}
    assert (await client.get("/api/needs/count")).json()["total"] == 1
    assert len(sent.named("CandidateWorkflow")) == 2
    r = await client.post("/api/needs/approve", json={"decision_ids": ids})
    assert r.status_code == 404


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
    assert card["reply_rate"] == 100 and card["trend"][-1] == 1 and card["sent_trend"][-2] == 1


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
    assert entry["reason"] == "by_you" and entry["person_id"] == str(c.person_id)
    await session.refresh(c)
    assert c.stage == "declined"
    # Someone Parley hasn't met yet is added as a person, so finding them later matches.
    r = await client.post(
        "/api/never-contact", json={"value": "https://linkedin.com/in/new-person"}
    )
    assert r.status_code == 201 and r.json()["name"] == "New Person"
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
    await client.patch(f"/api/searches/{setup.search.id}", json={"status": "paused"})
    await client.post("/api/never-contact", json={"value": "dan@x.example"})
    page = (await client.get("/api/activity")).json()
    texts = [(e["who"], e["text"]) for e in page["entries"]]
    assert texts[:3] == [
        ("You", "dan is on your never-contact list"),
        ("You", "Paused Senior Backend Engineer, Payments"),
        ("You", "Approved Maya Okafor"),
    ]
    one = (await client.get("/api/activity", params={"candidate": str(maya.id)})).json()
    assert [e["text"] for e in one["entries"]] == ["Approved Maya Okafor"]
    two = (await client.get("/api/activity", params={"limit": 2})).json()
    assert len(two["entries"]) == 2 and two["before"] is not None
    rest = (await client.get("/api/activity", params={"before": two["before"]})).json()
    assert [e["text"] for e in rest["entries"]] == ["Approved Maya Okafor"]
    decisions_only = (await client.get("/api/activity", params={"decisions": True})).json()
    assert len(decisions_only["entries"]) == 3


async def test_another_recruiters_rows_are_never_visible(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, email="a@example.com")
    c = await outreach.candidate(session, setup, stage="new")
    await propose(session, setup, c)
    m = await outreach.message(session, setup, c)
    await session.commit()
    sign_in(client, await make_user(email="b@example.com"))
    assert (await client.get("/api/needs")).json()["total"] == 0
    assert (await client.get("/api/searches")).json() == []
    assert (await client.get(f"/api/searches/{setup.search.id}")).status_code == 404
    assert (await client.get("/api/messages", params={"candidate": str(c.id)})).status_code == 404
    assert (await client.get(f"/api/people/{c.person_id}/timeline")).status_code == 404
    assert (
        await client.get("/api/turns", params={"search": str(setup.search.id)})
    ).status_code == 404
    assert (
        await client.get("/api/activity", params={"search": str(setup.search.id)})
    ).status_code == 404
    keys = [f"person:candidate:{c.id}", f"draft:message:{m.id}", f"stats:search:{setup.search.id}"]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [x["reason"] for x in cards] == ["not_found"] * 3
    for verb, key in (("approve", keys[0]), ("approve", keys[1]), ("discard", keys[1])):
        r = await client.post("/api/act", json={"verb": verb, "ref": key})
        assert r.status_code == 404, verb
    d = (await decisions.open_for(session, user_id=setup.user.id))[0]
    r = await client.post("/api/needs/approve", json={"decision_ids": [str(d.id)]})
    assert r.status_code == 404
    r = await client.delete(f"/api/never-contact/{c.person_id}")
    assert r.status_code == 404
    still = await session.get(Candidate, c.id)
    assert still is not None
    await session.refresh(still)
    assert still.stage == "new"
    assert (await session.scalars(select(Person))).all()[0].do_not_contact is None


async def test_a_persons_timeline_spans_their_searches(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    from app.tables import Search

    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    earlier = Search(
        user_id=setup.user.id, title="Earlier", status="closed", closed_reason="filled"
    )
    session.add(earlier)
    await session.flush()
    before = Candidate(
        user_id=setup.user.id, search_id=earlier.id, person_id=c.person_id, stage="contacted"
    )
    session.add(before)
    await session.commit()
    await outreach.message(session, setup, before, status="sent", sent_at=datetime.now(UTC))
    await outreach.message(session, setup, c)
    timeline = (await client.get(f"/api/people/{c.person_id}/timeline")).json()
    assert [t["search_title"] for t in timeline] == ["Earlier", "Senior Backend Engineer, Payments"]
    history = (await client.get("/api/messages", params={"candidate": str(c.id)})).json()
    assert [m["status"] for m in history["messages"]] == ["draft"]
