"""`GET /api/cards` and `POST /api/act` for the plan, file and proposal cards."""

import asyncio
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions
from app.agents import credits
from app.agents.roles import PLANNER
from app.agents.runtime import RunInputs
from app.demo import PAYMENTS_JD, payments_brief
from app.shapes import QuietHours, SearchRules, Section, Verdict
from app.signals import RecordingClient
from app.status import clock_label
from app.tables import Activity, Decision, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import at_once, run_tool, sign_in


async def payments_search(session: AsyncSession, user: User, status: str = "draft") -> Search:
    search = Search(user_id=user.id, title="Payments", brief=payments_brief(), status=status)
    session.add(search)
    await session.commit()
    return search


async def act(client: AsyncClient, verb: str, ref: str, **args: object) -> tuple[int, Any]:
    r = await client.post("/api/act", json={"verb": verb, "ref": ref, "args": args})
    return r.status_code, r.json()


async def test_plan_card_shows_the_brief(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["type"] == "plan"
    assert card["key"] == key
    assert card["ref"] == f"search:{search.id}"
    assert card["title"] == "Payments"
    assert card["status"] == "draft"
    assert card["brief"]["line"] == {
        "value": 80,
        "by": "you",
        "at": card["brief"]["line"]["at"],
    }
    assert card["missing"] == []
    assert card["can_start"] is True
    assert card["rules"]["autonomy"] is None
    assert card["effective"]["autonomy"] == "intros"


async def test_editing_sections_on_the_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"

    status, card = await act(client, "edit_section", key, section="line", value=85)
    assert status == 200, card
    assert card["brief"]["line"]["value"] == 85
    assert card["brief"]["line"]["by"] == "you"

    role = {**card["brief"]["role"]["value"], "salary": "$180k"}
    status, card = await act(client, "edit_section", key, section="role", value=role)
    assert card["brief"]["role"]["value"]["salary"] == "$180k"
    assert card["brief"]["role"]["by"] == "you"

    rubric = [{"line": "Payments", "detail": "", "weight": 60}, {"line": "Go", "weight": 40}]
    status, card = await act(client, "edit_section", key, section="rubric", value=rubric)
    assert status == 200
    assert [r["weight"] for r in card["brief"]["rubric"]["value"]] == [60, 40]

    logged = (await session.scalars(select(Activity).where(Activity.verb == "brief.changed"))).all()
    assert [r.data["section"] for r in logged] == ["line", "role", "rubric"]
    assert all(r.actor == "you" and r.search_id == search.id for r in logged)
    # The fit line and the rubric are what fits are scored against, but a draft has no
    # workflow to tell (a running search's is told, `test_chat_requests`).
    assert sent.sent == []


async def test_renaming_the_role_renames_the_search_until_it_has_its_own_name(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(
        user_id=user.id, title="Senior Backend Engineer, Payments", brief=payments_brief()
    )
    named = Search(user_id=user.id, title="Payments hire", brief=payments_brief())
    session.add_all([search, named])
    await session.commit()

    async def rename(s: Search, title: str) -> str:
        key = f"plan:search:{s.id}"
        [card] = (await client.get("/api/cards", params={"ref": key})).json()
        role = {**card["brief"]["role"]["value"], "title": title}
        status, card = await act(client, "edit_section", key, section="role", value=role)
        assert status == 200, card
        return str((await client.get(f"/api/searches/{s.id}")).json()["title"])

    assert await rename(search, "Staff Backend Engineer, Payments") == (
        "Staff Backend Engineer, Payments"
    )
    assert await rename(search, "Principal Backend Engineer") == "Principal Backend Engineer"
    assert await rename(named, "Staff Backend Engineer, Payments") == "Payments hire"


async def test_a_new_description_renames_a_search_named_after_its_role(
    make_user: MakeUser, session: AsyncSession
) -> None:
    """Reading another description goes through the same rule as an edit on the card."""
    user = await make_user()
    search = Search(
        user_id=user.id, title="Senior Backend Engineer, Payments", brief=payments_brief()
    )
    session.add(search)
    await session.commit()
    _, result, failed = await run_tool(
        session,
        user,
        search,
        "write_brief",
        {"notes": ""},
        role=PLANNER,
        inputs=RunInputs(text="Staff Data Engineer\n\nWe need someone to own our pipelines."),
    )
    assert not failed, result
    await session.commit()
    assert search.brief.role.value.title != "Senior Backend Engineer, Payments"
    assert search.title == search.brief.role.value.title


async def test_raising_the_fit_line_withdraws_the_asks_below_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """People asked about at the old line who fall below the new one drop out of Needs you.
    Someone already approved stays approved, and lowering the line withdraws nothing."""
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    near = [*outreach.VERDICTS[:3], Verdict(line="Location fit", result="missed", evidence="")]
    maya = await outreach.candidate(session, setup, stage="new")
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="new", verdicts=near)
    leah = await outreach.candidate(session, setup, name="Leah Park", verdicts=near)
    for c in (maya, dan):
        await candidates.propose(
            session, setup.user, setup.search, c, await outreach.person_of(session, c)
        )
    await session.commit()
    assert (dan.fit, leah.fit) == (85, 85)
    key = f"plan:search:{setup.search.id}"

    status, card = await act(client, "edit_section", key, section="line", value=70)
    assert status == 200, card
    asked = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    assert {d.candidate_id for d in asked} == {maya.id, dan.id}

    status, card = await act(client, "edit_section", key, section="line", value=90)
    assert status == 200, card
    asked = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    assert [d.candidate_id for d in asked] == [maya.id]
    withdrawn = await session.scalar(select(Decision).where(Decision.candidate_id == dan.id))
    assert withdrawn is not None
    assert withdrawn.status == "withdrawn"
    await session.refresh(leah)
    assert leah.stage == "approved"
    assert (await client.get("/api/needs/count")).json()["total"] == 1


async def test_rereading_the_description_with_a_higher_line_withdraws_the_asks_below_it(
    make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """The fit line Parley set came from the description. Reading a description that sets it
    higher rescores and withdraws the asks below it, as an edit on the card does."""
    setup = await outreach.ready(session, make_user)
    now = datetime.now(UTC)
    current = setup.search.brief
    brief = current.model_copy(
        update={
            "line": Section[int](value=50, by="parley", at=now),
            "rubric": current.rubric.model_copy(update={"by": "you"}),
        }
    )
    setup.search.brief = brief
    far = [
        *outreach.VERDICTS[:1],
        Verdict(line="Go or Java in production", result="missed", evidence=""),
        *outreach.VERDICTS[2:3],
        Verdict(line="Location fit", result="missed", evidence=""),
    ]
    maya = await outreach.candidate(session, setup, stage="new")
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="new", verdicts=far)
    for c in (maya, dan):
        await candidates.propose(
            session, setup.user, setup.search, c, await outreach.person_of(session, c)
        )
    await session.commit()
    assert dan.fit == 60
    sent.sent.clear()

    _, result, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "write_brief",
        {"notes": ""},
        role=PLANNER,
        inputs=RunInputs(text=PAYMENTS_JD),
    )
    assert not failed, result
    await session.commit()
    assert setup.search.brief.line.value == 80
    asked = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    assert [d.candidate_id for d in asked] == [maya.id]


async def test_bad_edits_are_refused_with_a_reason(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    cases: list[tuple[dict[str, object], str]] = [
        ({"section": "line", "value": 140}, "bad_args"),
        ({"section": "line", "value": "high"}, "bad_args"),
        # JSON true is a bool, not the fit line 1.
        ({"section": "line", "value": True}, "bad_args"),
        ({"section": "source", "value": {}}, "bad_args"),
        ({"section": "rubric", "value": [{"line": "", "weight": 10}]}, "bad_args"),
        ({"section": "role", "value": {"title": "x", "colour": "red"}}, "bad_args"),
        ({"section": "line"}, "bad_args"),
    ]
    for args, code in cases:
        status, body = await act(client, "edit_section", key, **args)
        assert (status, body["detail"]["code"]) == (422, code), args
        assert body["detail"]["message"]
    status, body = await act(client, "explode", key)
    assert (status, body["detail"]["code"]) == (422, "unknown_action")
    status, body = await act(client, "start", "plan")
    assert (status, body["detail"]["code"]) == (422, "bad_ref")
    status, body = await act(client, "approve", f"draft:message:{search.id}")
    assert status == 404


async def test_oversized_sections_are_refused_and_the_title_is_kept(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """The role title becomes the search's title, and the whole brief goes into every model
    call for the search, so each section has a size limit."""
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    line = {"line": "Payments", "weight": 100}
    cases: list[dict[str, object]] = [
        {"section": "role", "value": {"title": "x" * 201}},
        {"section": "role", "value": {"title": "Staff Engineer", "salary": "x" * 201}},
        {"section": "objective", "value": "x" * 4001},
        {"section": "criteria", "value": {"must": ["x" * 201]}},
        {"section": "criteria", "value": {"titles": ["Engineer"] * 51}},
        {"section": "rubric", "value": [{**line, "line": "x" * 201}]},
        {"section": "rubric", "value": [{**line, "detail": "x" * 1001}]},
        {"section": "rubric", "value": [{**line, "weight": 5}] * 21},
    ]
    for args in cases:
        status, body = await act(client, "edit_section", key, **args)
        assert (status, body["detail"]["code"]) == (422, "bad_args"), args
        assert body["detail"]["message"].startswith(f"{args['section']}"), body
    await session.refresh(search)
    assert search.title == "Payments"
    assert search.brief.role.value == payments_brief().role.value
    assert search.brief.objective.value == payments_brief().objective.value
    status, _ = await act(client, "edit_section", key, section="role", value={"title": "x" * 200})
    assert status == 200
    await session.refresh(search)
    assert search.brief.role.value.title == "x" * 200


async def test_start_needs_a_title_and_a_rubric(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    created = (await client.post("/api/searches", json={"title": "Empty"})).json()
    key = f"plan:search:{created['id']}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["can_start"] is False
    assert card["missing"] == ["Add the job title.", "Add at least one rubric line."]

    status, body = await act(client, "start", key)
    assert status == 409
    assert body["detail"]["code"] == "action_refused"
    assert body["detail"]["message"].startswith("Before starting: Add the job title.")

    await act(client, "edit_section", key, section="role", value={"title": "Designer"})
    await act(
        client, "edit_section", key, section="rubric", value=[{"line": "Craft", "weight": 100}]
    )
    status, card = await act(client, "start", key)
    assert status == 200
    assert card["status"] == "running"
    assert card["can_start"] is False
    status, body = await act(client, "start", key)
    assert status == 409
    assert body["detail"]["message"] == "This search is already running."

    search = await session.get(Search, uuid.UUID(created["id"]))
    assert search is not None
    assert search.started_at is not None
    started = await session.scalar(select(Activity).where(Activity.verb == "search.started"))
    assert started is not None
    assert started.actor == "you"


async def test_a_closed_plan_cant_change(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(
        user_id=user.id,
        title="Payments",
        brief=payments_brief(),
        status="closed",
        closed_reason="filled",
    )
    session.add(search)
    await session.commit()
    key = f"plan:search:{search.id}"
    status, body = await act(client, "edit_section", key, section="line", value=70)
    assert status == 409
    status, body = await act(client, "start", key)
    assert status == 409
    assert "closed" in body["detail"]["message"]


async def test_setting_a_searchs_rules_on_the_plan_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    status, card = await act(client, "set_rules", key, autonomy="autopilot", target=5)
    assert status == 200, card
    assert card["rules"]["autonomy"] == "autopilot"
    assert card["effective"]["target"] == 5
    status, body = await act(client, "set_rules", key, quiet_hours={"from": "20:00"})
    assert status == 422
    assert body["detail"]["code"] == "bad_args"


async def test_a_plan_edit_opened_before_another_tab_saved_is_refused_with_the_latest(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    [opened] = (await client.get("/api/cards", params={"ref": key})).json()
    seen = opened["brief"]["guidance"]["at"]

    status, card = await act(
        client,
        "edit_section",
        key,
        section="guidance",
        value=["Never mention the salary range."],
        at=seen,
    )
    assert status == 200, card
    status, body = await act(
        client,
        "edit_section",
        key,
        section="guidance",
        value=["Always lead with the team."],
        at=seen,
    )
    assert status == 409
    assert body["detail"] == {
        "code": "changed",
        "message": "This part of the plan changed after you opened it. Here's the latest.",
    }
    both = ["Never mention the salary range.", "Always lead with the team."]
    latest = card["brief"]["guidance"]["at"]
    status, card = await act(client, "edit_section", key, section="guidance", value=both, at=latest)
    assert status == 200, card
    assert card["brief"]["guidance"]["value"] == both

    seen_autonomy = card["effective"]["autonomy"]
    status, card = await act(
        client, "set_rules", key, autonomy="autopilot", was={"autonomy": seen_autonomy}
    )
    assert status == 200, card
    status, body = await act(
        client, "set_rules", key, autonomy="everything", was={"autonomy": seen_autonomy}
    )
    assert status == 409
    assert body["detail"]["code"] == "changed"
    status, card = await act(
        client, "set_rules", key, autonomy="everything", was={"autonomy": "autopilot"}
    )
    assert status == 200, card
    assert card["rules"]["autonomy"] == "everything"


async def test_proposal_cards_accept_and_dismiss(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="running")

    def proposal(key: str, change: dict[str, object]) -> Decision:
        return Decision(
            user_id=user.id,
            search_id=search.id,
            kind="proposal",
            payload={"change": change, "why": "You skipped 9 of 12 agency profiles"},
            workflow_id=f"user:{user.id}:day",
            key=key,
        )

    accept, dismiss = proposal("a", {"line": 85, "autonomy": "autopilot"}), proposal("b", {})
    session.add_all([accept, dismiss])
    await session.commit()
    key = f"proposal:decision:{accept.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["why"] == "You skipped 9 of 12 agency profiles"
    assert card["can_accept"] is True
    status, card = await act(client, "accept", key)
    assert status == 200, card
    assert (card["status"], card["accepted"], card["can_accept"]) == ("resolved", True, False)
    await session.refresh(search)
    assert search.brief.line.value == 85
    assert search.rules == SearchRules(autonomy="autopilot")
    assert [s.name for s in sent.sent if s.workflow_id == f"user:{user.id}:day"] == ["decided"]
    status, _ = await act(client, "accept", key)
    assert status == 409
    status, card = await act(client, "dismiss", f"proposal:decision:{dismiss.id}")
    assert (card["status"], card["accepted"]) == ("resolved", False)


async def test_a_proposal_accepted_twice_at_once_is_applied_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="running")
    suggestion = Decision(
        user_id=user.id,
        search_id=search.id,
        kind="proposal",
        payload={"change": {"line": 85}, "why": "Most people above 85 were approved"},
        workflow_id=f"user:{user.id}:day",
        key="a",
    )
    session.add(suggestion)
    await session.commit()
    key = f"proposal:decision:{suggestion.id}"

    both = await asyncio.gather(act(client, "accept", key), act(client, "accept", key))

    assert sorted(status for status, _ in both) == [200, 409]
    accepted = (
        await session.scalars(select(Activity).where(Activity.verb == "proposal.accepted"))
    ).all()
    assert len(accepted) == 1
    changed = await session.scalars(select(Activity).where(Activity.verb == "brief.changed"))
    assert len(changed.all()) == 1


@pytest.mark.parametrize(
    ("first", "second"), [("dismiss", "dismiss"), ("accept", "dismiss"), ("dismiss", "accept")]
)
async def test_a_proposal_answered_twice_at_once_is_answered_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, first: str, second: str
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="running")
    suggestion = Decision(
        user_id=user.id,
        search_id=search.id,
        kind="proposal",
        payload={"change": {"line": 85}, "why": "Most people above 85 were approved"},
        workflow_id=f"user:{user.id}:day",
        key="a",
    )
    session.add(suggestion)
    await session.commit()
    key = f"proposal:decision:{suggestion.id}"

    rs = await at_once(
        select(Decision.id).where(Decision.id == suggestion.id).with_for_update(),
        client.post("/api/act", json={"verb": first, "ref": key}),
        client.post("/api/act", json={"verb": second, "ref": key}),
    )

    assert [r.status_code for r in rs] == [200, 409], [r.text for r in rs]
    assert rs[1].json()["detail"]["message"] == "This suggestion has already been answered."
    verbs = (
        await session.scalars(select(Activity.verb).where(Activity.search_id == search.id))
    ).all()
    assert [v for v in verbs if v.startswith("proposal.")] == [
        "proposal.accepted" if first == "accept" else "proposal.dismissed"
    ]
    await session.refresh(suggestion)
    assert suggestion.answer == {"accept": first == "accept"}


async def test_approving_a_discarded_message_says_it_was_discarded(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="cancelled")
    status, body = await act(client, "approve", f"draft:message:{m.id}")
    assert status == 409
    assert body["detail"]["message"] == "This message was discarded, so it can't be approved."


async def test_an_intro_approved_in_quiet_hours_shows_when_they_end(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """The card says when it goes from the moment it's approved, not only once the send check
    has run and held it."""
    quiet, ends = outreach.quiet_now()
    setup = await outreach.ready(session, make_user, quiet_hours=quiet)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c)
    status, body = await act(client, "approve", f"draft:message:{m.id}")
    assert status == 200, body
    await session.refresh(m)
    assert m.due_at == ends
    # The person sheet says the same before their workflow looks again.
    await session.refresh(c)
    assert c.next_step is not None
    assert (c.next_step.kind, c.next_step.at) == ("send", ends)
    assert (body["held"], body["due_at"]) == (
        "quiet_hours",
        ends.isoformat().replace("+00:00", "Z"),
    )
    # The card shows the send check's own words, so the two can't drift apart.
    assert body["held_reason"] == (
        f"It's within your quiet hours, so this goes at {clock_label(ends, 'UTC')}."
    )


async def test_an_approved_intro_held_by_a_pause_says_whose_pause_it_is(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    key = f"draft:message:{m.id}"

    c.paused_at = datetime.now(UTC)
    await session.commit()
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert (card["held"], card["held_reason"]) == ("paused", "You paused Maya.")

    setup.search.status = "paused"
    c.paused_at = None
    await session.commit()
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert (card["held"], card["held_reason"]) == ("paused", "This search is paused.")


async def test_an_intro_held_by_the_daily_limit_goes_when_quiet_hours_end_the_next_morning(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Midnight falls inside overnight quiet hours, so the day's limit holds the intro until
    they end, and the card says that time."""
    toronto = ZoneInfo("America/Toronto")
    quiet = QuietHours(**{"from": "19:00", "to": "08:00", "tz": "America/Toronto"})
    setup = await outreach.ready(session, make_user, daily_limit=1, quiet_hours=quiet)
    sign_in(client, setup.user)
    earlier = await outreach.candidate(session, setup, name="Dan Ray")
    await outreach.message(
        session, setup, earlier, status="sent", sent_at=datetime.now(UTC), thread_id="t-1"
    )
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c)
    status, body = await act(client, "approve", f"draft:message:{m.id}")
    assert status == 200, body
    tomorrow = datetime.now(toronto).date() + timedelta(days=1)
    morning = datetime.combine(tomorrow, time(8), tzinfo=toronto).astimezone(UTC)
    await session.refresh(m)
    assert m.due_at == morning
    assert (body["held"], body["due_at"]) == (
        "daily_limit",
        morning.isoformat().replace("+00:00", "Z"),
    )
    assert body["held_reason"] == "You've reached today's limit of 1 email, so this goes tomorrow."


async def test_a_suggestion_overtaken_by_a_newer_change_is_withdrawn(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="running")
    raise_credits = await credits.ask_to_raise(session, user, search)
    line, rubric, autonomy = (
        Decision(
            user_id=user.id,
            search_id=search.id,
            kind="proposal",
            payload={"change": change, "why": "A suggestion"},
            workflow_id=f"search:{search.id}",
            key=key,
        )
        for key, change in (
            ("line", {"line": 85}),
            ("line again", {"line": 75, "autonomy": "intros"}),
            ("autonomy", {"autonomy": "everything"}),
        )
    )
    session.add_all([line, rubric, autonomy])
    await session.commit()
    plan = f"plan:search:{search.id}"

    status, _ = await act(client, "set_rules", plan, credits=5000)
    assert status == 200
    status, body = await act(client, "accept", f"proposal:decision:{raise_credits.id}")
    assert status == 409
    assert body["detail"]["message"] == "This suggestion has already been answered."
    await session.refresh(search)
    assert search.rules.credits == 5000
    [card] = (
        await client.get("/api/cards", params={"ref": f"proposal:decision:{raise_credits.id}"})
    ).json()
    assert (card["status"], card["can_accept"]) == ("withdrawn", False)

    # Accepting one suggestion withdraws the others that change the same thing.
    status, _ = await act(client, "accept", f"proposal:decision:{line.id}")
    assert status == 200
    for d in (line, rubric, autonomy):
        await session.refresh(d)
    assert (line.status, rubric.status, autonomy.status) == ("resolved", "withdrawn", "open")
    await session.refresh(search)
    assert search.brief.line.value == 85
    assert (await client.get("/api/needs/count")).json()["total"] == 1


async def test_unavailable_cards_come_back_in_order(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    keys = [
        f"stats:search:{uuid.uuid4()}",
        f"plan:search:{uuid.uuid4()}",
        f"plan:search:{search.id}",
        "plan:search:not-a-uuid",
        "plan:user:x",
        "file:file:" + "a" * 32,
        "proposal:decision:" + str(uuid.uuid4()),
        "mystery:search:1",
    ]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["key"] for c in cards] == keys
    assert [(c["type"], c.get("reason")) for c in cards] == [
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("plan", None),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "unsupported"),
    ]
    assert cards[0]["card_type"] == "stats"
    assert cards[-1]["message"] == "Parley doesn't know this card."

    r = await client.get("/api/cards", params={"ref": "plan"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "bad_ref"
    assert (await client.get("/api/cards")).status_code == 422


async def test_another_recruiters_cards_are_unavailable(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    a = await make_user(email="a@example.com")
    search = await payments_search(session, a)
    suggestion = Decision(
        user_id=a.id,
        search_id=search.id,
        kind="proposal",
        payload={"change": {"line": 1}},
        workflow_id="x",
        key="y",
    )
    session.add(suggestion)
    await session.commit()
    sign_in(client, await make_user(email="b@example.com"))
    keys = [f"plan:search:{search.id}", f"proposal:decision:{suggestion.id}"]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["reason"] for c in cards] == ["not_found", "not_found"]
    attempts: list[tuple[str, str, dict[str, object]]] = [
        ("edit_section", keys[0], {"section": "line", "value": 1}),
        ("set_rules", keys[0], {"autonomy": "autopilot"}),
        ("start", keys[0], {}),
        ("accept", keys[1], {}),
        ("dismiss", keys[1], {}),
    ]
    for verb, key, args in attempts:
        status, _ = await act(client, verb, key, **args)
        assert status == 404, verb
    await session.refresh(search)
    assert search.status == "draft"
