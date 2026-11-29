"""The reply card, What needs you and the fake inbox (plan sections 5, 6 and 13, M5): a reply
arrives through the fake Gmail, the reply job drafts the answer, and the recruiter sends it,
edits it, takes over or closes it from the card."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.providers.fake_outreach import FakeGmail
from app.tables import Candidate, Log, Message
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture(autouse=True)
def outbox() -> Iterator[None]:
    FakeGmail.sent.clear()
    yield
    FakeGmail.sent.clear()


async def setup_reply(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    body: str = "Is the team remote, or in Toronto?",
) -> tuple[outreach.Setup, Candidate, Message, str]:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent = await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=1),
        thread_id="thread-maya",
    )
    r = await client.post(
        "/api/dev/gmail/inbox", json={"kind": "reply", "candidate_id": str(c.id), "body": body}
    )
    assert r.status_code == 200, r.text
    [reply_id] = r.json()["replies"]
    assert r.json()["thread_id"] == "thread-maya"
    await worker.run_job(worker.REPLY)
    return setup, c, sent, reply_id


async def card(client: AsyncClient, key: str) -> dict[str, Any]:
    [found] = (await client.get("/api/cards", params={"ref": key})).json()
    return found  # type: ignore[no-any-return]


async def act(client: AsyncClient, verb: str, key: str, **args: Any) -> Any:
    return await client.post("/api/act", json={"verb": verb, "ref": key, "args": args})


async def test_the_reply_card_shows_the_reply_and_the_answer(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    data = await card(client, key)
    assert data["type"] == "reply" and data["key"] == key
    assert data["candidate"]["name"] == "Maya Okafor" and data["candidate"]["stage"] == "replied"
    assert data["candidate"]["title"] == "Staff Engineer, Payments"
    assert data["body"] == "Is the team remote, or in Toronto?"
    assert data["subject"] == "Re: Senior Backend Engineer at Northwind"
    assert (data["intent"], data["state"], data["handoff"]) == ("question", "open", None)
    assert data["summary"].startswith("Asks:")
    assert data["answer"]["status"] == "draft" and data["answer"]["from"] == "avery@example.com"
    assert data["problem"] == "" and data["reading_failed"] is False
    assert (data["can_send_answer"], data["can_edit_answer"]) == (True, True)
    assert (data["can_take_over"], data["can_not_now"]) == (True, True)
    # The answer's draft card reads as an answer, not a sequence step.
    draft = await card(client, f"draft:message:{data['answer']['message_id']}")
    assert draft["step"] == "Answer" and draft["can_approve"] is True

    # The candidate's history has both.
    history = (await client.get("/api/messages", params={"candidate": str(c.id)})).json()
    speakers = [(m["speaker"], m["status"]) for m in history["messages"]]
    assert speakers == [("writer", "sent"), ("candidate", None), ("writer", "draft")]
    assert history["messages"][1]["cards"] == [{"type": "reply", "ref": f"message:{reply_id}"}]
    assert history["messages"][1]["intent"] == "question"


async def test_sending_the_answer_goes_on_the_reply_thread(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    r = await act(client, "send_answer", key, body="Thanks Maya, it's hybrid in Toronto.\n\nAvery")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["state"] == "answered" and data["answer"]["status"] == "approved"
    assert data["can_send_answer"] is False and data["can_take_over"] is False

    assert await worker.run_job(worker.SEND) == 1
    [sent] = FakeGmail.sent
    assert sent.thread_id == "thread-maya"
    assert sent.message["In-Reply-To"] == "<maya-reply@mail.example>" or sent.message[
        "In-Reply-To"
    ].startswith("<")
    assert sent.message["Subject"] == "Re: Senior Backend Engineer at Northwind"
    assert sent.text.startswith("Thanks Maya, it's hybrid in Toronto.")
    assert "unsubscribe" in sent.text
    data = await card(client, key)
    assert data["answer"]["status"] == "sent" and data["state"] == "answered"
    await session.refresh(c)
    assert c.stage == "replied"  # an answer isn't a step of the sequence
    [logged] = (
        await session.scalars(
            select(Log).where(
                Log.verb == "message.sent", Log.subject == f"message:{data['answer']['message_id']}"
            )
        )
    ).all()
    assert logged.data["reply_id"] == reply_id and logged.data["step"] is None
    # No follow-up is drafted for someone in conversation.
    assert await worker.run_job(worker.WRITE) == 0


async def test_the_answer_says_in_reply_to_the_candidates_email(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, _, _, reply_id = await setup_reply(client, session, make_user)
    received = await session.scalar(
        select(Log).where(Log.verb == "reply.received", Log.subject == f"message:{reply_id}")
    )
    assert received is not None and received.data["rfc_id"]
    await act(client, "send_answer", f"reply:message:{reply_id}")
    await worker.run_job(worker.SEND)
    [sent] = FakeGmail.sent
    raw = message_from_bytes(sent.message.as_bytes())
    assert raw["In-Reply-To"] == received.data["rfc_id"]
    assert received.data["rfc_id"] in raw["References"]


async def test_editing_the_answer(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, _, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    r = await act(client, "edit_answer", key, body="  New answer.\n\nAvery  ")
    assert r.status_code == 200
    assert r.json()["answer"]["body"] == "New answer.\n\nAvery"
    assert r.json()["state"] == "open"
    r = await act(client, "edit_answer", key, body="   ")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_args"
    r = await act(client, "edit_answer", key)
    assert r.status_code == 422
    edits = (await session.scalars(select(Log).where(Log.verb == "draft.edited"))).all()
    assert edits[-1].data["after"]["body"] == "New answer.\n\nAvery"
    assert edits[-1].data["reply_id"] == reply_id


async def test_taking_over_hands_the_person_over_and_drops_the_answer(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, _c, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    answer_id = (await card(client, key))["answer"]["message_id"]
    r = await act(client, "take_over", key)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["state"] == "taken_over" and data["answer"] is None
    assert data["candidate"]["stage"] == "handed_off"
    assert not any(data[k] for k in ("can_send_answer", "can_edit_answer", "can_take_over"))
    discarded = await card(client, f"draft:message:{answer_id}")
    assert discarded["status"] == "discarded"
    r = await act(client, "send_answer", key, body="Hi")
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == (
        "You took this conversation over, so Parley won't answer it."
    )


async def test_not_now_closes_it_without_an_answer(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    r = await act(client, "not_now", key)
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "not_now" and data["answer"] is None
    await session.refresh(c)
    assert c.stage == "replied"
    needs = (await client.get("/api/needs")).json()
    assert needs["total"] == 0
    r = await act(client, "not_now", key)
    assert r.status_code == 409


async def test_someone_else_on_the_thread_leaves_the_candidates_reply_open(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    """The candidate asks a question and Parley drafts the answer, then someone else (an
    assistant, a ticketing system) writes on the thread. Their reply waits on the recruiter,
    and the candidate's question stays open with its answer."""
    _, c, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    before = await card(client, key)
    assert before["state"] == "open" and before["answer"]["status"] == "draft"
    answer_id = before["answer"]["message_id"]

    r = await client.post(
        "/api/dev/gmail/inbox",
        json={
            "candidate_id": str(c.id),
            "body": "Ticket 4411 opened. We'll get back to you.",
            "sender": "help@lumenpay.example",
        },
    )
    assert r.status_code == 200, r.text
    [other_id] = r.json()["replies"]
    await worker.run_job(worker.REPLY)

    after = await card(client, key)
    assert after["state"] == "open"
    assert after["answer"] is not None and after["answer"]["message_id"] == answer_id
    assert after["answer"]["status"] == "draft"
    assert await session.get(Message, uuid.UUID(answer_id)) is not None
    dismissed = (
        await session.scalars(
            select(Log).where(Log.verb == "reply.dismissed", Log.subject == f"message:{reply_id}")
        )
    ).all()
    assert dismissed == []
    # The other reply has no drafted answer: the recruiter decides what to do with it.
    other = await card(client, f"reply:message:{other_id}")
    assert other["answer"] is None

    # When the candidate writes again, their earlier question does close.
    r = await client.post(
        "/api/dev/gmail/inbox",
        json={"candidate_id": str(c.id), "body": "Also, what's the salary range?"},
    )
    assert r.status_code == 200, r.text
    assert (await card(client, key))["state"] == "closed"


async def test_writing_an_answer_when_parley_didnt(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, _, _, reply_id = await setup_reply(client, session, make_user)
    key = f"reply:message:{reply_id}"
    await act(client, "not_now", key)
    # A fresh reply Parley couldn't read: the recruiter writes the answer themselves.
    setup2 = await outreach.ready(session, make_user, email="sam@example.com")
    sign_in(client, setup2.user)
    c2 = await outreach.candidate(session, setup2, name="Tomas Alvarez", stage="contacted")
    await outreach.message(
        session, setup2, c2, status="sent", sent_at=datetime.now(UTC), thread_id="thread-t"
    )
    r = await client.post(
        "/api/dev/gmail/inbox",
        json={"candidate_id": str(c2.id), "body": "simulate an error, is it remote?"},
    )
    [reply2] = r.json()["replies"]
    await worker.run_job(worker.REPLY)
    key2 = f"reply:message:{reply2}"
    data = await card(client, key2)
    assert data["reading_failed"] is True and data["answer"] is None
    assert data["state"] == "open" and data["can_edit_answer"] is True
    assert data["can_send_answer"] is False
    needs = (await client.get("/api/needs")).json()
    assert [i["key"] for i in needs["groups"][0]["items"]] == [key2]
    r = await act(client, "send_answer", key2)
    assert r.status_code == 422
    r = await act(client, "send_answer", key2, body="It's hybrid.\n\nAvery")
    assert r.status_code == 200 and r.json()["state"] == "answered"
    assert r.json()["answer"]["subject"].startswith("Re: ")


async def test_a_handed_off_reply(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, _, _, reply_id = await setup_reply(
        client, session, make_user, body="Happy to chat. What's the salary range?"
    )
    data = await card(client, f"reply:message:{reply_id}")
    assert data["handoff"] == "asks about pay" and data["state"] == "open"
    assert data["candidate"]["stage"] == "handed_off" and data["answer"] is None
    assert data["can_send_answer"] is False and data["can_edit_answer"] is False
    assert data["can_take_over"] is True
    needs = (await client.get("/api/needs")).json()
    groups = {g["key"]: g for g in needs["groups"]}
    # Counted once, with the hand-offs.
    assert groups["replies"]["count"] == 0 and groups["handoffs"]["count"] == 1


async def test_needs_groups_everything_waiting(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup, _, _, reply_id = await setup_reply(client, session, make_user)
    proposed = await outreach.candidate(
        session, setup, name="Daniel Reyes", stage="new", email=None, verified=None
    )
    draft = await outreach.message(
        session,
        setup,
        await outreach.candidate(session, setup, name="Priya Natarajan", email="p@x.example"),
    )
    r = await client.get("/api/needs")
    assert r.status_code == 200
    needs = r.json()
    groups = {g["key"]: g for g in needs["groups"]}
    assert [g["key"] for g in needs["groups"]] == [
        "replies",
        "people",
        "drafts",
        "handoffs",
        "notices",
    ]
    assert groups["replies"]["items"][0]["key"] == f"reply:message:{reply_id}"
    assert groups["replies"]["items"][0]["data"]["type"] == "reply"
    assert groups["replies"]["items"][0]["search_title"] == "Senior Backend Engineer, Payments"
    assert [i["key"] for i in groups["people"]["items"]] == [f"person:candidate:{proposed.id}"]
    # The answer counts with its reply, not as a draft.
    assert [i["key"] for i in groups["drafts"]["items"]] == [f"draft:message:{draft.id}"]
    assert needs["total"] == 3
    assert groups["drafts"]["label"] == "Messages to approve"
    [summary] = (await client.get("/api/searches")).json()
    assert summary["needs"] == 3
    one = (await client.get("/api/needs", params={"search": str(setup.search.id)})).json()
    assert one["total"] == 3


async def test_a_bounce_through_the_fake_inbox(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="thread-maya"
    )
    r = await client.post(
        "/api/dev/gmail/inbox", json={"kind": "bounce", "candidate_id": str(c.id)}
    )
    assert r.status_code == 200 and r.json()["bounces"] == 1
    await session.refresh(c)
    assert c.stage == "declined"
    blocks = (await client.get("/api/blocks")).json()
    assert [(b["value"], b["reason"]) for b in blocks] == [(c.email, "bounce")]
    needs = (await client.get("/api/needs")).json()
    [item] = next(g for g in needs["groups"] if g["key"] == "notices")["items"]
    assert "bounced" in item["data"]["text"]


async def test_a_complaint_through_the_fake_inbox(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="thread-maya"
    )
    r = await client.post(
        "/api/dev/gmail/inbox", json={"kind": "complaint", "candidate_id": str(c.id)}
    )
    assert r.status_code == 200 and r.json()["bounces"] == 1
    blocks = (await client.get("/api/blocks")).json()
    assert [(b["value"], b["reason"]) for b in blocks] == [(c.email, "complaint")]


async def test_the_fake_inbox_needs_gmail_and_a_sent_email(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token=None)
    sign_in(client, setup.user)
    r = await client.post("/api/dev/gmail/inbox", json={"kind": "reply"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_gmail"
    setup2 = await outreach.ready(session, make_user, email="sam@example.com")
    sign_in(client, setup2.user)
    r = await client.post("/api/dev/gmail/inbox", json={"kind": "reply"})
    assert r.status_code == 404


async def test_a_hand_off_marked_done_leaves_needs_you(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, _ = await setup_reply(
        client, session, make_user, body="Happy to chat. What's the salary range?"
    )
    key = f"person:candidate:{c.id}"
    person = await card(client, key)
    assert person["stage"] == "handed_off" and person["can_resolve"] is True
    assert (await client.get("/api/needs/count")).json() == {"total": 1}

    r = await act(client, "resolve", key)
    assert r.status_code == 200, r.text
    assert r.json()["can_resolve"] is False and r.json()["stage"] == "handed_off"
    needs = (await client.get("/api/needs")).json()
    assert needs["total"] == 0
    assert (await client.get("/api/needs/count")).json() == {"total": 0}
    [summary] = (await client.get("/api/searches")).json()
    assert summary["needs"] == 0
    [done] = (await session.scalars(select(Log).where(Log.verb == "handoff.resolved"))).all()
    assert done.subject == f"candidate:{c.id}"
    # Again: nothing more happens.
    assert (await act(client, "resolve", key)).status_code == 200
    assert (
        len((await session.scalars(select(Log).where(Log.verb == "handoff.resolved"))).all()) == 1
    )


async def test_resolve_is_only_for_a_hand_off(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, _ = await setup_reply(client, session, make_user)
    r = await act(client, "resolve", f"person:candidate:{c.id}")
    assert r.status_code == 409
    assert "nothing to mark done" in r.json()["detail"]["message"]


async def test_the_needs_count_includes_notices_of_no_search(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    from app.cards import notice

    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await notice.raise_notice(
        session,
        setup.user,
        level="error",
        text="Gmail stopped accepting Parley's access.",
        fix="reconnect_gmail",
        actor="worker",
        data={"kind": "gmail_failed"},
    )
    await session.commit()
    assert (await client.get("/api/needs/count")).json() == {"total": 1}
    assert (await client.get("/api/needs")).json()["total"] == 1
    assert [s["needs"] for s in (await client.get("/api/searches")).json()] == [0]


async def test_a_reply_on_linkedin_is_recorded_answered_on_linkedin_and_marked_sent(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    """Parley can't read LinkedIn, so the recruiter pastes the reply in from the conversation.
    It stops the follow-ups like an email reply, the reply job reads it and drafts a LinkedIn
    answer, and sending that answer records that the recruiter sent it there."""
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted", email=None)
    await outreach.message(
        session,
        setup,
        c,
        channel="linkedin",
        status="sent",
        body="Hi Maya, open to a short chat about a payments role?",
        sent_at=datetime.now(UTC) - timedelta(days=2),
    )
    follow_up = await outreach.message(
        session,
        setup,
        c,
        channel="linkedin",
        status="draft",
        body="Hi Maya, following up on my note.",
        due_at=datetime.now(UTC) + timedelta(days=1),
    )
    person = f"person:candidate:{c.id}"
    assert (await card(client, person))["can_log_reply"] is True

    r = await act(client, "log_reply", person, body="  Sounds interesting. Is it remote?  ")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "replied"
    [reply] = (
        await session.scalars(
            select(Message).where(Message.speaker == "candidate", Message.candidate_id == c.id)
        )
    ).all()
    assert (reply.channel, reply.body, reply.external_id) == (
        "linkedin",
        "Sounds interesting. Is it remote?",
        None,
    )
    [received] = (await session.scalars(select(Log).where(Log.verb == "reply.received"))).all()
    assert received.data["channel"] == "linkedin" and received.data["recorded_by"] == "user"
    # The follow-up stops, as it would for an email reply.
    assert await session.get(Message, follow_up.id, populate_existing=True) is None

    assert await worker.run_job(worker.REPLY) == 1
    key = f"reply:message:{reply.id}"
    data = await card(client, key)
    assert (data["channel"], data["intent"], data["state"]) == ("linkedin", "question", "open")
    answer = data["answer"]
    assert answer["channel"] == "linkedin" and answer["subject"] == ""
    assert answer["body"].startswith("Thanks for the question, Maya.")
    assert data["can_send_answer"] is True
    needs = (await client.get("/api/needs")).text
    assert key in needs

    r = await act(client, "send_answer", key)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["state"] == "answered" and data["answer"]["status"] == "sent"
    assert data["answer"]["sent_at"] is not None
    assert await worker.run_job(worker.SEND) == 0 and FakeGmail.sent == []
    assert key not in (await client.get("/api/needs")).text


async def test_a_linkedin_reply_needs_someone_written_to_and_some_text(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    approved = await outreach.candidate(session, setup, stage="approved")
    key = f"person:candidate:{approved.id}"
    assert (await card(client, key))["can_log_reply"] is False
    r = await act(client, "log_reply", key, body="Hello")
    assert r.status_code == 409
    refused = r.json()["detail"]["message"]
    assert refused == "Nothing has gone to Maya yet, so there's no reply to add."

    contacted = await outreach.candidate(
        session, setup, name="Daniel Reyes", email="daniel@brightledger.example", stage="contacted"
    )
    key = f"person:candidate:{contacted.id}"
    r = await act(client, "log_reply", key, body="   ")
    assert r.status_code == 422
    assert r.json()["detail"]["message"] == "Paste what Daniel wrote on LinkedIn."
    r = await act(client, "log_reply", key)
    assert r.status_code == 422


async def test_a_catch_up_lists_the_reply_again_and_it_isnt_recorded_twice(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, _, reply_id = await setup_reply(client, session, make_user)
    r = await client.post(
        "/api/dev/gmail/inbox",
        json={"kind": "unrelated", "candidate_id": str(c.id), "catch_up": True},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # The catch-up listed the reply (and Parley's own sent email) on the thread again.
    assert body["caught_up"] is True and body["seen"] >= 1 and body["replies"] == []
    replies = (
        await session.scalars(
            select(Message).where(Message.speaker == "candidate", Message.candidate_id == c.id)
        )
    ).all()
    assert [str(m.id) for m in replies] == [reply_id]
    received = (await session.scalars(select(Log).where(Log.verb == "reply.received"))).all()
    assert len(received) == 1
