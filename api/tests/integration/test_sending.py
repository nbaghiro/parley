"""The send job (plan section 8): every send check, the email as Gmail gets it, and what a send
changes. Gmail is the in-process fake; nothing reaches Google."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import sending, worker
from app.db import get_sessionmaker
from app.log import write_log
from app.outreach import parse_unsubscribe
from app.providers.fake_outreach import FakeGmail
from app.settings import get_settings
from app.tables import Block, Candidate, Log, Message, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture(autouse=True)
def outbox() -> Iterator[list[object]]:
    FakeGmail.sent.clear()
    yield FakeGmail.sent  # type: ignore[misc]
    FakeGmail.sent.clear()


async def run_send() -> int:
    return await worker.run_job(worker.SEND)


async def logged(session: AsyncSession, verb: str) -> list[Log]:
    return list((await session.scalars(select(Log).where(Log.verb == verb))).all())


async def test_an_approved_email_is_sent_with_the_footer_and_unsubscribe_link(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")

    assert await run_send() == 1
    [sent] = FakeGmail.sent
    assert sent.to == "Maya Okafor <maya@lumenpay.example>"
    assert str(sent.message["From"]) == '"Avery Chen, Chen Talent" <avery@example.com>'
    assert sent.message["Subject"] == "Senior Backend Engineer at Northwind"
    assert sent.message["Message-ID"] == f"<parley-{m.id}@example.com>"
    assert sent.message["In-Reply-To"] is None
    text = sent.text
    assert text.startswith("Hi Maya,")
    assert "100 King St W, Toronto ON" in text
    url = text.rsplit("unsubscribe here: ", 1)[1].strip()
    assert url.startswith("http://localhost:8031/u/")
    assert sent.message["List-Unsubscribe"] == f"<{url}>"
    assert sent.message["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    parsed = parse_unsubscribe(url.rsplit("/", 1)[1])
    assert parsed is not None and parsed.candidate_id == c.id
    assert parsed.email == "maya@lumenpay.example"

    await session.refresh(m)
    await session.refresh(c)
    assert m.status == "sent" and m.sent_at is not None
    assert m.external_id == sent.id and m.thread_id == sent.thread_id
    assert c.stage == "contacted"
    [row] = await logged(session, "message.sent")
    assert row.data["to"] == "maya@lumenpay.example" and row.data["step"] == 0
    [moved] = await logged(session, "stage.changed")
    assert (moved.data["from"], moved.data["to"], moved.actor) == (
        "approved",
        "contacted",
        "worker",
    )


async def test_a_follow_up_goes_in_the_same_thread(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    intro = await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=4),
        thread_id="thread-1",
    )
    await outreach.message(
        session, setup, c, status="approved", subject_line="Re: Senior Backend Engineer"
    )
    assert await run_send() == 1
    [sent] = FakeGmail.sent
    assert sent.thread_id == "thread-1"
    assert sent.message["In-Reply-To"] == f"<parley-{intro.id}@example.com>"


async def test_drafts_and_linkedin_notes_are_never_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    other = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    await outreach.message(session, setup, c, status="draft")
    await outreach.message(session, setup, other, channel="linkedin", status="approved")
    assert await run_send() == 0
    assert FakeGmail.sent == []


async def test_a_future_follow_up_waits_for_its_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="approved", due_at=datetime.now(UTC) + timedelta(days=2)
    )
    assert await run_send() == 0
    assert FakeGmail.sent == []


@pytest.mark.parametrize(
    ("case", "check"),
    [("stage", "stage"), ("block", "block"), ("linkedin_block", "block"), ("recent", "recent")],
)
async def test_checks_that_fail_the_message(
    session: AsyncSession, make_user: MakeUser, case: str, check: str
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="skipped" if case == "stage" else "approved")
    if case == "block":
        session.add(Block(user_id=None, value="maya@lumenpay.example", reason="complaint"))
    if case == "linkedin_block":
        session.add(Block(user_id=setup.user.id, value=c.linkedin, reason="manual"))
    if case == "recent":
        # The same person in another search, written to last month.
        other_search = Search(user_id=setup.user.id, title="Other", brief={}, status="live")
        session.add(other_search)
        await session.commit()
        twin = await outreach.candidate(
            session, setup, stage="contacted", search=other_search, linkedin=None
        )
        await outreach.message(
            session, setup, twin, status="sent", sent_at=datetime.now(UTC) - timedelta(days=30)
        )
    await session.commit()
    m = await outreach.message(session, setup, c, status="approved")

    await run_send()
    assert FakeGmail.sent == []
    await session.refresh(m)
    assert m.status == "failed"
    [failed] = await logged(session, "send.failed")
    assert failed.data["check"] == check and failed.subject == f"message:{m.id}"
    # The recruiter hears about it in the search's conversation.
    [raised] = [
        r for r in await logged(session, "notice.raised") if r.data["kind"] == "send_failed"
    ]
    assert raised.data["text"].startswith("Parley didn't send the intro to Maya Okafor.")
    posted = await session.scalar(
        select(Message).where(Message.channel == "chat", Message.speaker == "writer")
    )
    assert posted is not None and posted.cards == [{"type": "notice", "ref": f"log:{raised.id}"}]


async def test_the_daily_limit_moves_it_to_tomorrow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, daily_limit=1)
    sent_one = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    await outreach.message(
        session, setup, sent_one, status="sent", sent_at=datetime.now(UTC) - timedelta(minutes=5)
    )
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "approved" and m.due_at is not None
    assert m.due_at > datetime.now(UTC) + timedelta(minutes=1)
    [deferred] = await logged(session, "send.deferred")
    assert deferred.data["check"] == "daily_limit"
    assert "today's limit of 1 email," in deferred.data["reason"]


async def test_quiet_hours_hold_it_until_they_end(
    session: AsyncSession, make_user: MakeUser
) -> None:
    now = datetime.now(UTC)
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=1)).strftime("%H:%M")
    quiet = {"from": start, "to": end, "tz": "UTC"}
    setup = await outreach.ready(session, make_user, quiet_hours=outreach.rules().quiet_hours)
    setup.user.rules = {**setup.user.rules, "quiet_hours": quiet}
    session.add(setup.user)
    await session.commit()
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "approved" and FakeGmail.sent == []
    assert m.due_at is not None
    assert m.due_at.strftime("%H:%M") == end
    # Looking again in the same quiet hours doesn't log the wait twice.
    m.due_at = datetime.now(UTC) - timedelta(seconds=1)
    session.add(m)
    await session.commit()
    await run_send()
    assert [d.data["check"] for d in await logged(session, "send.deferred")] == ["quiet_hours"]


async def test_without_gmail_it_waits_and_asks_once(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token=None)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "approved" and m.due_at is not None and m.due_at > datetime.now(UTC)
    [raised] = await logged(session, "notice.raised")
    assert raised.data["fix"] == "reconnect_gmail" and raised.data["kind"] == "gmail_missing"
    m.due_at = datetime.now(UTC) - timedelta(seconds=1)
    session.add(m)
    await session.commit()
    await run_send()
    assert len(await logged(session, "notice.raised")) == 1


async def test_a_revoked_grant_marks_gmail_failed_and_asks_to_reconnect(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-revoked")
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert setup.connection is not None
    await session.refresh(setup.connection)
    assert m.status == "approved" and setup.connection.status == "failed"
    [raised] = await logged(session, "notice.raised")
    assert raised.data["fix"] == "reconnect_gmail" and raised.data["level"] == "error"
    assert (await logged(session, "connection.failed"))[0].data["provider"] == "gmail"
    assert c.stage == "approved"


async def test_gmail_down_is_retried_then_fails(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-unreachable")
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    for _ in range(2):
        await run_send()
        await session.refresh(m)
        assert m.status == "approved"
        m.due_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(m)
        await session.commit()
    assert len(await logged(session, "send.retried")) == 2
    await run_send()
    await session.refresh(m)
    assert m.status == "failed"
    assert (await logged(session, "send.failed"))[0].data["check"] == "gmail"


@pytest.mark.parametrize("token", ["fake-refresh-timeout", "fake-refresh-unconfirmed-503"])
async def test_a_send_gmail_may_have_taken_is_failed_for_review_never_retried(
    session: AsyncSession,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    token: str,
) -> None:
    if token.endswith("503"):
        # Gmail answering 503 to the send itself, after it got the request.
        from app.providers.gmail import GmailError

        async def answered_503(*args: object, **kwargs: object) -> None:
            raise GmailError("Gmail answered 503", status=503, unconfirmed=True)

        monkeypatch.setattr(FakeGmail, "send", answered_503)
    setup = await outreach.ready(session, make_user, gmail_token=token)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")

    await run_send()
    await session.refresh(m)
    assert m.status == "failed"
    assert await logged(session, "send.retried") == []
    [failed] = await logged(session, "send.failed")
    assert failed.data["check"] == "unconfirmed"
    assert "Check your Gmail Sent folder" in failed.data["reason"]
    # Later ticks leave it alone.
    await run_send()
    assert len(await logged(session, "send.failed")) == 1
    assert c.stage == "approved"


async def test_an_unverified_address_is_checked_first(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    good = await outreach.candidate(session, setup, verified=None)
    bad = await outreach.candidate(
        session, setup, name="Nina Volkova", email="nina@invalid.example", verified=None
    )
    sends = [
        await outreach.message(session, setup, good, status="approved"),
        await outreach.message(session, setup, bad, status="approved"),
    ]
    await run_send()
    for m in sends:
        await session.refresh(m)
    assert [m.status for m in sends] == ["sent", "failed"]
    assert [s.to for s in FakeGmail.sent] == ["Maya Okafor <maya@lumenpay.example>"]
    results = {r.data["email"]: r.data["result"] for r in await logged(session, "email.verified")}
    assert results == {"maya@lumenpay.example": "verified", "nina@invalid.example": "invalid"}
    stages = dict((await session.execute(select(Candidate.name, Candidate.stage))).all())
    assert stages == {"Maya Okafor": "contacted", "Nina Volkova": "approved"}


async def test_a_rejected_recipient_fails_without_retrying(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email="rejected@x.example")
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "failed" and await logged(session, "send.retried") == []


async def test_a_failure_after_gmail_took_it_never_sends_it_again(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")

    async def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the stage change failed")

    monkeypatch.setattr(sending, "set_stage", broken)
    await run_send()
    assert len(FakeGmail.sent) == 1
    await session.refresh(m)
    assert m.status == "sent" and m.external_id == FakeGmail.sent[0].id

    # Whatever the next ticks find, the email isn't sent a second time.
    m.due_at = datetime.now(UTC) - timedelta(seconds=1)
    session.add(m)
    await session.commit()
    await run_send()
    await run_send()
    assert len(FakeGmail.sent) == 1


async def test_the_log_failing_after_the_send_keeps_it_sent(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    real = write_log

    async def flaky(session: AsyncSession, **kwargs: object) -> Log:
        if kwargs.get("verb") == "message.sent":
            raise RuntimeError("the log write failed")
        return await real(session, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(sending, "write_log", flaky)
    await run_send()
    await run_send()
    assert len(FakeGmail.sent) == 1
    await session.refresh(m)
    assert m.status == "sent"


async def test_a_send_that_never_heard_back_is_held_for_review_not_sent_again(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    # The claim marks the send as started and commits; then the process stops before Gmail
    # answers, so deliver never runs.
    async with get_sessionmaker()() as other, other.begin():
        row = await other.get(Message, m.id, with_for_update=True)
        assert row is not None
        assert await sending.prepare(other, row) is not None
    await session.refresh(m)
    assert m.status == "approved" and m.due_at is not None and m.due_at > datetime.now(UTC)
    assert await run_send() == 0  # leased: not due yet

    m.due_at = datetime.now(UTC) - timedelta(seconds=1)
    session.add(m)
    await session.commit()
    await run_send()
    assert FakeGmail.sent == []
    await session.refresh(m)
    assert m.status == "failed"
    [failed] = await logged(session, "send.failed")
    assert failed.data["check"] == "unconfirmed"
    assert "Check your Gmail Sent folder" in failed.data["reason"]

    # Approving it again clears the doubt, and it sends.
    from app.cards import draft
    from app.cards.base import Ref

    await draft.approve(session, setup.user, Ref("message", str(m.id)), {})
    await session.commit()
    await run_send()
    assert len(FakeGmail.sent) == 1


async def test_a_follow_up_brought_forward_still_waits_for_its_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent_at = datetime.now(UTC) - timedelta(days=1)
    await outreach.message(session, setup, c, status="sent", sent_at=sent_at, thread_id="t-1")
    # Due now, but the payments brief's follow-up is four days after the intro.
    m = await outreach.message(session, setup, c, status="approved", subject_line="Re: Hello")
    await run_send()
    assert FakeGmail.sent == []
    await session.refresh(m)
    assert m.status == "approved" and m.due_at is not None
    assert abs((m.due_at - (sent_at + timedelta(days=4))).total_seconds()) < 2
    [deferred] = await logged(session, "send.deferred")
    assert deferred.data["check"] == "schedule"


async def test_changing_quiet_hours_lets_a_held_email_go(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    now = datetime.now(UTC)
    quiet = {
        "from": (now - timedelta(hours=1)).strftime("%H:%M"),
        "to": (now + timedelta(hours=1)).strftime("%H:%M"),
        "tz": "UTC",
    }
    setup = await outreach.ready(session, make_user)
    setup.user.rules = {**setup.user.rules, "quiet_hours": quiet}
    session.add(setup.user)
    await session.commit()
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    held = await outreach.message(session, setup, c, status="approved")
    later = await outreach.candidate(
        session, setup, name="Tom Alvarez", email="tom@x.example", stage="contacted"
    )
    await outreach.message(
        session, setup, later, status="sent", sent_at=now - timedelta(days=1), thread_id="t-2"
    )
    follow_up = await outreach.message(
        session, setup, later, status="approved", due_at=now + timedelta(days=3)
    )
    await run_send()
    await session.refresh(held)
    assert held.status == "approved" and held.due_at is not None and held.due_at > now
    [card] = (await client.get("/api/cards", params={"ref": f"draft:message:{held.id}"})).json()
    assert card["held"] == "quiet_hours"

    rules = (await client.get("/api/settings")).json()
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": "UTC"}
    assert (await client.put("/api/settings", json=rules)).status_code == 200
    await session.refresh(held)
    await session.refresh(follow_up)
    assert held.due_at is not None and held.due_at <= datetime.now(UTC)
    # A follow-up approved for a later day isn't held by quiet hours, so it keeps its day.
    assert follow_up.due_at is not None and follow_up.due_at > now + timedelta(days=2)
    await run_send()
    assert [s.to for s in FakeGmail.sent] == ["Maya Okafor <maya@lumenpay.example>"]


async def test_one_batch_cannot_send_past_the_daily_limit(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, daily_limit=1)
    sends = []
    for name, email in (
        ("Maya Okafor", "maya@lumenpay.example"),
        ("Dan Ray", "dan@x.example"),
        ("Nina Volkova", "nina@x.example"),
    ):
        c = await outreach.candidate(session, setup, name=name, email=email)
        sends.append(await outreach.message(session, setup, c, status="approved"))

    # All three are claimed in one batch; the first one's send under way counts for the rest.
    await run_send()
    assert len(FakeGmail.sent) == 1
    for m in sends:
        await session.refresh(m)
    assert sorted(str(m.status) for m in sends) == ["approved", "approved", "sent"]
    deferred = await logged(session, "send.deferred")
    assert [d.data["check"] for d in deferred] == ["daily_limit", "daily_limit"]


async def test_one_batch_cannot_contact_the_same_person_from_two_searches(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    other_search = Search(user_id=setup.user.id, title="Other", brief={}, status="live")
    session.add(other_search)
    await session.commit()
    first = await outreach.candidate(session, setup)
    twin = await outreach.candidate(session, setup, search=other_search)
    sends = [
        await outreach.message(session, setup, first, status="approved"),
        await outreach.message(session, setup, twin, status="approved"),
    ]

    await run_send()
    assert len(FakeGmail.sent) == 1
    for m in sends:
        await session.refresh(m)
    assert sorted(str(m.status) for m in sends) == ["failed", "sent"]
    [failed] = await logged(session, "send.failed")
    assert failed.data["check"] == "recent"


async def test_a_send_waits_while_another_worker_is_deciding_for_the_same_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, daily_limit=1)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    due = m.due_at

    # Another worker's claim holds this recruiter's send lock.
    async with get_sessionmaker()() as other, other.begin():
        assert await sending._lock_user(other, setup.user.id)
        assert await run_send() == 1
        assert FakeGmail.sent == []
        await session.refresh(m)
        assert m.status == "approved" and m.due_at == due
        assert await logged(session, "send.started") == []

    # Once that claim ends, the next tick sends it.
    await run_send()
    assert len(FakeGmail.sent) == 1


@pytest.mark.parametrize(
    ("token", "wait"), [("dailylimit", timedelta(hours=1)), ("ratelimit", None)]
)
async def test_a_gmail_quota_waits_without_asking_to_reconnect(
    session: AsyncSession, make_user: MakeUser, token: str, wait: timedelta | None
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token=f"fake-refresh-{token}")
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    before = datetime.now(UTC)
    for _ in range(sending.MAX_ATTEMPTS + 1):
        await run_send()
        await session.refresh(m)
        assert m.status == "approved"
        m.due_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(m)
        await session.commit()
    assert setup.connection is not None
    await session.refresh(setup.connection)
    # Reconnecting can't lift a quota: the connection stays ok and nobody is asked to.
    assert setup.connection.status == "ok"
    assert await logged(session, "connection.failed") == []
    assert await logged(session, "notice.raised") == []
    assert await logged(session, "send.retried") == []
    assert await logged(session, "send.failed") == []
    deferred = await logged(session, "send.deferred")
    assert deferred and all(d.data["check"] == "gmail_limit" for d in deferred)
    await run_send()
    await session.refresh(m)
    assert await sending.held_by(session, m) == "gmail_limit"
    expected = wait or sending.retry_after()
    assert m.due_at is not None and m.due_at >= before + expected - timedelta(seconds=5)


async def test_a_line_break_in_the_subject_or_name_is_sent_on_one_line(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Maya\r\nOkafor")
    m = await outreach.message(session, setup, c, status="approved", subject_line="Hello\nthere")
    await run_send()
    await session.refresh(m)
    assert m.status == "sent"
    [sent] = FakeGmail.sent
    assert sent.message["Subject"] == "Hello there"
    assert str(sent.message["To"]) == "Maya Okafor <maya@lumenpay.example>"


async def test_an_email_that_cant_be_rendered_fails_without_reading_as_maybe_sent(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(**kwargs: object) -> None:
        raise ValueError("Header values may not contain linefeed or carriage return characters")

    monkeypatch.setattr("app.outreach.render", broken)
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "failed"
    assert FakeGmail.sent == []
    [failed] = await logged(session, "send.failed")
    assert failed.data["check"] == "content"
    assert "nothing went to Gmail" in failed.data["reason"]
    assert "Sent folder" not in failed.data["reason"]
    # The marker isn't the latest word, so the next tick doesn't call it unconfirmed.
    latest = await sending._latest_word(session, m)
    assert latest is not None and latest.verb == "send.failed"
    await run_send()
    assert len(await logged(session, "send.failed")) == 1


async def test_production_without_a_verifier_never_sends_unverified(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    production = get_settings().model_copy(update={"environment": "production"})
    monkeypatch.setattr("app.sending.get_settings", lambda: production)
    monkeypatch.setattr(sending, "email_verifier", lambda: None)
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await run_send()
    await session.refresh(m)
    assert m.status == "approved" and FakeGmail.sent == []
    [deferred] = await logged(session, "send.deferred")
    assert deferred.data["check"] == "address"
    assert "verification isn't set up" in deferred.data["reason"]
