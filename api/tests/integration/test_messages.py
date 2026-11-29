"""`POST /api/messages` (streamed replies) and `GET /api/messages` (thread pages)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.runtime import (
    LLMError,
    LLMTurn,
    StreamItem,
    Structured,
    ToolResults,
    daily_tokens,
)
from app.demo import PAYMENTS_JD
from app.shapes import Brief, Origin, Rules, dump
from app.tables import Candidate, Log, Message, Search
from tests.conftest import MakeUser, UseLLM
from tests.helpers import send, sign_in, text_of

FIXTURES = Path(__file__).parents[1] / "fixtures"


async def new_search(client: AsyncClient) -> str:
    r = await client.post("/api/searches", json={})
    return str(r.json()["id"])


async def test_a_pasted_description_gets_a_plan(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)

    r, events = await send(client, PAYMENTS_JD, search_id=search_id)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    names = [e.event for e in events]
    assert names[0] == "message" and names[-1] == "done"
    assert "status" in names and "error" not in names
    reply_id = events[0].data["id"]
    assert events[0].data["speaker"] == "planner"
    assert events[-1].data == {"id": reply_id}
    [card] = [e.data for e in events if e.event == "card"]
    assert card == {
        "type": "plan",
        "ref": f"search:{search_id}",
        "key": f"plan:search:{search_id}",
    }
    assert "Here's a plan for Senior Backend Engineer, Payments." in text_of(events)

    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    assert search.title == "Senior Backend Engineer, Payments"
    brief = Brief.model_validate(search.brief)
    assert brief.role.by == "planner" and brief.role.value.company == "Northwind"
    assert brief.source.value.text == PAYMENTS_JD
    assert brief.rubric.value and sum(r.weight for r in brief.rubric.value) == 100
    # Brief parsing is its own structured-output request at high effort.
    assert llm.structured_calls == [("brief", "high")]

    page = (await client.get("/api/messages", params={"search": search_id})).json()
    speakers = [(m["speaker"], m["cards"]) for m in page["messages"]]
    assert speakers == [
        ("user", []),
        ("planner", [{"type": "plan", "ref": f"search:{search_id}"}]),
    ]
    assert page["messages"][1]["id"] == reply_id
    assert page["messages"][1]["body"] == text_of(events).strip()
    assert page["before"] is None

    steps = (
        await session.scalars(select(Log).where(Log.verb == "run.step").order_by(Log.created_at))
    ).all()
    assert [s.data["tools"][0]["name"] if s.data["tools"] else None for s in steps] == [
        "write_brief",
        "show_plan",
        None,
    ]
    assert len({s.run_id for s in steps}) == 1
    assert all(s.subject == f"search:{search_id}" for s in steps)
    verbs = set(await session.scalars(select(Log.verb)))
    assert {"brief.drafted", "run.finished"} <= verbs


async def test_changing_a_section_and_starting_in_chat(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    await send(client, PAYMENTS_JD, search_id=search_id)

    _, events = await send(client, "Raise the bar to 85.", search_id=search_id)
    assert "I updated the line section" in text_of(events)
    assert [e.data["type"] for e in events if e.event == "card"] == ["plan"]
    _, events = await send(client, "Change the salary to $180k to $200k CAD", search_id=search_id)
    _, events = await send(client, "Add Kafka as a must-have", search_id=search_id)

    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    brief = Brief.model_validate(search.brief)
    assert brief.line.value == 85 and brief.line.by == "planner"
    assert brief.role.value.salary == "$180k to $200k CAD"
    assert "Kafka" in brief.criteria.value.must

    _, events = await send(client, "Looks good, start it.", search_id=search_id)
    assert "Started." in text_of(events)
    await session.refresh(search)
    assert search.status == "live" and search.next_source_at is not None


async def test_the_planner_keeps_a_section_the_recruiter_set(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    r = await client.post(
        "/api/act",
        json={
            "verb": "edit_section",
            "ref": f"plan:search:{search_id}",
            "args": {"section": "line", "value": 70},
        },
    )
    assert r.status_code == 200, r.text
    _, events = await send(client, PAYMENTS_JD, search_id=search_id)
    assert "I kept your line as you set it." in text_of(events)
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    line = Brief.model_validate(search.brief).line
    assert (line.value, line.by) == (70, "user")


async def test_a_description_on_today_creates_a_search(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    _, events = await send(client, PAYMENTS_JD)
    [card] = [e.data for e in events if e.event == "card"]
    [search] = (await session.scalars(select(Search))).all()
    assert card["ref"] == f"search:{search.id}"
    assert search.status == "draft"

    today = (await client.get("/api/messages", params={"today": 1})).json()["messages"]
    assert [m["speaker"] for m in today] == ["user", "planner"]
    assert all(m["search_id"] is None for m in today)
    # The search's own thread opens on the same plan card, so it isn't empty when opened.
    thread = (await client.get("/api/messages", params={"search": str(search.id)})).json()[
        "messages"
    ]
    assert [m["speaker"] for m in thread] == ["planner"]
    assert thread[0]["cards"] == [{"type": "plan", "ref": f"search:{search.id}"}]
    assert "from the description you pasted on Today" in thread[0]["body"]


async def test_an_attached_file_is_read_and_shown(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    data = (FIXTURES / "job-description.pdf").read_bytes()
    up = await client.post(
        "/api/files", files={"file": ("job-description.pdf", data, "application/pdf")}
    )
    assert up.status_code == 201, up.text
    key = up.json()["key"]

    r, events = await send(client, "Here's the role.", search_id=search_id, files=[key])
    assert r.status_code == 200
    assert [e.data["type"] for e in events if e.event == "card"] == ["plan"]
    page = (await client.get("/api/messages", params={"search": search_id})).json()["messages"]
    assert page[0]["cards"] == [{"type": "file", "ref": f"file:{key}"}]
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    brief = Brief.model_validate(search.brief)
    assert brief.source.value.kind == "file" and brief.source.value.file == key
    assert "ledger and payouts" in brief.source.value.text
    assert brief.role.value.salary.startswith("$170k")
    assert search.title == "Senior Backend Engineer, Payments"
    # The model saw the file's text in the recruiter's message.
    first = llm.seen_history[0][-1]
    assert 'Attached file "job-description.pdf"' in getattr(first, "text", "")


async def test_a_failed_run_becomes_a_notice_with_try_again(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate an error please", search_id=search_id)
    names = [e.event for e in events]
    assert names == ["message", "card", "error", "done"]
    notice_key = events[1].data["key"]
    assert notice_key.startswith("notice:log:")
    assert events[2].data["notice"] == notice_key

    [card] = (await client.get("/api/cards", params={"ref": notice_key})).json()
    assert card["level"] == "error"
    assert card["fix"] == {"verb": "retry", "label": "Try again"}
    assert card["resolved"] is False
    messages = (await client.get("/api/messages", params={"search": search_id})).json()["messages"]
    assert card["message_id"] == messages[0]["id"]
    assert messages[1]["cards"] == [{"type": "notice", "ref": events[1].data["ref"]}]
    # The search counts it as waiting on the recruiter until it's resolved.
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 1
    r = await client.post("/api/act", json={"verb": "retry", "ref": notice_key})
    assert r.json()["resolved"] is True
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 0


async def test_a_long_run_stops_at_the_budget(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate a long run", search_id=search_id)
    [card] = [e for e in events if e.event == "card"]
    [notice] = (await client.get("/api/cards", params={"ref": card.data["key"]})).json()
    assert notice["level"] == "warning" and notice["fix"] is None
    assert "more work than one reply allows" in notice["text"]
    finished = await session.scalar(select(Log).where(Log.verb == "run.finished"))
    assert finished is not None and finished.data["status"] == "over_budget"


async def test_the_daily_allowance_pauses_agent_work(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate the daily limit", search_id=search_id)
    assert "used up today's allowance" in text_of(events)
    [card] = [e for e in events if e.event == "card"]
    [notice] = (await client.get("/api/cards", params={"ref": card.data["key"]})).json()
    assert "today's allowance for this search" in notice["text"]

    calls = llm.calls
    _, events = await send(client, "What's next?", search_id=search_id)
    assert [e.event for e in events] == ["message", "card", "error", "done"]
    assert llm.calls == calls  # no model call once the allowance is spent

    # Another search, and the Today conversation, have their own allowance.
    other = await new_search(client)
    _, events = await send(client, "Hello", search_id=other)
    assert "error" not in [e.event for e in events]


async def test_the_second_turn_reads_the_cached_prefix(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    await send(client, "Hello", search_id=search_id)
    await send(client, "Hello again", search_id=search_id)
    steps = (
        await session.scalars(select(Log).where(Log.verb == "run.step").order_by(Log.created_at))
    ).all()
    assert steps[0].data["usage"]["cache_read_input_tokens"] == 0
    assert steps[1].data["usage"]["cache_read_input_tokens"] > 0
    # Tools and the role prompt come first and carry the cache breakpoints.
    system = llm.seen_system[1]
    assert system[0].cache and system[0].text.startswith("# Who you are")
    assert system[1].cache and "# This conversation" in system[1].text


async def test_scripted_turns_and_the_thread_history(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM
) -> None:
    fake = use_llm(FakeLLM([text_turn("First answer."), text_turn("Second answer.")]))
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "One", search_id=search_id)
    assert text_of(events) == "First answer."
    _, events = await send(client, "Two", search_id=search_id)
    history = fake.seen_history[1]
    assert [type(m).__name__ for m in history] == ["UserText", "AssistantTurn", "UserText"]
    assert getattr(history[-1], "text", "") == "Two"
    assert fake.seen_effort == ["medium", "medium"]


async def test_an_unexpected_failure_still_ends_the_stream(
    client: AsyncClient,
    make_user: MakeUser,
    llm: FakeLLM,
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fail after the reply row is committed but outside run_agent, which catches its own
    # failures: this is the path reply()'s last-resort handler and _save_failure cover.
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr("app.agents.reply.thread_history", broken)
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "Hi", search_id=search_id)
    assert [e.event for e in events] == ["message", "card", "error", "done"]
    reply_id = events[0].data["id"]
    card = events[1].data
    assert card["type"] == "notice" and card["key"].startswith("notice:log:")
    assert events[2].data == {
        "text": "Parley couldn't finish this reply. Your message is saved, so you can try again.",
        "notice": card["key"],
    }
    assert events[3].data == {"id": reply_id}
    assert llm.calls == 0

    messages = (await client.get("/api/messages", params={"search": search_id})).json()["messages"]
    assert [m["speaker"] for m in messages] == ["user", "planner"]
    assert messages[1]["id"] == reply_id
    assert messages[1]["cards"] == [{"type": "notice", "ref": card["ref"]}]
    [stored] = (await client.get("/api/cards", params={"ref": card["key"]})).json()
    assert stored["level"] == "error" and stored["fix"]["verb"] == "retry"
    assert stored["message_id"] == messages[0]["id"]
    row = await session.scalar(select(Log).where(Log.verb == "notice.raised"))
    assert row is not None and row.data["error"] == "RuntimeError: boom"


async def test_brief_parsing_counts_against_the_run_and_the_day(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search_id = await new_search(client)
    await send(client, PAYMENTS_JD, search_id=search_id)

    [parsed] = (await session.scalars(select(Log).where(Log.verb == "run.structured"))).all()
    assert parsed.data["task"] == "brief" and parsed.data["tokens"] > 0
    assert parsed.subject == f"search:{search_id}"
    steps = (await session.scalars(select(Log).where(Log.verb == "run.step"))).all()
    finished = await session.scalar(select(Log).where(Log.verb == "run.finished"))
    assert finished is not None
    step_tokens = sum(s.data["tokens"] for s in steps)
    assert finished.data["tokens"] == step_tokens + parsed.data["tokens"]
    search = await session.get(Search, uuid.UUID(search_id))
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    assert await daily_tokens(session, user, search, tz) == finished.data["tokens"]


async def test_brief_parsing_is_counted_on_today_against_the_new_search(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await send(client, PAYMENTS_JD)
    [search] = (await session.scalars(select(Search))).all()
    parsed = await session.scalar(select(Log).where(Log.verb == "run.structured"))
    assert parsed is not None and parsed.subject == f"search:{search.id}"


class Paused(FakeLLM):
    """A scripted run that waits before its second turn until the test lets it go."""

    def __init__(self, script: list[LLMTurn]) -> None:
        super().__init__(script)
        self.waiting = asyncio.Event()
        self.go = asyncio.Event()

    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamItem]:
        if self.calls == 1:
            self.waiting.set()
            await self.go.wait()
        async for item in super().stream(**kwargs):
            yield item


async def test_a_card_edit_during_a_run_survives_the_run(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    fake = Paused(
        [
            tool_turn(
                "set_brief_section",
                {"section": "objective", "value_json": json.dumps("Hire a payments lead.")},
            ),
            tool_turn("set_brief_section", {"section": "line", "value_json": "90"}),
            text_turn("Done."),
        ]
    )
    use_llm(fake)
    sign_in(client, await make_user())
    search_id = await new_search(client)
    sending = asyncio.create_task(send(client, "Tighten the plan.", search_id=search_id))
    await asyncio.wait_for(fake.waiting.wait(), timeout=10)

    # While the run is between turns, the recruiter saves the bar on the card. The first
    # turn's lock was released when its step committed, so this doesn't wait for the run.
    r = await asyncio.wait_for(
        client.post(
            "/api/act",
            json={
                "verb": "edit_section",
                "ref": f"plan:search:{search_id}",
                "args": {"section": "line", "value": 70},
            },
        ),
        timeout=10,
    )
    assert r.status_code == 200, r.text
    assert r.json()["brief"]["objective"]["value"] == "Hire a payments lead."
    fake.go.set()
    _, events = await asyncio.wait_for(sending, timeout=20)
    assert events[-1].event == "done" and "error" not in [e.event for e in events]

    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    brief = Brief.model_validate(search.brief)
    # Both changes are there: the Planner's objective, and the recruiter's bar, which the
    # Planner's second turn saw as theirs and was refused for.
    assert (brief.objective.value, brief.objective.by) == ("Hire a payments lead.", "planner")
    assert (brief.line.value, brief.line.by) == (70, "user")
    second = fake.seen_history[2][-1]
    assert isinstance(second, ToolResults) and second.results[0].is_error
    assert "The recruiter set line themselves" in second.results[0].content["error"]


async def test_a_card_edit_while_the_description_is_read_is_kept(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    class SlowBrief(FakeLLM):
        def __init__(self) -> None:
            super().__init__()
            self.reading = asyncio.Event()
            self.go = asyncio.Event()

        async def structured(self, **kwargs: Any) -> Structured:
            self.reading.set()
            await self.go.wait()
            return await super().structured(**kwargs)

    fake = use_llm(SlowBrief())
    assert isinstance(fake, SlowBrief)
    sign_in(client, await make_user())
    search_id = await new_search(client)
    sending = asyncio.create_task(send(client, PAYMENTS_JD, search_id=search_id))
    await asyncio.wait_for(fake.reading.wait(), timeout=10)
    r = await client.post(
        "/api/act",
        json={
            "verb": "edit_section",
            "ref": f"plan:search:{search_id}",
            "args": {"section": "line", "value": 65},
        },
    )
    assert r.status_code == 200, r.text
    fake.go.set()
    _, events = await asyncio.wait_for(sending, timeout=20)
    assert "I kept your line as you set it." in text_of(events)
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    brief = Brief.model_validate(search.brief)
    assert (brief.line.value, brief.line.by) == (65, "user")
    assert brief.role.by == "planner" and brief.role.value.company == "Northwind"


async def test_sending_validates_the_request(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    r = await client.post("/api/messages", json={"body": "   "})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "empty_message"
    r = await client.post("/api/messages", json={"body": "x", "search_id": str(uuid.uuid4())})
    assert r.status_code == 404
    r = await client.post("/api/messages", json={"body": "x", "files": ["0" * 32]})
    assert r.status_code == 404
    r = await client.post("/api/messages", json={"body": "x", "files": ["../../etc"]})
    assert r.status_code == 404


async def test_thread_pages_and_other_threads(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Role", brief=dump(Brief()))
    session.add(search)
    await session.flush()
    base = datetime.now(UTC) - timedelta(hours=1)
    for i in range(5):
        session.add(
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="user" if i % 2 == 0 else "planner",
                body=f"m{i}",
                created_at=base + timedelta(minutes=i),
            )
        )
    candidate = Candidate(
        search_id=search.id,
        name="Maya",
        origin=dump(Origin(kind="paste", fetched_at=datetime.now(UTC))),
    )
    session.add(candidate)
    await session.flush()
    session.add(
        Message(
            user_id=user.id,
            search_id=search.id,
            candidate_id=candidate.id,
            channel="email",
            speaker="writer",
            body="Hi Maya",
            status="draft",
        )
    )
    await session.commit()

    first = (
        await client.get("/api/messages", params={"search": str(search.id), "limit": 2})
    ).json()
    assert [m["body"] for m in first["messages"]] == ["m3", "m4"]
    second = (
        await client.get(
            "/api/messages",
            params={"search": str(search.id), "limit": 2, "before": first["before"]},
        )
    ).json()
    assert [m["body"] for m in second["messages"]] == ["m1", "m2"]
    third = (
        await client.get(
            "/api/messages",
            params={"search": str(search.id), "limit": 2, "before": second["before"]},
        )
    ).json()
    assert [m["body"] for m in third["messages"]] == ["m0"] and third["before"] is None

    history = (await client.get("/api/messages", params={"candidate": str(candidate.id)})).json()
    assert [m["body"] for m in history["messages"]] == ["Hi Maya"]
    assert history["messages"][0]["status"] == "draft"
    assert (await client.get("/api/messages", params={"today": 1})).json()["messages"] == []

    queries: list[dict[str, str | int]] = [{}, {"today": 1, "search": str(search.id)}]
    for params in queries:
        r = await client.get("/api/messages", params=params)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_query"
    r = await client.get("/api/messages", params={"candidate": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_no_reply_sends_anything(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    await send(client, PAYMENTS_JD, search_id=search_id)
    await send(client, "start it", search_id=search_id)
    outbound = await session.scalar(
        select(func.count()).select_from(Message).where(Message.channel != "chat")
    )
    assert outbound == 0


def test_llm_error_is_an_exception() -> None:
    assert issubclass(LLMError, Exception)
