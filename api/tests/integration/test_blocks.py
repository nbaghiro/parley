"""The block list and unsubscribe (plan sections 6, 8 and 10)."""

from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.outreach import unsubscribe_token
from app.providers.fake_outreach import FakeGmail
from app.tables import Block, Candidate, Log, Message
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture(autouse=True)
def clear_outbox() -> Iterator[None]:
    FakeGmail.sent.clear()
    yield
    FakeGmail.sent.clear()


async def test_adding_listing_and_removing_entries(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    assert (await client.get("/api/blocks")).json() == []

    r = await client.post("/api/blocks", json={"value": "  Someone@Example.com "})
    assert r.status_code == 201
    first = r.json()
    assert (first["value"], first["reason"]) == ("someone@example.com", "manual")
    r = await client.post("/api/blocks", json={"value": "linkedin.com/in/Maya-Okafor/?x=1"})
    assert r.status_code == 201 and r.json()["value"] == "https://www.linkedin.com/in/maya-okafor"
    # Adding the same one again answers the row that's there.
    again = await client.post("/api/blocks", json={"value": "someone@example.com"})
    assert again.json()["id"] == first["id"]
    r = await client.post("/api/blocks", json={"value": "not a thing"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_value"

    listed = (await client.get("/api/blocks")).json()
    assert [b["value"] for b in listed] == [
        "https://www.linkedin.com/in/maya-okafor",
        "someone@example.com",
    ]
    assert (await client.delete(f"/api/blocks/{first['id']}")).status_code == 204
    assert len((await client.get("/api/blocks")).json()) == 1
    verbs = [r.verb for r in (await session.scalars(select(Log).order_by(Log.created_at))).all()]
    assert verbs == ["block.added", "block.added", "block.removed"]


async def test_an_unsubscribe_entry_stays(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    row = Block(user_id=user.id, value="gone@example.com", reason="opt_out")
    session.add(row)
    await session.commit()
    r = await client.delete(f"/api/blocks/{row.id}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "action_refused"
    assert await session.get(Block, row.id) is not None


async def test_the_link_in_a_sent_email_unsubscribes_them(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    await outreach.message(session, setup, c, status="approved")
    await worker.run_job(worker.SEND)

    # The dev outbox renders what was sent, with the same link.
    [sent] = (await client.get("/api/dev/outbox")).json()
    assert sent["to"] == "maya@lumenpay.example" and sent["sender"] == "avery@example.com"
    assert sent["unsubscribe_url"] in FakeGmail.sent[0].text
    assert sent["text"] == FakeGmail.sent[0].text.replace("\r\n", "\n")
    path = "/" + sent["unsubscribe_url"].split("/", 3)[3]

    # A follow-up is already approved when they unsubscribe.
    follow_up = await outreach.message(session, setup, c, status="approved", subject_line="Re: x")
    r = await client.get(path, headers={"Authorization": ""})
    assert r.status_code == 200 and "You're unsubscribed" in r.text
    assert "Avery Chen won't email maya@lumenpay.example again." in r.text

    blocks = {(b.value, b.reason) for b in (await session.scalars(select(Block))).all()}
    assert blocks == {
        ("maya@lumenpay.example", "opt_out"),
        ("https://www.linkedin.com/in/maya-okafor", "opt_out"),
    }
    await session.refresh(c)
    await session.refresh(follow_up)
    assert c.stage == "declined" and follow_up.status == "failed"
    [card] = (
        await client.get("/api/cards", params={"ref": f"draft:message:{follow_up.id}"})
    ).json()
    assert card["problem"] == "Maya Okafor unsubscribed, so nothing more goes to them."
    # Following it again changes nothing.
    r = await client.get(path)
    assert r.status_code == 200
    assert len((await session.scalars(select(Block))).all()) == 2
    unsubscribed = (
        await session.scalars(select(Log).where(Log.verb == "candidate.unsubscribed"))
    ).all()
    assert len(unsubscribed) == 1
    # Nothing more is sent or drafted.
    assert await worker.run_job(worker.SEND) == 0
    assert await worker.run_job(worker.WRITE) == 0


async def test_one_click_unsubscribe_and_other_searches(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    from app.tables import Search

    other = Search(user_id=setup.user.id, title="Other", brief={}, status="live")
    session.add(other)
    await session.commit()
    twin = await outreach.candidate(session, setup, stage="new", search=other)
    token = unsubscribe_token(setup.user.id, c.id, "MAYA@lumenpay.example")
    r = await client.post(f"/u/{token}")
    assert r.status_code == 200 and r.text == "Unsubscribed maya@lumenpay.example."
    stages = dict((await session.execute(select(Candidate.id, Candidate.stage))).all())
    assert stages == {c.id: "declined", twin.id: "declined"}
    assert await session.scalar(select(Message)) is None


async def test_a_bad_link_says_so(client: AsyncClient) -> None:
    r = await client.get("/u/not-a-token")
    assert r.status_code == 400 and "isn't valid" in r.text
    r = await client.post("/u/abc.def")
    assert r.status_code == 400
