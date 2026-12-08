"""CandidateWorkflow on the time-skipping test server: the gates at each autonomy level, the grace
period, sending within the daily limit and quiet hours, replies of every intent, pause, close,
duplicate signals and a send retried after Gmail took it."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, replies, searches, sending, signals
from app.cards import draft as draft_card
from app.cards import person as person_card
from app.cards import reply as reply_card
from app.cards.base import ActionRefused, Ref
from app.providers.fake_outreach import FakeGmail
from app.shapes import QuietHours
from app.tables import Activity, Candidate, Decision, Message, Person, Turn, User
from tests import outreach
from tests.conftest import MakeUser
from tests.workflows.conftest import GRACE, Flow, eventually, fetch, fetch_all

DAY = timedelta(days=1)


async def approved(
    session: AsyncSession, flow: Flow, setup: outreach.Setup, **kw: Any
) -> Candidate:
    """A candidate the recruiter approves, which starts their workflow."""
    c = await outreach.candidate(session, setup, stage="new", **kw)
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Test")
    await flow.send(session)
    return c


def wf(c: Candidate) -> str:
    return signals.candidate_workflow(c.id)


async def next_step(c: Candidate) -> dict[str, Any] | None:
    value: dict[str, Any] | None = await fetch(
        select(Candidate.next_step).where(Candidate.id == c.id)
    )
    return value


async def waiting_on(c: Candidate, kind: str) -> dict[str, Any]:
    step = await eventually(lambda: next_step(c), lambda s: s is not None and s["kind"] == kind)
    assert step is not None
    return step


async def message(c: Candidate, key: str) -> Message | None:
    found: Message | None = await fetch(
        select(Message).where(Message.candidate_id == c.id, Message.key == key)
    )
    return found


async def status_of(c: Candidate, key: str) -> str | None:
    m = await message(c, key)
    return m.status if m else None


async def open_decisions(c: Candidate, kind: str) -> list[Decision]:
    return await fetch_all(
        select(Decision).where(
            Decision.candidate_id == c.id, Decision.kind == kind, Decision.status == "open"
        )
    )


async def one_open(c: Candidate, kind: str) -> Decision:
    found = await eventually(lambda: open_decisions(c, kind), lambda d: len(d) == 1)
    return found[0]


async def approve_draft(session: AsyncSession, user: User, m: Message) -> None:
    await draft_card.approve(session, user, Ref("message", str(m.id)), {})
    await flow_send(session)


async def flow_send(session: AsyncSession) -> None:
    await session.commit()
    await signals.deliver(session)


def sent_to(email: str) -> int:
    return sum(1 for s in FakeGmail.sent if email in s.to)


async def stage_of(c: Candidate) -> str:
    stage: str = await fetch(select(Candidate.stage).where(Candidate.id == c.id))
    return stage


async def reply(session: AsyncSession, setup: outreach.Setup, c: Candidate, body: str) -> Message:
    """The person writes back, recorded as the mailbox records it."""
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    row = await replies.record_reply(
        session,
        candidate=fresh,
        person=person,
        channel="email",
        body=body,
        subject="Re: Senior Backend Engineer",
    )
    await flow_send(session)
    return row


async def contacted(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> tuple[outreach.Setup, Candidate]:
    """An autopilot candidate whose intro has gone."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    return setup, c


# --- the gates at each autonomy level --------------------------------------------------------


async def test_review_everything_asks_before_each_step(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)

    asked = await one_open(c, "message")
    step = await waiting_on(c, "wait_you")
    assert step["decision_id"] == str(asked.id)
    intro = await message(c, "step:0")
    assert intro is not None and intro.status == "draft"
    await flow.skip(3 * DAY)
    assert sent_to("maya@") == 0

    await approve_draft(session, setup.user, intro)
    step = await waiting_on(c, "send")
    assert step["message_id"] == str(intro.id)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1
    assert await stage_of(c) == "contacted"

    # The follow-up waits for its day, then asks again.
    step = await waiting_on(c, "wait_reply")
    assert step["label"] == "Follow-up to Maya"
    await flow.skip(4 * DAY)
    await one_open(c, "message")
    follow_up = await message(c, "step:1")
    assert follow_up is not None and follow_up.status == "draft"
    await approve_draft(session, setup.user, follow_up)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2

    # After the last step Parley waits a week for a reply, then stops.
    await waiting_on(c, "wait_reply")
    await flow.skip(8 * DAY)
    await flow.finished(wf(c))
    assert (await next_step(c)) == {
        "kind": "none",
        "label": "",
        "at": None,
        "message_id": None,
        "decision_id": None,
    }
    await flow.keep("candidate-draft-send-follow-up", wf(c))


async def test_approve_intros_asks_for_the_intro_only(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")

    await waiting_on(c, "wait_reply")
    await flow.skip(4 * DAY)
    # The follow-up is approved for its day and goes after the grace period, unasked.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    assert await open_decisions(c, "message") == []
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2


async def test_autopilot_sends_without_asking(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    step = await waiting_on(c, "send")
    intro = await message(c, "step:0")
    assert intro is not None and intro.status == "approved"
    assert step["message_id"] == str(intro.id) and step["label"] == "Intro to Maya"
    # Nothing goes during the grace period.
    await flow.skip(GRACE / 2)
    assert sent_to("maya@") == 0
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert await fetch(select(func.count()).select_from(Decision)) == 0


async def test_a_linkedin_step_always_waits_for_the_recruiter(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(
        session, flow, setup, name="Owen Grant", company="Stealth Startup", email=None
    )
    await one_open(c, "message")
    note = await message(c, "step:0")
    assert note is not None and note.channel == "linkedin" and note.status == "draft"
    await draft_card._mark_sent(session, setup.user, Ref("message", str(note.id)), {})
    await flow_send(session)
    await waiting_on(c, "wait_reply")
    assert await stage_of(c) == "contacted"


# --- cancel, send now, pause, close ----------------------------------------------------------


async def test_cancel_during_the_grace_period_holds_the_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    intro = await message(c, "step:0")
    assert intro is not None
    await draft_card.cancel(session, setup.user, Ref("message", str(intro.id)), {})
    await flow_send(session)
    asked = await one_open(c, "message")
    await waiting_on(c, "wait_you")
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0 and await status_of(c, "step:0") == "draft"

    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert (await fetch(select(Decision.status).where(Decision.id == asked.id))) == "resolved"


async def test_send_now_skips_the_wait_for_the_follow_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    _, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    user = await fetch(select(User).where(User.id == c.user_id))
    await person_card.send_now(session, user, Ref("candidate", str(c.id)), {})
    await flow_send(session)
    # Drafted and sent straight away, four days early, with no grace period.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2


async def test_pausing_a_person_holds_the_send_until_resumed(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    ref = Ref("candidate", str(c.id))
    await person_card.pause(session, setup.user, ref, {})
    await flow_send(session)
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    await flow.skip(2 * DAY)
    assert sent_to("maya@") == 0

    await person_card.resume(session, setup.user, ref, {})
    await flow_send(session)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_pausing_the_search_holds_every_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await searches.pause(session, setup.search, actor="you")
    await flow_send(session)
    # Pausing a search doesn't signal its candidates: the send's own checks hold it, and the
    # workflow looks again shortly after.
    await flow.skip(GRACE)
    await flow.skip(timedelta(minutes=15))
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    assert sent_to("maya@") == 0
    await searches.resume(session, setup.search, actor="you")
    await flow_send(session)
    await flow.skip(timedelta(hours=7))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_closing_the_search_stops_the_sequence(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    search = await session.get(type(setup.search), setup.search.id)
    assert search is not None
    await session.refresh(search)
    await searches.close(session, search, "filled", actor="you")
    await flow_send(session)
    await flow.finished(wf(c))
    await flow.skip(5 * DAY)
    assert await message(c, "step:1") is None
    assert sent_to("maya@") == 1


# --- the mailbox's limits --------------------------------------------------------------------


async def test_the_daily_limit_holds_a_send_until_tomorrow(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot", daily_limit=1)
    first = await approved(session, flow, setup)
    second = await approved(session, flow, setup, name="Owen Grant", company="Ledgerly")
    await waiting_on(first, "send")
    await waiting_on(second, "send")
    await flow.skip(GRACE)
    await eventually(
        lambda: fetch(select(func.count()).where(Message.status == "sent")), lambda n: n == 1
    )
    held = first if await status_of(first, "step:0") == "approved" else second
    tz = ZoneInfo("America/Toronto")

    def at_midnight(s: dict[str, Any] | None) -> bool:
        if s is None or s["kind"] != "send" or s["at"] is None:
            return False
        at = datetime.fromisoformat(s["at"]).astimezone(tz)
        return (at.hour, at.minute) == (0, 0)

    # Held until midnight in the recruiter's time zone.
    await eventually(lambda: next_step(held), at_midnight)
    assert await status_of(held, "step:0") == "approved"
    await flow.skip(DAY)
    await eventually(lambda: status_of(held, "step:0"), lambda s: s == "sent")


async def test_quiet_hours_hold_a_send_until_they_end(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=3)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    step = await eventually(
        lambda: next_step(c),
        lambda s: (
            s is not None
            and s["at"] is not None
            and datetime.fromisoformat(s["at"]) > datetime.now(UTC) + timedelta(hours=2)
        ),
    )
    assert step is not None
    assert datetime.fromisoformat(step["at"]).astimezone(ZoneInfo(tz)).strftime("%H:%M") == end
    assert sent_to("maya@") == 0
    await flow.skip(timedelta(hours=3))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await flow.keep("candidate-held-by-quiet-hours", wf(c))


async def test_ending_quiet_hours_sends_what_they_held(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=3)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(
        lambda: next_step(c),
        lambda s: (
            s is not None
            and s["at"] is not None
            and datetime.fromisoformat(s["at"]) > datetime.now(UTC) + timedelta(hours=2)
        ),
    )
    # The recruiter turns quiet hours off; the settings route wakes the held send.
    user = await session.get(User, setup.user.id)
    assert user is not None
    user.rules = {**user.rules, "quiet_hours": {"from": "00:00", "to": "00:00", "tz": tz}}
    signals.queue(session, wf(c), "rules_changed")
    await flow.send(session)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


# --- replies ---------------------------------------------------------------------------------


async def test_a_reply_stops_the_follow_ups_and_an_opt_out_ends_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    got = await reply(session, setup, c, "Please take me off your list.")
    await flow.finished(wf(c))
    person = await fetch(select(Person).join(Candidate).where(Candidate.id == c.id))
    assert person.do_not_contact == "opted_out"
    assert await stage_of(c) == "declined"
    # The rules answer opt-outs alone, so a short confirmation went, and nothing after it.
    note = await message(c, f"confirm:{got.id}")
    assert note is not None and note.status == "sent"
    assert "won't contact you again" in note.body
    assert sent_to("maya@") == 2
    await flow.skip(10 * DAY)
    assert await message(c, "step:1") is None
    assert sent_to("maya@") == 2


async def test_an_opt_out_isnt_confirmed_when_you_review_everything(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    got = await reply(session, setup, c, "Please take me off your list.")
    await flow.finished(wf(c))
    assert await message(c, f"confirm:{got.id}") is None
    assert sent_to("maya@") == 1


async def test_a_decline_ends_the_sequence(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Thanks, but I'm not interested.")
    await flow.finished(wf(c))
    assert await stage_of(c) == "declined"


async def test_interest_is_handed_off_posted_and_emailed(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Sounds good, I'm interested. When can we talk")
    d = await one_open(c, "handoff")
    assert await stage_of(c) == "interested"
    turn = await eventually(
        lambda: fetch(select(Turn).where(Turn.key == f"handoff:{d.id}")), lambda t: t is not None
    )
    assert turn.kind == "update" and turn.search_id == setup.search.id
    assert turn.cards == [{"type": "person", "ref": f"candidate:{c.id}"}]
    await eventually(recruiter_emails, lambda n: n == 1)
    step = await waiting_on(c, "wait_you")
    assert step["decision_id"] == str(d.id)

    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    await replies.mark_handoff_done(session, setup.user, fresh, person)
    await flow_send(session)
    await flow.finished(wf(c))
    assert await stage_of(c) == "handed_off"
    await flow.keep("candidate-reply-handed-off", wf(c))


async def recruiter_emails() -> int:
    return sent_to("avery@example.com")


async def test_a_question_waits_for_the_recruiter_then_the_answer_goes(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "What does on-call look like?")
    d = await one_open(c, "reply")
    assert d.payload["reply_id"] == str(got.id) and d.payload["intent"] == "question"
    answer = await message(c, f"answer:{got.id}")
    assert answer is not None and answer.status == "draft"
    # The follow-up was stopped by the reply.
    await flow.skip(5 * DAY)
    assert await message(c, "step:1") is None

    await reply_card.send_answer(session, setup.user, Ref("message", str(got.id)), {})
    await flow_send(session)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    assert sent_to("maya@") == 2
    await flow.finished(wf(c))


async def test_not_now_is_answered_alone_and_checked_in_on_later(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    assert await open_decisions(c, "reply") == []
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    step = await waiting_on(c, "check_in")
    assert datetime.fromisoformat(step["at"]) > datetime.now(UTC) + timedelta(days=80)

    await flow.skip(91 * DAY)
    # The check-in picks the sequence up with the follow-up, on Autopilot without asking.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s in ("approved", "sent"))
    checked = await fetch(select(Activity).where(Activity.verb == "candidate.checked_in"))
    assert checked is not None and checked.data["reply_id"] == str(got.id)
    await flow.keep("candidate-not-now-check-in", wf(c))


async def test_a_late_reply_starts_the_finished_workflow_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    await flow.skip(8 * DAY)
    await flow.finished(wf(c))

    await reply(session, setup, c, "Sorry for the slow reply. Thanks, but I'm not interested.")
    await eventually(lambda: stage_of(c), lambda s: s == "declined")

    # --- duplicates and retries ------------------------------------------------------------------
    await flow.keep("candidate-late-reply", wf(c))


async def test_duplicate_signals_change_nothing(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "What does on-call look like?")
    await one_open(c, "reply")
    for _ in range(3):
        signals.queue(session, wf(c), "reply_received", {"message_id": str(got.id)})
        signals.queue(session, wf(c), "decided", {"decision_id": "nothing-new"})
        await flow_send(session)
    await flow.skip(GRACE * 2)
    await waiting_on(c, "wait_you")
    assert len(await open_decisions(c, "reply")) == 1
    readings = await fetch(
        select(func.count()).select_from(Activity).where(Activity.verb == "reply.read")
    )
    assert readings == 1
    assert sent_to("maya@") == 1


async def test_a_send_retried_after_gmail_took_it_isnt_sent_twice(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = sending._recorded
    calls = {"n": 0}

    async def dies_once(*args: Any, **kwargs: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("The worker died after Gmail took the message.")
        await real(*args, **kwargs)

    monkeypatch.setattr(sending, "_recorded", dies_once)
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await flow.skip(timedelta(seconds=10))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert calls["n"] == 2
    assert sent_to("maya@") == 1
    m = await message(c, "step:0")
    assert m is not None and m.external_id is not None and m.external_id.startswith("fake-")


async def test_an_opt_out_between_send_attempts_stops_the_email(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import people
    from app.db import get_sessionmaker
    from app.providers.gmail import GmailError

    real = FakeGmail.send
    calls = {"n": 0}

    async def opts_out_then_times_out(self: FakeGmail, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            async with get_sessionmaker()() as s:
                p = await s.scalar(select(Person).where(Person.email.like("maya@%")))
                assert p is not None
                await people.stop_contact(s, p, "opted_out", actor="system", why="Test")
                await s.commit()
            raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(FakeGmail, "send", opts_out_then_times_out)
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await flow.skip(timedelta(seconds=10))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "cancelled")
    assert calls["n"] == 1 and sent_to("maya@") == 0
    await flow.finished(wf(c))


async def test_a_failed_lookup_in_sent_never_sends_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.providers.gmail import GmailError

    real_send, real_find = FakeGmail.send, FakeGmail.find_sent
    calls = {"send": 0, "find": 0}

    async def takes_it_then_times_out(self: FakeGmail, *args: Any, **kwargs: Any) -> Any:
        calls["send"] += 1
        await real_send(self, *args, **kwargs)
        raise GmailError("Gmail didn't answer (ReadTimeout)", unconfirmed=True)

    async def unreachable_once(self: FakeGmail, *args: Any, **kwargs: Any) -> Any:
        calls["find"] += 1
        if calls["find"] == 1:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)
        return await real_find(self, *args, **kwargs)

    monkeypatch.setattr(FakeGmail, "send", takes_it_then_times_out)
    monkeypatch.setattr(FakeGmail, "find_sent", unreachable_once)
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert calls["send"] == 1 and calls["find"] == 2
    assert sent_to("maya@") == 1


async def test_changing_the_limits_keeps_the_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    import asyncio

    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    signals.queue(session, wf(c), "rules_changed")
    await flow.send(session)
    await asyncio.sleep(1)
    assert sent_to("maya@") == 0 and await status_of(c, "step:0") == "approved"
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_send_now_with_nothing_to_send_doesnt_rush_a_later_check_in(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")
    # Every step has gone, so the card refuses; a stray signal is dropped by the workflow.
    with pytest.raises(ActionRefused):
        user = await fetch(select(User).where(User.id == c.user_id))
        await person_card.send_now(session, user, Ref("candidate", str(c.id)), {})
    signals.queue(session, wf(c), "send_now")
    await flow.send(session)
    await waiting_on(c, "wait_reply")

    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    step = await waiting_on(c, "check_in")
    assert datetime.fromisoformat(step["at"]) > datetime.now(UTC) + timedelta(days=80)


# --- the Guard -------------------------------------------------------------------------------


async def guarded(c: Candidate) -> list[Activity]:
    return await fetch_all(
        select(Activity).where(Activity.candidate_id == c.id, Activity.verb == "message.guarded")
    )


async def test_the_guard_passes_an_autopilot_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    _, c = await contacted(session, flow, make_user)
    rows = await guarded(c)
    intro = await message(c, "step:0")
    assert intro is not None
    assert [(r.data["message_id"], r.data["passed"]) for r in rows] == [(str(intro.id), True)]


async def test_the_guard_holds_a_message_that_breaks_the_guidance(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    from app.shapes import Brief, dump

    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    brief = Brief.model_validate(setup.search.brief)
    brief.guidance.value = ["Never mention Maya."]
    setup.search.brief = dump(brief)
    await session.commit()
    c = await approved(session, flow, setup)

    asked = await one_open(c, "message")
    assert "Never mention Maya" in asked.payload["guard"]
    await waiting_on(c, "wait_you")
    assert await status_of(c, "step:0") == "draft"
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0
    rows = await guarded(c)
    assert len(rows) == 1 and rows[0].data["passed"] is False

    # The recruiter reads it and approves it: it goes without a second check.
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert len(await guarded(c)) == 1
    await flow.keep("candidate-guard-holds", wf(c))


async def test_an_answer_sent_alone_is_checked_by_the_guard(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    answer = await message(c, f"answer:{got.id}")
    assert answer is not None
    assert str(answer.id) in [r.data["message_id"] for r in await guarded(c)]


async def test_an_opt_out_after_the_hand_off_is_still_recorded(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Sounds good, I'm interested. When can we talk")
    await one_open(c, "handoff")
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    await replies.mark_handoff_done(session, setup.user, fresh, person)
    await flow_send(session)
    await flow.finished(wf(c))

    got = await reply(session, setup, c, "Actually, please take me off your list.")
    await eventually(
        lambda: fetch(select(Person.do_not_contact).join(Candidate).where(Candidate.id == c.id)),
        lambda v: v == "opted_out",
    )
    read = await fetch(select(Message.intent).where(Message.id == got.id))
    assert read == "opt_out"
    # Nothing is drafted or asked: the recruiter is the one talking to them.
    assert await message(c, f"answer:{got.id}") is None
    assert await open_decisions(c, "reply") == []


async def test_a_terminate_signal_ends_the_workflow(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    from temporalio.client import WorkflowExecutionStatus

    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    signals.terminate(session, wf(c), "The recruiter deleted their account")
    signals.terminate(session, "candidate:not-running", "Nothing to stop")
    await flow.send(session)
    await eventually(lambda: flow.status(wf(c)), lambda s: s == WorkflowExecutionStatus.TERMINATED)
    assert sent_to("maya@") == 0
