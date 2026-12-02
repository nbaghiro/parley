"""People across searches, the person sheet, and the controls on one person in a search: pause,
resume, send now, cancel in the grace period and take over."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, demo, replies, signals
from app.replies import Reading
from app.shapes import NextStep, dump
from app.signals import RecordingClient
from app.tables import Candidate, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def _second_search(session: AsyncSession, setup: outreach.Setup) -> Search:
    other = Search(
        user_id=setup.user.id,
        title="Staff Engineer, Ledger",
        brief=demo._payments_brief(),
        status="running",
        started_at=datetime.now(UTC),
    )
    session.add(other)
    await session.commit()
    return other


async def test_people_across_searches_filtered_by_stage_search_and_name(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    other = await _second_search(session, setup)
    maya = await outreach.candidate(session, setup, stage="contacted")
    maya.next_step = dump(
        NextStep(kind="send", label="Follow-up", at=datetime.now(UTC) + timedelta(days=2))
    )
    await session.commit()
    await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    await outreach.candidate(session, setup, name="Leah Park", stage="new", search=other)

    page = (await client.get("/api/people")).json()
    assert [p["name"] for p in page["people"]] == ["Leah Park", "Dan Ray", "Maya Okafor"]
    assert page["total"] == 3 and page["counts"]["new"] == 2 and page["counts"]["contacted"] == 1
    first = page["people"][2]
    assert first["search_title"] == "Senior Backend Engineer, Payments"
    assert first["next_step_line"].startswith("Follow-up sends ")
    assert first["next_step_line"].endswith(" unless Maya replies")
    assert first["card_key"] == f"person:candidate:{maya.id}"

    new = (await client.get("/api/people", params={"stage": "new"})).json()
    assert [p["name"] for p in new["people"]] == ["Leah Park", "Dan Ray"] and new["total"] == 2
    both = await client.get("/api/people", params=[("stage", "new"), ("stage", "contacted")])
    assert both.json()["total"] == 3
    in_other = (await client.get("/api/people", params={"search": str(other.id)})).json()
    assert [p["name"] for p in in_other["people"]] == ["Leah Park"]
    assert in_other["counts"]["new"] == 1 and in_other["counts"]["contacted"] == 0
    named = (await client.get("/api/people", params={"q": "may"})).json()
    assert [p["name"] for p in named["people"]] == ["Maya Okafor"]

    one = (await client.get("/api/people", params={"limit": 2})).json()
    assert len(one["people"]) == 2 and one["before"] == one["people"][-1]["candidate_id"]
    rest = (await client.get("/api/people", params={"before": one["before"]})).json()
    assert [p["name"] for p in rest["people"]] == ["Maya Okafor"] and rest["before"] is None
    assert (await client.get("/api/people", params={"stage": "lost"})).status_code == 422


async def test_the_person_sheet_shows_every_search_and_the_timeline(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    other = await _second_search(session, setup)
    maya = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    p = await outreach.person_of(session, maya)
    again = Candidate(user_id=setup.user.id, search_id=other.id, person_id=p.id, stage="new")
    session.add(again)
    await session.commit()

    sheet = (await client.get(f"/api/people/{p.id}")).json()
    assert sheet["name"] == "Maya Okafor" and sheet["reach"]["email_status"] == "verified"
    assert [c["search_title"] for c in sheet["candidates"]] == [
        "Staff Engineer, Ledger",
        "Senior Backend Engineer, Payments",
    ]
    contacted = sheet["candidates"][1]
    assert contacted["stage"] == "contacted" and contacted["can_pause"] is True
    assert contacted["can_take_over"] is True and contacted["next_step_line"] == "Nothing planned"
    timeline = (await client.get(f"/api/people/{p.id}/timeline")).json()
    assert [t["message"]["status"] for t in timeline] == ["sent"]

    r = await client.post(f"/api/people/{p.id}/never-contact")
    assert r.status_code == 200, r.text
    assert r.json()["do_not_contact"] == "by_you"
    assert {c["stage"] for c in r.json()["candidates"]} == {"declined"}


async def test_pause_resume_and_send_now_on_one_person(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    url = f"/api/candidates/{maya.id}"

    r = await client.post(f"{url}/pause")
    assert r.status_code == 200, r.text
    assert r.json()["paused"] is True and r.json()["can_resume"] is True
    refused = await client.post(f"{url}/send_now")
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "Maya Okafor is paused. Resume them first."
    r = await client.post(f"{url}/resume")
    assert r.json()["paused"] is False and r.json()["can_send_now"] is True
    assert (await client.post(f"{url}/send_now")).status_code == 200
    workflow = signals.candidate_workflow(maya.id)
    assert [(s.workflow_id, s.name) for s in sent.sent] == [
        (workflow, "pause"),
        (workflow, "resume"),
        (workflow, "send_now"),
    ]
    assert (await client.post(f"{url}/archive")).status_code == 422


async def test_cancel_in_the_grace_period_puts_the_email_back_to_approve(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, maya, status="approved")
    url = f"/api/candidates/{maya.id}"

    card = (await client.get("/api/cards", params={"ref": f"draft:message:{m.id}"})).json()[0]
    assert card["can_cancel"] is True
    r = await client.post(f"{url}/cancel")
    assert r.status_code == 200, r.text
    assert r.json()["waiting_message_id"] is None and r.json()["can_cancel"] is False
    await session.refresh(m)
    assert m.status == "draft"
    asked = await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=m.id
    )
    assert asked is not None
    assert sent.named("cancel")[0].args == {"message_id": str(m.id)}
    again = await client.post(f"{url}/cancel")
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == "Nothing is waiting to go to Maya Okafor."


async def test_take_over_hands_the_person_over_and_stops_what_was_waiting(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    follow_up = await outreach.message(session, setup, maya, key="step:1")

    r = await client.post(f"/api/candidates/{maya.id}/take_over")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "handed_off" and r.json()["can_take_over"] is False
    await session.refresh(follow_up)
    assert follow_up.status == "cancelled"
    assert sent.named("stop")

    dan = await outreach.candidate(session, setup, name="Dan Ray")
    refused = await client.post(f"/api/candidates/{dan.id}/take_over")
    assert refused.status_code == 409
    assert "hasn't been written to yet" in refused.json()["detail"]["message"]


async def test_take_over_answers_an_open_reply(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    maya = await outreach.candidate(session, setup, stage="replied")
    reply = await outreach.reply(session, setup, maya)
    t = await replies.owned_reply(session, user, reply.id)
    assert t is not None
    await replies.apply_reading(session, user, t, Reading("question", "Asks about on-call.", None))
    await session.commit()

    r = await client.post(f"/api/candidates/{maya.id}/take_over")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "handed_off"
    done = (await client.get("/api/decisions", params={"status": "resolved"})).json()
    assert [x["text"] for x in done["decisions"]] == ["Took over the conversation with Maya Okafor"]
