"""The Writer (plan sections 7.3 and 8): the write job picks up approved candidates and each
follow-up that's due, and the scripted Writer finds, verifies and drafts. Findymail,
MillionVerifier and the model are fakes."""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.agents import write
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.tables import Candidate, Log, Message
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in, text_of


async def run_write() -> int:
    return await worker.run_job(worker.WRITE)


async def drafts(session: AsyncSession, c: Candidate) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.candidate_id == c.id, Message.channel != "chat")
        .order_by(Message.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def posts(session: AsyncSession) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.channel == "chat", Message.speaker == "writer")
        .order_by(Message.created_at)
    )
    return list(rows.all())


async def verbs(session: AsyncSession, c: Candidate) -> list[tuple[str, dict[str, Any]]]:
    rows = await session.scalars(
        select(Log).where(Log.subject == f"candidate:{c.id}").order_by(Log.created_at, Log.id)
    )
    return [(r.verb, r.data) for r in rows.all()]


async def test_approving_someone_gets_their_intro_drafted(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(
        session, setup, stage="new", email=None, company="Lumen Pay", verified=None
    )
    assert await run_write() == 0  # not approved yet

    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{c.id}", "args": {}}
    )
    assert r.status_code == 200
    assert await run_write() == 1

    [m] = await drafts(session, c)
    assert (m.channel, m.status, m.speaker) == ("email", "draft", "writer")
    assert m.subject == "Senior Backend Engineer, Payments at Northwind"
    assert m.body.startswith("Hi Maya,") and m.body.endswith("Avery")
    assert "—" not in m.body
    await session.refresh(c)
    assert c.email == "maya.okafor@lumenpay.example"
    found = [(v, d) for v, d in await verbs(session, c) if v.startswith("email.")]
    assert found == [
        ("email.found", {"email": "maya.okafor@lumenpay.example", "provider": "findymail"}),
        (
            "email.verified",
            {
                "email": "maya.okafor@lumenpay.example",
                "result": "verified",
                "detail": "ok",
                "provider": "millionverifier",
            },
        ),
    ]
    [post] = await posts(session)
    assert post.body == "Here's an intro for Maya. Their work email is verified."
    assert post.cards == [{"type": "draft", "ref": f"message:{m.id}"}]
    finished = await session.scalar(select(Log).where(Log.verb == "write.finished"))
    assert finished is not None and finished.data["drafted"] is True
    # It isn't drafted twice.
    assert await run_write() == 0
    assert len(await drafts(session, c)) == 1

    [card] = (await client.get("/api/cards", params={"ref": f"draft:message:{m.id}"})).json()
    assert card["candidate"]["email_status"] == "verified" and card["can_approve"]


async def test_with_no_usable_email_it_writes_on_linkedin(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    stealth = await outreach.candidate(
        session, setup, name="Owen Grant", email=None, company="Stealth Startup", verified=None
    )
    invalid = await outreach.candidate(
        session, setup, name="Nina Volkova", email="nina@invalid.example", verified=None
    )
    assert await run_write() == 2
    for c in (stealth, invalid):
        [m] = await drafts(session, c)
        assert m.channel == "linkedin" and m.subject is None and len(m.body) <= 300
    bodies = [p.body for p in await posts(session)]
    assert bodies == [
        "I couldn't find a usable work email for Owen, so I wrote a LinkedIn note instead.",
        "I couldn't find a usable work email for Nina, so I wrote a LinkedIn note instead.",
    ]


async def test_with_no_way_to_reach_them_a_notice_offers_another_try(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(
        session, setup, email=None, linkedin=None, company="Stealth Startup", verified=None
    )
    assert await run_write() == 1
    assert await drafts(session, c) == []
    [post] = await posts(session)
    assert post.body.startswith("I couldn't find a usable work email for Maya")
    [card] = post.cards
    key = f"{card['type']}:{card['ref']}"
    [notice] = (await client.get("/api/cards", params={"ref": key})).json()
    assert notice["fix"] == {"verb": "draft_again", "label": "Draft again"}
    assert notice["text"].startswith("Parley couldn't draft an intro for Maya.")
    assert await run_write() == 0

    # The recruiter finds a profile and asks again.
    c.linkedin = "https://www.linkedin.com/in/maya-okafor"
    session.add(c)
    await session.commit()
    r = await client.post("/api/act", json={"verb": "draft_again", "ref": key, "args": {}})
    assert r.status_code == 200 and r.json()["resolved"] is True
    assert await run_write() == 1
    [m] = await drafts(session, c)
    assert m.channel == "linkedin"


async def test_a_sent_intro_leads_to_the_follow_up_on_its_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent_at = datetime.now(UTC) - timedelta(days=1)
    await outreach.message(session, setup, c, status="sent", sent_at=sent_at)
    assert await run_write() == 1
    [_, follow_up] = await drafts(session, c)
    # The payments brief's second step is an email four days after the intro.
    assert follow_up.status == "draft" and follow_up.channel == "email"
    assert follow_up.subject == "Re: Senior Backend Engineer at Northwind"
    assert follow_up.due_at is not None
    assert abs((follow_up.due_at - (sent_at + timedelta(days=4))).total_seconds()) < 2
    assert "follow up" in follow_up.body
    [post] = await posts(session)
    assert post.body == "Here's the follow-up to Maya."

    # Once every step has gone, nothing more is drafted.
    follow_up.status, follow_up.sent_at = "sent", datetime.now(UTC)
    session.add(follow_up)
    await session.commit()
    assert await run_write() == 0


async def test_under_intro_only_a_follow_up_is_approved_for_its_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, approval="intro_only")
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC) - timedelta(days=5)
    )
    assert await run_write() == 1
    [_, follow_up] = await drafts(session, c)
    assert follow_up.status == "approved"
    [post] = await posts(session)
    assert post.body == "Here's the follow-up to Maya. It's approved and goes on schedule."


async def test_paused_searches_and_waiting_messages_arent_written_for(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    waiting = await outreach.candidate(session, setup)
    await outreach.message(session, setup, waiting, channel="linkedin")
    setup.search.status = "paused"
    session.add(setup.search)
    await session.commit()
    await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    assert await run_write() == 0


async def test_a_spent_allowance_waits_for_tomorrow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    await outreach.candidate(session, setup)
    session.add(
        Log(
            user_id=setup.user.id,
            actor="writer",
            verb="run.step",
            subject=f"search:{setup.search.id}",
            data={"tokens": 10_000_000},
        )
    )
    await session.commit()
    await run_write()
    await run_write()
    assert (await session.scalars(select(Message).where(Message.channel == "email"))).all() == []
    raised = (await session.scalars(select(Log).where(Log.verb == "notice.raised"))).all()
    assert [r.data["kind"] for r in raised] == ["writer_daily_limit"]
    assert (await session.scalars(select(Log).where(Log.verb == write.REQUESTED))).all() == []


async def test_the_writer_cannot_send_and_drafts_wait_for_approval(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A scripted Writer that tries everything still only leaves a draft."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    fake = FakeLLM(
        [
            tool_turn("send_email", {"candidate_id": str(c.id)}),
            tool_turn(
                "draft_message",
                {
                    "candidate_id": str(c.id),
                    "channel": "email",
                    "subject": "Payments at Northwind",
                    "body": "Hi Maya, open to a call?",
                },
            ),
            text_turn("Drafted."),
        ]
    )
    async with session.begin():
        await write.claim(session, c)
    await write.write(c.id, 0, llm=fake)
    assert "send_email" not in fake.seen_tools[0]
    [m] = await drafts(session, c)
    assert m.status == "draft" and m.sent_at is None
    # It wasn't shown, but the reply carries the draft card anyway.
    [post] = await posts(session)
    assert post.cards == [{"type": "draft", "ref": f"message:{m.id}"}]


async def test_draft_again_after_the_address_couldnt_be_checked_drafts_the_email(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    # MillionVerifier can't check this address right now, and there's no LinkedIn to fall back on.
    c = await outreach.candidate(
        session, setup, email="ravi@unverifiable.quarrypay.example", linkedin=None, verified=None
    )
    assert await run_write() == 1
    assert await drafts(session, c) == []
    [post] = await posts(session)
    [card] = post.cards
    key = f"{card['type']}:{card['ref']}"
    r = await client.post("/api/act", json={"verb": "draft_again", "ref": key, "args": {}})
    assert r.status_code == 200 and r.json()["resolved"] is True

    # Asked again, the Writer drafts to the address it has; the send job checks it before it goes.
    assert await run_write() == 1
    [m] = await drafts(session, c)
    assert (m.channel, m.status) == ("email", "draft")
    trigger = [v for v, _ in await verbs(session, c)]
    assert trigger.count("draft.requested") == 2 and "draft.reset" in trigger


async def test_asking_in_chat_for_a_rewrite_replaces_the_waiting_draft(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    old = await outreach.message(session, setup, c, status="draft")
    # The Writer already drafted this step; without a rewrite it wouldn't run again.
    session.add(
        Log(
            user_id=setup.user.id,
            actor="worker",
            verb="draft.requested",
            subject=f"candidate:{c.id}",
            data={"step": 0},
        )
    )
    await session.commit()

    _, events = await send(client, "Make Maya's intro shorter", search_id=str(setup.search.id))
    assert "asked the Writer for a new version of the message to Maya" in text_of(events)
    # The draft it replaces is shown as discarded, and nothing waits to go any more.
    shown = [e.data["key"] for e in events if e.event == "card"]
    assert shown == [f"draft:message:{old.id}"]
    assert await drafts(session, c) == []
    reset = await session.scalar(select(Log).where(Log.verb == "draft.reset"))
    assert reset is not None and reset.data["instructions"] == "Make Maya's intro shorter"
    assert reset.data["replaced"] == str(old.id)

    assert await run_write() == 1
    [m] = await drafts(session, c)
    assert m.status == "draft" and m.body != old.body
    assert m.body.endswith("Northwind. Open to a short call?\n\nAvery")
    [post] = await posts(session)
    assert post.body == "Here's a new version of the intro for Maya."


async def test_a_rewrite_refuses_what_has_already_gone_or_nobody_named(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    for _ in range(2):  # both steps of the payments sequence have gone
        await outreach.message(
            session, setup, c, status="sent", sent_at=datetime.now(UTC) - timedelta(days=5)
        )
    _, events = await send(client, "Rewrite Maya's message", search_id=str(setup.search.id))
    assert "Every step of the sequence has gone to Maya." in text_of(events)
    _, events = await send(client, "Rewrite the intro", search_id=str(setup.search.id))
    assert "Whose message should I rewrite?" in text_of(events)
    assert await session.scalar(select(Log).where(Log.verb == "draft.reset")) is None


async def test_a_failed_message_isnt_drafted_again_behind_the_recruiters_back(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    # The intro failed to send; it waits for the recruiter to approve it again or discard it.
    await outreach.message(session, setup, c, status="failed")
    assert await run_write() == 0
    assert [m.status for m in await drafts(session, c)] == ["failed"]
