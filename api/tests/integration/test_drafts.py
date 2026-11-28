"""The `draft` card (plan section 5): its data and each action, through the cards API."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import write
from app.tables import Block, Candidate, Log, Message
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def act(client: AsyncClient, verb: str, key: str, **args: Any) -> tuple[int, Any]:
    r = await client.post("/api/act", json={"verb": verb, "ref": key, "args": args})
    return r.status_code, r.json()


async def get_card(client: AsyncClient, key: str) -> Any:
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    return card


async def test_an_email_draft_reads_and_approves(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c)
    key = f"draft:message:{m.id}"

    card = await get_card(client, key)
    assert card["type"] == "draft" and card["key"] == key
    assert card["candidate"] == {
        "id": str(c.id),
        "name": "Maya Okafor",
        "fit": 100,
        "linkedin": c.linkedin,
        "email_status": "verified",
    }
    assert (card["channel"], card["step"], card["step_number"]) == ("email", "Intro", 0)
    assert card["from"] == "avery@example.com" and card["to"] == "maya@lumenpay.example"
    assert card["status"] == "draft" and card["problem"] == ""
    assert card["can_approve"] and card["can_edit"] and card["can_discard"]
    assert not card["can_copy_open"] and not card["can_mark_sent"]

    status, card = await act(client, "approve", key)
    assert status == 200, card
    assert card["status"] == "approved" and not card["can_approve"] and card["can_edit"]
    await session.refresh(m)
    assert m.status == "approved" and m.due_at is not None
    logged = await session.scalar(select(Log).where(Log.verb == "draft.approved"))
    assert logged is not None and logged.subject == f"message:{m.id}"
    # Approving twice is harmless.
    assert (await act(client, "approve", key))[0] == 200


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("no_gmail", "Connect Gmail in Settings to send this."),
        ("failed_gmail", "Gmail needs reconnecting in Settings before this can send."),
        ("no_address", "Add your postal address to the email footer in Settings."),
        ("blocked", "Maya Okafor is on your never-contact list."),
        ("invalid", "maya@lumenpay.example didn't pass verification"),
        ("skipped", "Maya Okafor is skipped, so this can't be sent."),
    ],
)
async def test_approve_refuses_what_wouldnt_send(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, change: str, reason: str
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token=None if change == "no_gmail" else "fake-refresh-ok"
    )
    sign_in(client, setup.user)
    c = await outreach.candidate(
        session,
        setup,
        verified="invalid" if change == "invalid" else "verified",
        stage="skipped" if change == "skipped" else "approved",
    )
    if change == "failed_gmail":
        assert setup.connection is not None
        setup.connection.status = "failed"
        session.add(setup.connection)
    if change == "no_address":
        setup.user.rules = {**setup.user.rules, "footer": {"name": "Avery", "address": ""}}
        session.add(setup.user)
    if change == "blocked":
        session.add(Block(user_id=setup.user.id, value="maya@lumenpay.example", reason="opt_out"))
    await session.commit()
    m = await outreach.message(session, setup, c)
    key = f"draft:message:{m.id}"

    card = await get_card(client, key)
    assert card["problem"].startswith(reason) and not card["can_approve"]
    status, body = await act(client, "approve", key)
    assert status == 409 and body["detail"]["message"].startswith(reason)
    await session.refresh(m)
    assert m.status == "draft"


async def test_edit_checks_the_text_and_logs_before_and_after(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="failed")
    key = f"draft:message:{m.id}"

    assert (await act(client, "edit", key))[0] == 422
    status, body = await act(client, "edit", key, body="   ")
    assert status == 422 and "empty" in body["detail"]["message"]
    status, body = await act(client, "edit", key, subject="")
    assert status == 422 and body["detail"]["message"] == "Add a subject line."
    status, card = await act(client, "edit", key, subject="  New subject ", body=" New body. ")
    assert status == 200
    # A failed message goes back to being a draft once it's changed.
    assert (card["subject"], card["body"], card["status"]) == ("New subject", "New body.", "draft")
    edited = await session.scalar(select(Log).where(Log.verb == "draft.edited"))
    assert edited is not None
    assert edited.data["before"]["subject"] == "Senior Backend Engineer at Northwind"
    assert edited.data["after"] == {"subject": "New subject", "body": "New body."}

    # A subject is one header line: a line break in it is folded to a space, so it can't
    # break the email at send time.
    status, card = await act(client, "edit", key, subject="Hello\r\nthere\t friend", body="B.")
    assert status == 200 and card["subject"] == "Hello there friend"
    status, body = await act(client, "edit", key, subject="\n\r\n")
    assert status == 422 and body["detail"]["message"] == "Add a subject line."

    m.status = "sent"
    session.add(m)
    await session.commit()
    status, body = await act(client, "edit", key, body="Too late")
    assert status == 409 and body["detail"]["message"] == "This message has already gone."


async def test_discard_keeps_what_it_said_and_isnt_redrafted(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    # The Writer was asked for this step when the draft was written.
    session.add(
        Log(
            user_id=setup.user.id,
            actor="worker",
            verb=write.REQUESTED,
            subject=f"candidate:{c.id}",
            data={"step": 0},
        )
    )
    await session.commit()
    m = await outreach.message(session, setup, c)
    key = f"draft:message:{m.id}"

    status, card = await act(client, "discard", key)
    assert status == 200 and card["status"] == "discarded"
    assert card["body"].startswith("Hi Maya") and card["candidate"]["name"] == "Maya Okafor"
    assert not any(card[k] for k in ("can_approve", "can_edit", "can_discard"))
    assert await session.scalar(select(Message).where(Message.id == m.id)) is None
    # After a reload the card still reads as discarded.
    again = await get_card(client, key)
    assert again["status"] == "discarded" and again["subject"] == card["subject"]
    status, body = await act(client, "approve", key)
    assert status == 409 and body["detail"]["message"] == "This draft was discarded."
    # The Writer doesn't write another for the same step on its own.
    due = (await session.scalars(write.due_query())).all()
    assert c.id not in [x.id for x in due]


async def test_a_linkedin_note_is_copied_then_marked_sent(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, email=None)
    m = await outreach.message(session, setup, c, channel="linkedin", body="Hi Maya, open to chat?")
    key = f"draft:message:{m.id}"

    card = await get_card(client, key)
    assert card["channel"] == "linkedin" and card["from"] is None
    assert card["to"] == "https://www.linkedin.com/in/maya-okafor"
    assert card["can_copy_open"] and card["can_mark_sent"] and not card["can_approve"]
    assert card["opened_at"] is None

    status, body = await act(client, "approve", key)
    assert status == 409 and "Parley doesn't send on LinkedIn" in body["detail"]["message"]
    status, body = await act(client, "edit", key, body="x" * 301)
    assert status == 422 and "300 characters" in body["detail"]["message"]

    status, card = await act(client, "copy_open", key)
    assert status == 200 and card["opened_at"] is not None
    status, card = await act(client, "mark_sent", key)
    assert status == 200 and card["status"] == "sent" and card["sent_at"]
    assert not card["can_mark_sent"] and not card["can_edit"]
    await session.refresh(c)
    assert c.stage == "contacted"
    sent = await session.scalar(select(Log).where(Log.verb == "message.sent"))
    assert sent is not None and sent.data["channel"] == "linkedin"
    status, body = await act(client, "discard", key)
    assert status == 409


async def test_undoing_an_approval_discards_the_intro_waiting(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")

    status, _ = await act(client, "undo", f"person:candidate:{c.id}")
    assert status == 200
    assert await session.scalar(select(Message).where(Message.id == m.id)) is None
    card = await get_card(client, f"draft:message:{m.id}")
    assert card["status"] == "discarded"
    gone = await session.scalar(select(Log).where(Log.verb == "draft.discarded"))
    assert gone is not None and gone.data["why"] == "Moved back from their profile"


async def test_people_rows_carry_the_verified_status(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="new")
    await outreach.candidate(
        session, setup, name="Dan Ray", email="dan@x.example", linkedin=None, verified="risky"
    )
    await outreach.candidate(
        session, setup, name="Old Address", email="new@x.example", linkedin=None, verified=None
    )
    other = (await session.scalars(select(Candidate).where(Candidate.name == "Old Address"))).one()
    # A verification for an address the candidate no longer has doesn't count.
    session.add(
        Log(
            user_id=setup.user.id,
            actor="writer",
            verb="email.verified",
            subject=f"candidate:{other.id}",
            data={"email": "old@x.example", "result": "verified"},
        )
    )
    await session.commit()
    card = await get_card(client, f"people:search:{setup.search.id}:all")
    statuses = {r["name"]: r["reach"]["email_status"] for r in card["rows"]}
    assert statuses == {"Maya Okafor": "verified", "Dan Ray": "risky", "Old Address": "found"}


async def test_a_failed_send_says_why_and_can_be_approved_again_once_clear(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="failed")
    session.add(
        Log(
            user_id=setup.user.id,
            actor="worker",
            verb="send.failed",
            subject=f"message:{m.id}",
            data={"check": "gmail", "reason": "Gmail didn't take it: Gmail answered 503."},
        )
    )
    await session.commit()
    key = f"draft:message:{m.id}"
    card = await get_card(client, key)
    assert card["status"] == "failed" and card["held"] is None
    assert card["problem"] == "Gmail didn't take it: Gmail answered 503."
    assert card["can_approve"] is True

    # Blocked since: the reason it failed still shows, and Approve waits.
    block = Block(user_id=setup.user.id, value="maya@lumenpay.example", reason="manual")
    session.add(block)
    await session.commit()
    card = await get_card(client, key)
    assert card["can_approve"] is False
    status, body = await act(client, "approve", key)
    assert status == 409
    assert body["detail"]["message"] == "Maya Okafor is on your never-contact list."

    await session.delete(block)
    # The failed send was held off for a while before it failed; approving it again doesn't
    # keep that wait.
    m.due_at = datetime.now(UTC) + timedelta(minutes=15)
    session.add(m)
    await session.commit()
    status, card = await act(client, "approve", key)
    assert status == 200 and card["status"] == "approved"
    assert datetime.fromisoformat(card["due_at"]) <= datetime.now(UTC)
