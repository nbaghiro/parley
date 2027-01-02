"""CandidateWorkflow on the time-skipping test server: the gates at each autonomy level, the grace
period, sending within the daily limit and quiet hours, replies of every intent, pause, close,
duplicate signals and a send retried after Gmail took it."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.api.enums.v1 import EventType
from temporalio.api.history.v1 import HistoryEvent
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter

from app import (
    candidates,
    cards,
    decisions,
    people,
    replies,
    resolving,
    searches,
    sending,
    signals,
    status,
)
from app.activity import RUN_FINISHED, tokens_today
from app.agents.classify import classify
from app.agents.engine import Usage
from app.agents.roles import REWRITE
from app.agents.runtime import AgentLLM, RunInputs
from app.cards import draft as draft_card
from app.cards import person as person_card
from app.cards import reply as reply_card
from app.cards.base import Ref, key_of
from app.db import get_sessionmaker
from app.providers import gmail
from app.providers.fake_outreach import FakeGmail
from app.refusals import ActionRefused
from app.replies import Reading
from app.routes.connections import connect_gmail
from app.shapes import CardRef, NextStep, QuietHours, Step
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
from app.workflows.base import AFTER_FAILURE
from app.workflows.shared import NextStepIn, Timing, until
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually, run_tool, sign_in
from tests.workflows.conftest import GRACE, Flow, fetch, fetch_all, stage_of

DAY = timedelta(days=1)


async def approved(
    session: AsyncSession,
    flow: Flow,
    setup: outreach.Setup,
    *,
    name: str = "Maya Okafor",
    company: str = "Lumen Pay",
    email: str | object | None = ...,
) -> Candidate:
    """A candidate the recruiter approves, which starts their workflow."""
    c = await outreach.candidate(
        session, setup, stage="new", name=name, company=company, email=email
    )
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


async def press(client: AsyncClient, verb: str, key: str) -> None:
    """Press a card's button, as the web app does."""
    r = await client.post("/api/act", json={"verb": verb, "ref": key})
    assert r.status_code == 200, r.text


def draft_key(m: Message) -> str:
    return f"draft:message:{m.id}"


def person_key(c: Candidate) -> str:
    return f"person:candidate:{c.id}"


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
        "until_reply": True,
    }
    await flow.keep("candidate-draft-send-follow-up", wf(c))


async def test_approve_intros_asks_for_the_intro_only(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """From Needs you: approving the person starts their workflow, which drafts the intro and
    asks for it; approving the intro sends it, and the follow-up goes unasked."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )
    await session.commit()
    asked = await one_open(c, "person")
    r = await client.post(
        "/api/decisions/resolve", json={"decision_ids": [str(asked.id)], "answer": "approve"}
    )
    assert r.status_code == 200, r.text
    intro_asked = await one_open(c, "message")
    r = await client.post(
        "/api/decisions/resolve",
        json={"decision_ids": [str(intro_asked.id)], "answer": "approve"},
    )
    assert r.status_code == 200, r.text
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
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup, c = await contacted(session, flow, make_user)
    sign_in(client, setup.user)
    await waiting_on(c, "wait_reply")
    await flow.skip(4 * DAY)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "approved")
    follow_up = await message(c, "step:1")
    assert follow_up is not None
    await press(client, "discard", draft_key(follow_up))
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
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    intro = await message(c, "step:0")
    assert intro is not None
    await press(client, "cancel", person_key(c))
    asked = await one_open(c, "message")
    await waiting_on(c, "wait_you")
    await flow.skip(GRACE * 3)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"

    await press(client, "approve", draft_key(intro))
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
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup, c = await contacted(session, flow, make_user)
    sign_in(client, setup.user)
    await waiting_on(c, "wait_reply")
    await press(client, "send_now", person_key(c))
    # Drafted and sent straight away, four days early, with no grace period.
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 2


async def test_taking_over_ends_the_sequence(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup, c = await contacted(session, flow, make_user)
    sign_in(client, setup.user)
    await waiting_on(c, "wait_reply")
    await press(client, "take_over", person_key(c))
    await flow.finished(wf(c))
    await flow.skip(5 * DAY)
    assert await message(c, "step:1") is None
    assert sent_to("maya@") == 1
    assert await stage_of(c) == "handed_off"


async def test_pausing_a_person_holds_the_send_until_resumed(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await press(client, "pause", person_key(c))
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    await flow.skip(2 * DAY)
    assert sent_to("maya@") == 0

    await press(client, "resume", person_key(c))
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_an_intro_approved_while_paused_goes_at_once_on_resume_after_its_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="everything")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    await press(client, "pause", person_key(c))
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    intro = await message(c, "step:0")
    assert intro is not None
    await press(client, "approve", draft_key(intro))
    await flow_send(session)
    await flow.skip(2 * DAY)
    assert sent_to("maya@") == 0

    # Its grace period ran while paused, as it does for a send the pause held later.
    await press(client, "resume", person_key(c))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_pausing_the_search_holds_every_send(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    assert await resting(flow, c) == GRACE
    url = f"/api/searches/{setup.search.id}"
    assert (await client.post(f"{url}/pause")).status_code == 200
    # Pausing a search doesn't signal its candidates: the send's own checks hold it when the
    # grace period ends, and the workflow looks again shortly after.
    await flow.skip(GRACE)
    await flow.skip(timedelta(minutes=15))
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    assert sent_to("maya@") == 0
    assert (await client.post(f"{url}/resume")).status_code == 200
    # Resuming wakes the candidates, and the held send goes at once: its grace period already
    # ran before the pause held it.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert sent_to("maya@") == 1


async def test_a_send_held_by_a_pause_says_paused_not_a_time(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """The time a paused send is held until is only when Parley looks again, so the line says
    Paused rather than a send time that won't come."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    assert await resting(flow, c) == GRACE
    assert (await client.post("/api/settings/pause")).status_code == 200
    await flow.skip(GRACE)
    await eventually(lambda: next_step(c), lambda s: s is not None and s["label"] == "Paused")
    assert sent_to("maya@") == 0
    history = await flow.handle(wf(c)).fetch_history()
    shown: list[NextStep | None] = []
    sent = False
    for event in history.events:
        if event.event_type != EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED:
            continue
        attrs = event.activity_task_scheduled_event_attributes
        if attrs.activity_type.name == "candidate.send":
            sent = True
        elif sent and attrs.activity_type.name == "set_next_step":
            (inp,) = await pydantic_data_converter.decode(attrs.input.payloads, [NextStepIn])
            shown.append(inp.next_step)
    assert shown
    assert all(s is not None and s.kind == "none" and s.label == "Paused" for s in shown)


async def test_closing_the_search_stops_the_sequence(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup, c = await contacted(session, flow, make_user)
    sign_in(client, setup.user)
    await waiting_on(c, "wait_reply")
    r = await client.post(f"/api/searches/{setup.search.id}/close", json={"reason": "filled"})
    assert r.status_code == 200, r.text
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


async def test_an_intro_you_approve_in_quiet_hours_goes_when_they_end_without_a_second_wait(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Its grace period ran out long before quiet hours end, so it goes at the time the card
    and the person's next step show, not a grace period after it."""
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=3)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="intros", quiet_hours=quiet)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )
    await session.commit()
    asked = await one_open(c, "person")
    r = await client.post(
        "/api/decisions/resolve", json={"decision_ids": [str(asked.id)], "answer": "approve"}
    )
    assert r.status_code == 200, r.text
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await press(client, "approve", draft_key(intro))
    approved_intro = await message(c, "step:0")
    assert approved_intro is not None
    assert approved_intro.due_at is not None
    step = await eventually(
        lambda: next_step(c),
        lambda s: s is not None and s["kind"] == "send" and s["at"] is not None,
    )
    assert step is not None
    assert datetime.fromisoformat(step["at"]) == approved_intro.due_at
    assert approved_intro.due_at.astimezone(ZoneInfo(tz)).strftime("%H:%M") == end

    await flow.skip(until(datetime.now(UTC), approved_intro.due_at) - timedelta(seconds=30))
    assert sent_to("maya@") == 0
    await flow.skip(timedelta(seconds=45))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")


async def test_ending_quiet_hours_sends_what_they_held(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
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
    # The recruiter turns quiet hours off in Settings, which wakes the held send.
    sign_in(client, setup.user)
    rules = (await client.get("/api/settings")).json()
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": tz}
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text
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


async def test_a_hand_off_for_a_rule_names_the_rule_not_interest(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "What's the salary range for this one?")
    d = await one_open(c, "handoff")
    turn = await eventually(
        lambda: fetch(select(Turn).where(Turn.key == f"handoff:{d.id}")), lambda t: t is not None
    )
    assert turn is not None
    assert turn.body == "Maya Okafor asks about pay, so Parley handed them to you."
    await eventually(recruiter_emails, lambda n: n == 1)
    [email] = [s for s in FakeGmail.sent if "avery@example.com" in s.to]
    assert email.message["Subject"] == (
        "Maya Okafor asks about pay (Senior Backend Engineer, Payments)"
    )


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
    step = await waiting_on(c, "send")
    # An answer to her reply goes whatever she says next, so the line promises no "unless".
    shown = NextStep.model_validate(step)
    assert (shown.label, shown.until_reply) == ("Answer to Maya", False)
    assert status.step_line(shown, "Maya Okafor", "UTC").startswith("Answer to Maya sends ")
    assert "unless" not in status.step_line(shown, "Maya Okafor", "UTC")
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


async def test_send_now_on_a_check_in_sends_it_at_once(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Not on the follow-up's day, which Send now would otherwise leave it waiting for, and
    written as the check-in rather than the plain follow-up."""
    setup, c = await contacted(session, flow, make_user)
    sign_in(client, setup.user)
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "approved")
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, f"answer:{got.id}"), lambda s: s == "sent")
    await waiting_on(c, "check_in")

    await press(client, "send_now", person_key(c))
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")
    assert sent_to("maya@") == 3
    checked_in = await message(c, "step:1")
    assert checked_in is not None
    assert "follow up on my note" not in checked_in.body
    assert "checking in" in checked_in.body.lower()
    assert await stage_of(c) == "contacted"


async def test_not_now_on_a_not_now_reply_plans_no_check_in(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The card says Parley won't follow up, so closing the reply without an answer ends the
    sequence: no check-in later."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot", answers=["opt_out"])
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    got = await reply(session, setup, c, "Not right now, maybe in a few months.")
    await one_open(c, "reply")
    await reply_card.not_now(session, setup.user, Ref("message", str(got.id)), {})
    await flow_send(session)
    await flow.finished(wf(c))
    step = await next_step(c)
    assert step is not None
    assert step["kind"] == "none"
    await flow.skip(91 * DAY)
    assert await message(c, "step:1") is None
    assert sent_to("maya@") == 1


async def test_a_handed_off_person_writing_again_is_only_noted(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Before the recruiter marks the hand-off handled, more replies go on the timeline and
    nothing else: no answer, no second hand-off and no second email to the recruiter."""
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Sounds good, I'm interested. When can we talk")
    d = await one_open(c, "handoff")
    await eventually(recruiter_emails, lambda n: n == 1)
    question = await reply(session, setup, c, "One more thing: where is the role based?")
    await eventually(
        lambda: fetch(select(Message.intent).where(Message.id == question.id)),
        lambda v: v is not None,
    )
    again = await reply(
        session, setup, c, "Also keen to hear about the team. Let's talk, interested."
    )
    await eventually(
        lambda: fetch(select(Message.intent).where(Message.id == again.id)),
        lambda v: v is not None,
    )
    await waiting_on(c, "wait_you")
    assert [x.id for x in await open_decisions(c, "handoff")] == [d.id]
    assert await open_decisions(c, "reply") == []
    assert await message(c, f"answer:{question.id}") is None
    assert await message(c, f"answer:{again.id}") is None
    await flow.skip(GRACE)
    assert await recruiter_emails() == 1
    assert sent_to("maya@") == 1

    fresh = await session.get(Candidate, c.id)
    assert fresh is not None
    await session.refresh(fresh)
    person = await outreach.person_of(session, fresh)
    await replies.mark_handoff_done(session, setup.user, fresh, person)
    await flow_send(session)
    await flow.finished(wf(c))
    assert await stage_of(c) == "handed_off"
    assert await open_decisions(c, "handoff") == []


async def test_an_opt_out_while_handed_off_still_acts(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Sounds good, I'm interested. When can we talk")
    await one_open(c, "handoff")
    await reply(session, setup, c, "Actually, please take me off your list.")
    await eventually(
        lambda: fetch(select(Person.do_not_contact).join(Candidate).where(Candidate.id == c.id)),
        lambda v: v == "opted_out",
    )


async def test_a_reply_that_cant_be_read_after_parley_stopped_asks_nothing(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """The recruiter owns the conversation once it's handed off, so a reply the model can't read
    opens no reply decision. It's read again, and an opt-out in it still counts."""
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

    got = await reply(session, setup, c, "simulate an error once. Please take me off your list.")
    await eventually(
        lambda: fetch(select(Message.intent).where(Message.id == got.id)),
        lambda v: v == "opt_out",
        seconds=60,
    )
    assert await open_decisions(c, "reply") == []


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
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-timeout", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    # Gmail didn't answer the first try, and Maya opts out before the retry.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sending")
    async with get_sessionmaker()() as s:
        p = await s.scalar(
            select(Person)
            .join(PersonEmail, PersonEmail.person_id == Person.id)
            .where(PersonEmail.email.like("maya@%"))
        )
        assert p is not None
        await people.stop_contact(s, p, "opted_out", actor="system", why="Test")
        await s.commit()
    await flow.skip(timedelta(seconds=10))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "cancelled")
    assert FakeGmail.attempts == ["maya@lumenpay.example"]
    assert sent_to("maya@") == 0
    await flow.finished(wf(c))


async def test_a_failed_lookup_in_sent_never_sends_again(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session,
        make_user,
        gmail_token="fake-refresh-lost-answer-lookup-fails-once",
        autonomy="autopilot",
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert FakeGmail.attempts == ["maya@lumenpay.example"]
    assert sent_to("maya@") == 1


async def test_a_look_in_sent_that_keeps_failing_is_handed_to_the_recruiter(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Gmail took the email but never confirmed it, and every look in Sent fails. Parley never
    sends it again, and after an hour it stops looking and asks the recruiter to check Sent."""
    setup = await outreach.ready(
        session,
        make_user,
        gmail_token="fake-refresh-lost-answer-lookup-fails",
        autonomy="autopilot",
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sending")
    for _ in range(7):
        await flow.skip(timedelta(minutes=10))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "failed")
    asked = await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    assert asked.message_id == intro.id
    failed = await fetch(
        select(Activity).where(Activity.candidate_id == c.id, Activity.verb == "message.failed")
    )
    assert failed is not None
    assert failed.data["reason"] == sending.UNCHECKED
    assert FakeGmail.attempts == ["maya@lumenpay.example"]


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
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    r = await client.patch(
        f"/api/searches/{setup.search.id}", json={"rules": {"autonomy": "everything"}}
    )
    assert r.status_code == 200, r.text
    d = await one_open(c, "message")
    await flow.skip(GRACE * 2)
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "draft"
    intro = await message(c, "step:0")
    assert intro is not None
    assert d.message_id == intro.id
    await press(client, "approve", draft_key(intro))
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


async def test_send_now_that_stops_for_approval_doesnt_carry_over(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Send now drafts the follow-up early. Under Review everything it then waits for the
    recruiter, and what they approve goes when the draft card says, after its grace period,
    rather than at once."""
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")

    user = await fetch(select(User).where(User.id == c.user_id))
    assert user is not None
    await person_card.send_now(session, user, Ref("candidate", str(c.id)), {})
    await flow_send(session)
    await one_open(c, "message")
    follow_up = await message(c, "step:1")
    assert follow_up is not None
    await waiting_on(c, "wait_you")
    await flow.skip(2 * DAY)

    await approve_draft(session, setup.user, follow_up)
    step = await waiting_on(c, "send")
    approved_follow_up = await message(c, "step:1")
    assert approved_follow_up is not None
    assert approved_follow_up.due_at is not None
    assert datetime.fromisoformat(step["at"]) == approved_follow_up.due_at
    await flow.settle(wf(c))
    assert await status_of(c, "step:1") == "approved"
    assert sent_to("maya@") == 1
    await flow.skip(2 * DAY + GRACE)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "sent")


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


async def resting(flow: Flow, c: Candidate) -> timedelta:
    """Wait until the workflow sits on a timer, and return how long it set it for: a workflow
    that keeps looking again without waiting never gets there."""

    async def events() -> list[HistoryEvent]:
        return list((await flow.handle(wf(c)).fetch_history()).events)

    found = await eventually(
        events, lambda e: e[-1].event_type == EventType.EVENT_TYPE_TIMER_STARTED
    )
    return found[-1].timer_started_event_attributes.start_to_fire_timeout.ToTimedelta()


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
    assert await resting(flow, c) == Timing().recheck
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


async def test_moving_a_follow_up_earlier_reaches_people_waiting_for_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await waiting_on(c, "wait_reply")
    search = await session.get(Search, setup.search.id)
    assert search is not None
    sooner = [outreach.SEQUENCE[0], outreach.SEQUENCE[1].model_copy(update={"day": 1})]
    await searches.set_rules(session, search, {"sequence": sooner}, actor="you")
    await flow.send(session)
    await flow.skip(DAY + timedelta(hours=1))
    await eventually(lambda: status_of(c, "step:1"), lambda s: s in ("approved", "sent"))


async def test_a_follow_up_added_in_ground_rules_reaches_people_in_the_reply_window(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    setup = await outreach.ready(
        session, make_user, autonomy="autopilot", sequence=outreach.SEQUENCE[:1]
    )
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")
    added = [*outreach.SEQUENCE[:1], outreach.SEQUENCE[1].model_copy(update={"day": 1})]
    r = await client.put(
        "/api/settings", json={"sequence": [s.model_dump(mode="json") for s in added]}
    )
    assert r.status_code == 200, r.text
    await flow.settle(wf(c))
    await flow.skip(DAY + timedelta(hours=1))
    await eventually(lambda: status_of(c, "step:1"), lambda s: s in ("approved", "sent"))


async def test_a_follow_up_added_after_the_sequence_finished_doesnt_pick_them_up(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session, make_user, autonomy="autopilot", sequence=outreach.SEQUENCE[:1]
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await flow.skip(8 * DAY)
    await flow.finished(wf(c))
    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(session, search, {"sequence": outreach.SEQUENCE}, actor="you")
    await flow.send(session)
    await flow.skip(5 * DAY)
    assert await message(c, "step:1") is None
    assert sent_to("maya@") == 1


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
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    # Gmail took the intro but its answer was lost, and its search hasn't caught up yet.
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer-sent-lags", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    for _ in range(4):
        await flow.skip(timedelta(seconds=30))
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    assert FakeGmail.attempts == ["maya@lumenpay.example"]
    assert sent_to("maya@") == 1


async def test_gmail_reconnected_as_someone_else_between_attempts_sends_nothing_more(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer", autonomy="autopilot"
    )
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    # Gmail took the intro but its answer was lost; the recruiter reconnects as another
    # address before the retry.
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sending")
    async with get_sessionmaker()() as s:
        u = await s.get(User, setup.user.id)
        assert u is not None
        grant = gmail.Grant(
            refresh_token="fake-refresh-ok", scopes=gmail.SCOPES, email="avery.chen@other.example"
        )
        await connect_gmail(s, u, grant)
        await s.commit()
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


async def test_an_email_edited_while_held_gets_a_fresh_grace_period(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Quiet hours held it after its grace period, but the new text hasn't had one: ending
    quiet hours sends it a grace period after the edit, not at once."""
    tz = "America/Toronto"
    now = datetime.now(UTC).astimezone(ZoneInfo(tz))
    start = (now - timedelta(hours=1)).strftime("%H:%M")
    end = (now + timedelta(hours=2)).strftime("%H:%M")
    quiet = QuietHours(**{"from": start, "to": end, "tz": tz})
    setup = await outreach.ready(session, make_user, autonomy="autopilot", quiet_hours=quiet)
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    held = await eventually(
        lambda: message(c, "step:0"),
        lambda m: m is not None and m.due_at is not None and m.due_at > datetime.now(UTC),
    )
    assert held is not None
    r = await client.post(
        "/api/act",
        json={"verb": "edit", "ref": draft_key(held), "args": {"body": "Edited while held."}},
    )
    assert r.status_code == 200, r.text
    await flow.settle(wf(c))

    rules = (await client.get("/api/settings")).json()
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": tz}
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text
    await flow.settle(wf(c))
    assert sent_to("maya@") == 0
    assert await status_of(c, "step:0") == "approved"
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    [email] = [s for s in FakeGmail.sent if "maya@" in s.to]
    assert "Edited while held." in email.text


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


async def test_closing_the_search_cancels_what_hasnt_gone(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """An intro waiting out its grace period and one waiting for approval are both cancelled,
    with the reason on the trail, so nothing reads as about to send from a closed search."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    waiting = await approved(session, flow, setup)
    asked = await approved(session, flow, setup, name="Owen Grant", company="Ledgerly")
    await one_open(waiting, "message")
    await one_open(asked, "message")
    intro = await message(waiting, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(waiting, "send")

    r = await client.post(f"/api/searches/{setup.search.id}/close", json={"reason": "filled"})
    assert r.status_code == 200, r.text
    await flow.finished(wf(waiting))
    await flow.finished(wf(asked))
    assert await status_of(waiting, "step:0") == "cancelled"
    assert await status_of(asked, "step:0") == "cancelled"
    assert await open_decisions(asked, "message") == []
    whys = await fetch_all(
        select(Activity.data["why"].astext).where(Activity.verb == "message.cancelled")
    )
    assert whys == ["Search closed", "Search closed"]
    await flow.skip(GRACE)
    assert sent_to("maya@") == 0


async def test_a_step_taken_out_of_the_sequence_leaves_needs_you(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    """Under Review everything the follow-up waits for approval. Taking it out of the sequence
    cancels the draft and withdraws its decision, and the step that moves into its place (here
    a LinkedIn note) is written afresh rather than sent as the old email."""
    note = Step(day=4, channel="linkedin", label="Note")
    setup = await outreach.ready(
        session, make_user, autonomy="everything", sequence=[*outreach.SEQUENCE, note]
    )
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")
    await flow.skip(4 * DAY + timedelta(hours=1))
    follow_up = await one_open(c, "message")
    drafted = await message(c, "step:1")
    assert drafted is not None
    assert (drafted.channel, follow_up.message_id) == ("email", drafted.id)

    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(
        session, search, {"sequence": [outreach.SEQUENCE[0], note]}, actor="you"
    )
    await flow.send(session)
    fresh = await eventually(
        lambda: fetch_all(select(Decision).where(Decision.id == follow_up.id)),
        lambda d: d[0].status == "withdrawn",
    )
    assert fresh
    why = await fetch(
        select(Activity.data["why"].astext).where(Activity.verb == "message.cancelled")
    )
    assert why == "Taken out of the sequence"
    rewritten = await eventually(
        lambda: message(c, "step:1"),
        lambda m: m is not None and m.status == "draft" and m.channel == "linkedin",
    )
    assert rewritten is not None
    asked = await one_open(c, "message")
    assert asked.message_id == rewritten.id
    assert sent_to("maya@") == 1


async def test_a_reply_that_cant_be_read_after_a_hand_off_is_left_to_you(
    session: AsyncSession, flow: Flow, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the conversation handed off there's nobody to ask, so a reading that keeps
    failing is tried a few times, then Parley stops and says so in the search's thread."""
    calls: list[str] = []

    async def counted(
        llm: AgentLLM,
        *,
        role: str,
        candidate: str,
        thread: list[dict[str, str]],
        reply: str,
        rules: list[str],
    ) -> tuple[Reading, Usage]:
        calls.append(reply)
        return await classify(
            llm, role=role, candidate=candidate, thread=thread, reply=reply, rules=rules
        )

    monkeypatch.setattr("app.agents.work.classify", counted)
    setup, c = await contacted(session, flow, make_user)
    await reply(session, setup, c, "Sounds good, I'm interested. When can we talk")
    await one_open(c, "handoff")
    got = await reply(session, setup, c, "simulate an error. Where is the role based?")
    line = await eventually(
        lambda: fetch(select(Turn).where(Turn.body.contains("couldn't read"))),
        lambda t: t is not None,
        seconds=90,
    )
    assert line is not None
    assert line.body == (
        "Parley couldn't read Maya Okafor's latest reply, so it hasn't acted on it. "
        "Please read it yourself."
    )
    await flow.skip(AFTER_FAILURE * 3)
    await flow.settle(wf(c))
    tries = [r for r in calls if r.startswith("simulate an error")]
    assert len(tries) == replies.READ_ATTEMPTS
    async with get_sessionmaker()() as s:
        user = await s.get(User, setup.user.id)
        assert user is not None
        card = await reply_card.load(s, user, Ref("message", str(got.id)))
    assert card.state == "open"
    await waiting_on(c, "wait_you")


async def test_a_waiting_follow_up_taken_out_of_the_sequence_stops_waiting_for_you(
    session: AsyncSession, flow: Flow, make_user: MakeUser, client: AsyncClient
) -> None:
    """Send now drafts the follow-up and, under Review everything, it waits for approval. Taking
    it out of the sequence cancels it, and the person's next step no longer waits for you."""
    later = Step(day=30, channel="email", label="Follow-up")
    setup = await outreach.ready(
        session, make_user, autonomy="everything", sequence=[outreach.SEQUENCE[0], later]
    )
    sign_in(client, setup.user)
    c = await approved(session, flow, setup)
    await one_open(c, "message")
    intro = await message(c, "step:0")
    assert intro is not None
    await approve_draft(session, setup.user, intro)
    await waiting_on(c, "send")
    await flow.skip(GRACE)
    await eventually(lambda: status_of(c, "step:0"), lambda s: s == "sent")
    await waiting_on(c, "wait_reply")
    await press(client, "send_now", person_key(c))
    await one_open(c, "message")
    await waiting_on(c, "wait_you")

    search = await session.get(Search, setup.search.id)
    assert search is not None
    await searches.set_rules(session, search, {"sequence": [outreach.SEQUENCE[0]]}, actor="you")
    await flow.send(session)
    await eventually(lambda: status_of(c, "step:1"), lambda s: s == "cancelled")
    await eventually(lambda: next_step(c), lambda s: s is not None and s["kind"] != "wait_you")
    assert sent_to("maya@") == 1
