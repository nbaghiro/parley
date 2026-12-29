"""CandidateWorkflow on the time-skipping test server: the gates at each autonomy level, the grace
period, sending within the daily limit and quiet hours, replies of every intent, pause, close,
duplicate signals and a send retried after Gmail took it."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.api.enums.v1 import EventType
from temporalio.api.history.v1 import HistoryEvent
from temporalio.client import WorkflowExecutionStatus

from app import candidates, cards, decisions, people, replies, resolving, searches, signals
from app.activity import RUN_FINISHED, tokens_today
from app.agents.roles import REWRITE
from app.agents.runtime import RunInputs
from app.cards import draft as draft_card
from app.cards import person as person_card
from app.cards import reply as reply_card
from app.cards.base import Ref, key_of
from app.db import get_sessionmaker
from app.providers import gmail
from app.providers.fake_outreach import FakeGmail
from app.providers.gmail import GmailError, Sent
from app.refusals import ActionRefused
from app.routes.connections import connect_gmail
from app.shapes import CardRef, NextStep, QuietHours
from app.tables import (
    Activity,
    Candidate,
    Decision,
    Message,
    Person,
    PersonEmail,
    Search,
    Turn,
    User,
)
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually, run_tool
from tests.workflows.conftest import GRACE, Flow, fetch, fetch_all, stage_of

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
    step: NextStep | None = await fetch(select(Candidate.next_step).where(Candidate.id == c.id))
    return None if step is None else step.model_dump(mode="json")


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


async def test_review_everything_asks_before_each_step(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)

    asked = await one_open(c, "message")
    step = await waiting_on(c, "wait_you")
    assert step["decision_id"] == str(asked.id)
    intro = await message(c, "step:0")
    assert intro is not None
    assert intro.status == "draft"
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
    assert follow_up is not None
    assert follow_up.status == "draft"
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


async def test_discarding_an_approved_follow_up_ends_the_wait_at_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    follow_up = await message(c, "step:1")
    assert follow_up is not None
    await draft_card.discard(session, setup.user, Ref("message", str(follow_up.id)), {})
    await flow_send(session)
    # Woken by the discard, the workflow finishes without waiting out the grace period.
    await flow.finished(wf(c))
    assert await next_step(c) == NextStep(kind="none").model_dump(mode="json")
    assert sent_to("maya@") == 1


async def test_autopilot_sends_without_asking(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    step = await waiting_on(c, "send")
    intro = await message(c, "step:0")
    assert intro is not None
    assert intro.status == "approved"
    assert step["message_id"] == str(intro.id)
    assert step["label"] == "Intro to Maya"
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
    assert note is not None
    assert note.channel == "linkedin"
    assert note.status == "draft"
    await cards.act(
        session, setup.user, "mark_sent", key_of(draft_card.TYPE, draft_card.ref_of(note)), {}
    )
    await flow_send(session)
    await waiting_on(c, "wait_reply")
    assert await stage_of(c) == "contacted"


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
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"

    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert (await fetch(select(Decision.status).where(Decision.id == asked.id))) == "resolved"


async def test_a_rewrite_after_you_approved_waits_for_you_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    first = await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(c, "send")
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "", "body": "New text."}
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_message",
        args,
        role=REWRITE,
        candidate=fresh,
        inputs=RunInputs(rewrite=intro.id),
    )
    assert not failed, out
    await flow_send(session)
    asked = await one_open(c, "message")
    assert asked.id != first.id
    await waiting_on(c, "wait_you")
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"

    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    [email] = [s for s in FakeGmail.sent if "maya@" in s.to]
    assert "New text." in email.text


async def test_send_now_skips_the_wait_for_the_follow_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    _, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    user = await fetch(select(User).where(User.id == c.user_id))
    assert user is not None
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
    # Resuming wakes the candidates, so the send goes after its grace period, not the recheck.
    await waiting_on(c, "send")
    await flow.skip(GRACE)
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
    user.rules = user.rules.model_copy(
        update={
            "quiet_hours": QuietHours.model_validate({"from": "00:00", "to": "00:00", "tz": tz})
        }
    )
    signals.queue(session, wf(c), "rules_changed")
    await flow.send(session)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_a_reply_stops_the_follow_ups_and_an_opt_out_ends_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    got = await reply(session, setup, c, "Please take me off your list.")
    await flow.finished(wf(c))
    person = await fetch(select(Person).join(Candidate).where(Candidate.id == c.id))
    assert person is not None
    assert person.do_not_contact == "opted_out"
    assert await stage_of(c) == "declined"
    # The rules answer opt-outs alone, so a short confirmation went, and nothing after it.
    note = await message(c, f"confirm:{got.id}")
    assert note is not None
    assert note.status == "sent"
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
    assert turn is not None
    assert turn.kind == "update"
    assert turn.search_id == setup.search.id
    assert turn.cards == [CardRef(type="person", ref=f"candidate:{c.id}")]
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
    assert d.payload["reply_id"] == str(got.id)
    assert d.payload["intent"] == "question"
    answer = await message(c, f"answer:{got.id}")
    assert answer is not None
    assert answer.status == "draft"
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
    assert checked is not None
    assert checked.data["reply_id"] == str(got.id)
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
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1
    m = await message(c, "step:0")
    assert m is not None
    assert m.external_id is not None
    assert m.external_id.startswith("fake-")


async def test_an_opt_out_between_send_attempts_stops_the_email(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = FakeGmail.send
    calls = {"n": 0}

    async def opts_out_then_times_out(self: FakeGmail, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            async with get_sessionmaker()() as s:
                p = await s.scalar(
                    select(Person)
                    .join(PersonEmail, PersonEmail.person_id == Person.id)
                    .where(PersonEmail.email.like("maya@%"))
                )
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
    assert calls["n"] == 1
    assert sent_to("maya@") == 0
    await flow.finished(wf(c))


async def test_a_failed_lookup_in_sent_never_sends_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_find = FakeGmail.find_sent
    calls = {"find": 0}

    async def unreachable_once(
        self: FakeGmail, refresh_token: str, *, mailbox: str, rfc_id: str
    ) -> Sent | None:
        calls["find"] += 1
        if calls["find"] == 1:
            raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)
        return await real_find(self, refresh_token, mailbox=mailbox, rfc_id=rfc_id)

    monkeypatch.setattr(FakeGmail, "find_sent", unreachable_once)
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert calls["find"] == 2
    assert sent_to("maya@") == 1


async def test_changing_the_limits_keeps_the_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    signals.queue(session, wf(c), "rules_changed")
    await flow.send(session)
    await flow.settle(wf(c))
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "approved"
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_tightening_the_autonomy_puts_an_approved_email_back_for_review(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(session, search, {"autonomy": "everything"}, actor="you")
    await flow.send(session)
    d = await one_open(c, "message")
    await flow.skip(GRACE * 2)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"
    intro = await message(c, "step:0")
    assert intro is not None
    assert d.message_id == intro.id
    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_tightening_the_autonomy_reaches_a_send_held_by_quiet_hours(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=2)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(
        lambda: message(c, "step:0"),
        lambda m: m is not None and m.due_at is not None and m.due_at > datetime.now(UTC),
    )
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(session, search, {"autonomy": "everything"}, actor="you")
    await flow.send(session)
    await one_open(c, "message")
    await flow.skip(timedelta(hours=3))
    await flow.skip(GRACE)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"


async def test_send_now_with_nothing_to_send_is_refused_and_dropped(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    _, c = await contacted(session, flow, make_user)
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")
    # Every step has gone, so the card refuses; a stray signal is dropped by the workflow.
    user = await fetch(select(User).where(User.id == c.user_id))
    assert user is not None
    with pytest.raises(ActionRefused):
        await person_card.send_now(session, user, Ref("candidate", str(c.id)), {})
    signals.queue(session, wf(c), "send_now")
    await flow.send(session)
    await waiting_on(c, "wait_reply")

    # The week's wait for a reply still runs its course, then the workflow ends.
    await flow.skip(8 * DAY)
    await flow.finished(wf(c))
    assert sent_to("maya@") == 2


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
    # The Guard's tokens count toward the recruiter's daily allowance.
    runs = await fetch_all(
        select(Activity).where(Activity.user_id == c.user_id, Activity.verb == RUN_FINISHED)
    )
    tokens = [r.data["tokens"] for r in [*runs, rows[0]]]
    assert all(isinstance(t, int) for t in tokens)
    assert rows[0].data["tokens"] != 0
    today = await tokens_today(session, c.user_id, "UTC", now=rows[0].created_at)
    assert today == sum(t for t in tokens if isinstance(t, int))


async def test_the_guard_holds_a_message_that_breaks_the_guidance(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    brief = setup.search.brief
    guidance = brief.guidance.model_copy(update={"value": ["Never mention Maya."]})
    setup.search.brief = brief.model_copy(update={"guidance": guidance})
    await session.commit()
    c = await approved(session, flow, setup)

    asked = await one_open(c, "message")
    guard = asked.payload["guard"]
    assert isinstance(guard, str)
    assert "Never mention Maya" in guard
    await waiting_on(c, "wait_you")
    assert await status_of(c, "step:0") == "draft"
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0
    rows = await guarded(c)
    assert len(rows) == 1
    assert rows[0].data["passed"] is False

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


async def resting(flow: Flow, c: Candidate) -> int:
    """Wait until the workflow sits on a timer, and return its history's length: a workflow
    that keeps looking again without waiting never gets there."""

    async def events() -> list[HistoryEvent]:
        return list((await flow.handle(wf(c)).fetch_history()).events)

    found = await eventually(
        events, lambda e: e[-1].event_type == EventType.EVENT_TYPE_TIMER_STARTED
    )
    return len(found)


async def history_length(flow: Flow, c: Candidate) -> int:
    return len((await flow.handle(wf(c)).fetch_history()).events)


async def test_a_linkedin_not_now_waits_for_the_recruiter(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Autopilot answers a not-now alone, but not on LinkedIn: Parley can't send there, so the
    answer waits as a reply decision and the workflow waits with it."""
    setup, c = await contacted(session, flow, make_user)
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    got = await replies.record_linkedin_reply(
        session, search, fresh, person, "Not right now, maybe in a few months."
    )
    await flow_send(session)
    d = await one_open(c, "reply")
    answer = await message(c, f"answer:{got.id}")
    assert answer is not None
    assert (answer.channel, answer.status) == ("linkedin", "draft")
    assert d.message_id == answer.id
    await waiting_on(c, "wait_you")
    events = await resting(flow, c)
    await asyncio.sleep(1)
    assert await history_length(flow, c) == events
    assert sent_to("maya@") == 1

    # Older code approved such an answer alone. The workflow puts it back as a draft and asks.
    async with get_sessionmaker()() as s:
        stuck = await s.get(Message, answer.id)
        opened = await s.get(Decision, d.id)
        assert stuck is not None
        assert opened is not None
        stuck.status = "approved"
        await decisions.withdraw(s, opened)
        signals.queue(s, wf(c), "edit")
        await flow.send(s)
    asked = await one_open(c, "message")
    assert asked.message_id == answer.id
    assert await status_of(c, f"answer:{got.id}") == "draft"
    await waiting_on(c, "wait_you")


async def test_two_replies_before_parley_reads_them_get_one_answer(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    _, c = await contacted(session, flow, make_user)
    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    first, second = [
        await replies.record_reply(
            session, candidate=fresh, person=person, channel="email", body=body, subject="Re: x"
        )
        for body in ("Not right now, maybe in a few months.", "Not now, try me in the spring.")
    ]
    await flow_send(session)
    await eventually(lambda: status_of(c, f"answer:{second.id}"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{second.id}"), lambda s: s == "sent")
    await waiting_on(c, "check_in")
    assert await message(c, f"answer:{first.id}") is None
    assert await fetch(select(Message.intent).where(Message.id == first.id)) == "not_now"
    assert await open_decisions(c, "reply") == []
    assert sent_to("maya@") == 2


async def test_a_newer_reply_cancels_an_answer_waiting_out_its_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    first = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{first.id}"), lambda s: s == "approved")
    await waiting_on(c, "send")
    second = await reply(session, setup, c, "Actually, where is the role based?")
    assert await status_of(c, f"answer:{first.id}") == "cancelled"
    await eventually(lambda: status_of(c, f"answer:{second.id}"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{second.id}"), lambda s: s == "sent")
    assert await status_of(c, f"answer:{first.id}") == "cancelled"
    assert sent_to("maya@") == 2
    cancelled = await fetch(
        select(Activity).where(Activity.candidate_id == c.id, Activity.verb == "message.cancelled")
    )
    assert cancelled is not None
    assert cancelled.actor == "parley"


async def test_not_now_after_the_last_step_promises_no_check_in(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The check-in is the sequence's next step. With every step gone there's none, so the card
    doesn't promise one and nothing claims it happened."""
    setup, c = await contacted(session, flow, make_user)
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    await flow.finished(wf(c))
    step = await next_step(c)
    assert step is not None
    assert step["kind"] == "none"
    checked = await fetch(
        select(Activity).where(
            Activity.candidate_id == c.id, Activity.verb == "candidate.checked_in"
        )
    )
    assert checked is None
    assert sent_to("maya@") == 3


async def test_a_follow_up_taken_out_of_the_sequence_doesnt_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    await waiting_on(c, "send")
    user = await session.get(User, setup.user.id)
    assert user is not None
    user.rules = user.rules.model_copy(update={"sequence": user.rules.sequence[:1]})
    signals.queue(session, wf(c), "send_now")
    await flow.send(session)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "cancelled")
    failed = await fetch(
        select(Activity).where(Activity.candidate_id == c.id, Activity.verb == "message.failed")
    )
    assert failed is not None
    assert failed.data["reason"] == "This step was taken out of the sequence, so it won't be sent."
    await flow.skip(GRACE)
    assert sent_to("maya@") == 1
    await waiting_on(c, "wait_reply")


async def test_someone_excluded_mid_sequence_isnt_written_to_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Their company joins the account's exclusions after the intro went: when the follow-up's
    day comes the Writer doesn't run for them and the sequence ends."""
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    user = await session.get(User, setup.user.id)
    assert user is not None
    exclude = user.rules.exclude.model_copy(update={"companies": ["Lumen Pay"]})
    user.rules = user.rules.model_copy(update={"exclude": exclude})
    await session.commit()
    writer_runs = select(func.count()).where(
        Activity.candidate_id == c.id,
        Activity.verb == RUN_FINISHED,
        Activity.data["role"].astext == "writer",
    )
    before = await fetch(writer_runs)
    await flow.skip(4 * DAY)
    await flow.finished(wf(c))
    assert await message(c, "step:1") is None
    assert await fetch(writer_runs) == before
    assert sent_to("maya@") == 1


async def test_a_discarded_intro_skips_the_person_and_approving_them_again_rewrites_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await approved(session, flow, setup)
    first = await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await resolving.answer(session, setup.user, first, "discard")
    await flow.send(session)
    await flow.finished(wf(c))
    assert await stage_of(c) == "skipped"

    await person_card.undo(session, setup.user, Ref("candidate", str(c.id)), {})
    await person_card.approve(session, setup.user, Ref("candidate", str(c.id)), {})
    await flow.send(session)
    again = await one_open(c, "message")
    assert again.id != first.id
    assert await status_of(c, "step:0") == "draft"
    assert sent_to("maya@") == 0


async def test_resuming_after_an_exclusion_is_lifted_writes_the_intro_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Leaving out the person's company cancels the intro waiting for approval and ends the
    sequence. Lifting it and choosing Resume starts the sequence again, and the intro is drafted
    and put to the recruiter as the search's autonomy says."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await approved(session, flow, setup)
    first = await one_open(c, "message")
    user = await session.get(User, setup.user.id)
    assert user is not None
    before = user.rules
    exclude = before.exclude.model_copy(update={"companies": ["Lumen Pay"]})
    user.rules = before.model_copy(update={"exclude": exclude})
    await people.leave_out(session, user)
    await flow.send(session)
    await flow.finished(wf(c))
    assert await status_of(c, "step:0") == "cancelled"

    lifted, user.rules = user.rules, before
    asked = await people.ask_to_resume(session, user, lifted)
    assert asked is not None
    await resolving.answer(session, user, asked, "resume")
    await flow.send(session)

    again = await one_open(c, "message")
    assert again.id != first.id
    assert await status_of(c, "step:0") == "draft"
    await waiting_on(c, "wait_you")
    assert sent_to("maya@") == 0


async def test_a_terminate_signal_ends_the_workflow(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    signals.terminate(session, wf(c), "The recruiter deleted their account")
    signals.terminate(session, "candidate:not-running", "Nothing to stop")
    await flow.send(session)
    await eventually(lambda: flow.status(wf(c)), lambda s: s == WorkflowExecutionStatus.TERMINATED)
    assert sent_to("maya@") == 0


async def test_a_lagging_search_in_sent_isnt_trusted(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gmail took the intro but its answer was lost, and its search hasn't caught up yet.
    real_find = FakeGmail.find_sent
    looks = {"n": 0}

    async def lagging(
        self: FakeGmail, refresh_token: str, *, mailbox: str, rfc_id: str
    ) -> Sent | None:
        looks["n"] += 1
        if looks["n"] == 1:
            return None
        return await real_find(self, refresh_token, mailbox=mailbox, rfc_id=rfc_id)

    monkeypatch.setattr(FakeGmail, "find_sent", lagging)
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert looks["n"] == 2
    assert sent_to("maya@") == 1


async def test_gmail_reconnected_as_someone_else_between_attempts_sends_nothing_more(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_send = FakeGmail.send
    user_id: list[Any] = []

    async def lost_then_reconnected(
        self: FakeGmail, refresh_token: str, raw: bytes, **kw: Any
    ) -> Sent:
        try:
            return await real_send(self, refresh_token, raw, **kw)
        finally:
            async with get_sessionmaker()() as s:
                u = await s.get(User, user_id[0])
                assert u is not None
                grant = gmail.Grant(
                    refresh_token="fake-refresh-ok",
                    scopes=gmail.SCOPES,
                    email="avery.chen@other.example",
                )
                await connect_gmail(s, u, grant)
                await s.commit()

    monkeypatch.setattr(FakeGmail, "send", lost_then_reconnected)
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer", autonomy="autopilot"
    )
    user_id.append(setup.user.id)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "failed")
    # Only the old mailbox could say whether it went: the recruiter is asked to look there.
    asked = await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    assert asked.message_id == intro.id
    assert [str(s.message["From"]) for s in FakeGmail.sent] == [
        '"Avery Chen, Chen Talent" <avery@example.com>'
    ]


async def test_a_held_send_cancelled_and_approved_again_keeps_its_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=2)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    held = await eventually(
        lambda: message(c, "step:0"),
        lambda m: m is not None and m.due_at is not None and m.due_at > datetime.now(UTC),
    )
    assert held is not None
    user = await session.get(User, setup.user.id)
    assert user is not None
    await draft_card.cancel(session, user, Ref("message", str(held.id)), {})
    await flow_send(session)
    await one_open(c, "message")

    # Quiet hours off, approved again, and the settings change wakes the workflow.
    await session.refresh(user)
    user.rules = user.rules.model_copy(
        update={
            "quiet_hours": QuietHours.model_validate({"from": "00:00", "to": "00:00", "tz": tz})
        }
    )
    await session.commit()
    await draft_card.approve(session, user, Ref("message", str(held.id)), {})
    signals.queue(session, wf(c), "rules_changed")
    await flow_send(session)
    await waiting_on(c, "send")
    await flow.skip(timedelta(seconds=5))
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "approved"
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1
    await flow.keep("candidate-held-cancelled-approved-again", wf(c))


async def test_connecting_gmail_sends_an_email_held_for_it_at_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token=None, autonomy="autopilot")
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(
        lambda: message(c, "step:0"),
        lambda m: m is not None and m.due_at is not None and m.due_at > datetime.now(UTC),
    )
    assert sent_to("maya@") == 0
    user = await session.get(User, setup.user.id)
    assert user is not None
    grant = gmail.Grant(refresh_token="fake-refresh-ok", scopes=gmail.SCOPES, email=user.email)
    await connect_gmail(session, user, grant)
    await flow_send(session)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1
