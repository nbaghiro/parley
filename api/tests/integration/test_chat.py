"""`POST /api/chat` (streamed turns), how a turn runs (the thread's lock against updates, the
same code on Gemini), and `GET /api/turns` (thread pages)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import types as asgi

from app import turns
from app.activity import tokens_today
from app.agents import context, reply
from app.agents.engine import LLMTurn, Msg, ToolResults
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.llm import get_llm
from app.agents.runtime import AnyTool, Effort, StreamItem, Structured, SystemBlock
from app.db import get_sessionmaker
from app.demo import PAYMENTS_JD
from app.providers import storage
from app.shapes import Brief, Rules
from app.tables import Activity, Candidate, Message, Search, Turn
from app.turns import lock_thread
from tests import outreach
from tests.conftest import MakeUser, UseLLM
from tests.helpers import (
    count_of,
    eventually,
    held_on_lock,
    send,
    sign_in,
    string,
    text_of,
    token_for,
)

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
    assert names[0] == "message"
    assert names[-1] == "done"
    assert "status" in names
    assert "error" not in names
    reply_id = events[0].data["id"]
    assert events[0].data["speaker"] == "parley"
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
    assert brief.role.by == "parley"
    assert brief.role.value.company == "Northwind"
    assert brief.source.value.text == PAYMENTS_JD
    assert brief.rubric.value
    assert sum(r.weight for r in brief.rubric.value) == 100
    # Brief parsing is its own structured-output request at high effort.
    assert llm.structured_calls == [("brief", "high")]

    page = (await client.get("/api/turns", params={"search": search_id})).json()
    speakers = [(m["speaker"], m["cards"]) for m in page["turns"]]
    assert speakers == [
        ("you", []),
        ("parley", [{"type": "plan", "ref": f"search:{search_id}"}]),
    ]
    assert page["turns"][1]["id"] == reply_id
    assert [m["kind"] for m in page["turns"]] == ["message", "message"]
    assert page["turns"][1]["body"] == text_of(events).strip()
    assert page["before"] is None

    [finished] = (
        await session.scalars(select(Activity).where(Activity.verb == "run.finished"))
    ).all()
    assert finished.search_id == uuid.UUID(search_id)
    assert finished.data["steps"] == 3
    assert count_of(finished.data, "tokens") > 0
    verbs = set(await session.scalars(select(Activity.verb)))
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
    assert brief.line.value == 85
    assert brief.line.by == "parley"
    assert brief.role.value.salary == "$180k to $200k CAD"
    assert "Kafka" in brief.criteria.value.must

    _, events = await send(client, "Looks good, start it.", search_id=search_id)
    assert "Started." in text_of(events)
    await session.refresh(search)
    assert search.status == "running"
    assert search.started_at is not None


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
    assert (line.value, line.by) == (70, "you")


async def test_a_description_on_today_creates_a_search(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    _, events = await send(client, PAYMENTS_JD)
    [card] = [e.data for e in events if e.event == "card"]
    [search] = (await session.scalars(select(Search))).all()
    assert card["ref"] == f"search:{search.id}"
    assert search.status == "draft"

    today = (await client.get("/api/turns", params={"today": 1})).json()["turns"]
    assert [m["speaker"] for m in today] == ["you", "parley"]
    assert all(m["search_id"] is None for m in today)
    # The search's own thread opens on the same plan card, so it isn't empty when opened.
    thread = (await client.get("/api/turns", params={"search": str(search.id)})).json()["turns"]
    assert [m["speaker"] for m in thread] == ["parley"]
    assert thread[0]["cards"] == [{"type": "plan", "ref": f"search:{search.id}"}]
    assert "from the description you pasted on Today" in thread[0]["body"]
    created = await session.scalar(select(Activity).where(Activity.verb == "search.created"))
    assert created is not None
    assert created.search_id == search.id
    assert created.actor == "parley"


async def test_guidance_from_today_adds_to_the_searchs_guidance(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    path = f"/api/searches/{setup.search.id}"
    r, _ = await send(client, "Never mention the salary range.", search_id=str(setup.search.id))
    assert r.status_code == 200, r.text

    r, events = await send(client, "Always lead with the team for the payments search.")
    assert r.status_code == 200, r.text
    assert "added that to the plan's guidance" in text_of(events)
    guidance = (await client.get(path)).json()["brief"]["guidance"]["value"]
    assert guidance == [
        "Never mention the salary range.",
        "Always lead with the team for the payments search.",
    ]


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
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    # Uploaded as a Today file, it moves into the search's folder once it's the source, and
    # the chat points at the copy.
    moved = storage.moved_key(search.user_id, key, search.id)
    page = (await client.get("/api/turns", params={"search": search_id})).json()["turns"]
    assert page[0]["cards"] == [{"type": "file", "ref": f"file:{moved}"}]
    brief = Brief.model_validate(search.brief)
    assert brief.source.value.kind == "file"
    assert brief.source.value.file is not None
    assert brief.source.value.file.key == moved
    assert brief.source.value.file.name == "job-description.pdf"
    assert page[0]["attachments"][0]["key"] == moved
    assert storage.get(search.user_id, moved) is not None
    assert "ledger and payouts" in brief.source.value.text
    assert brief.role.value.salary.startswith("$170k")
    assert search.title == "Senior Backend Engineer, Payments"
    # The model saw the file's text in the recruiter's message.
    first = llm.seen_history[0][-1]
    assert 'Attached file "job-description.pdf"' in getattr(first, "text", "")


async def test_a_people_list_sent_with_the_description_stays_out_of_the_brief(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    keys = []
    for name, ctype in (
        ("imports/recruiter-export.csv", "text/csv"),
        ("job-description.pdf", "application/pdf"),
    ):
        path = FIXTURES / name
        up = await client.post("/api/files", files={"file": (path.name, path.read_bytes(), ctype)})
        assert up.status_code == 201, up.text
        keys.append(up.json()["key"])
    use_llm(
        FakeLLM(
            [
                tool_turn("write_brief", {"notes": ""}),
                tool_turn("import_people", {"notes": ""}),
                text_turn("Done."),
            ]
        )
    )

    r, _ = await send(client, "The role and a few people.", search_id=search_id, files=keys)
    assert r.status_code == 200, r.text
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    source = Brief.model_validate(search.brief).source.value
    assert source.kind == "file"
    assert source.file is not None
    assert source.file.key == storage.moved_key(search.user_id, keys[1], search.id)
    assert "ledger and payouts" in source.text
    assert "priya@coastline.example" not in source.text
    assert "First Name" not in source.text
    assert search.title == "Senior Backend Engineer, Payments"
    # The list was still imported as people.
    people = await session.scalar(
        select(func.count()).select_from(Candidate).where(Candidate.search_id == search.id)
    )
    assert people == 3


async def test_a_people_list_with_a_pasted_description_keeps_the_paste_as_source(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    path = FIXTURES / "imports" / "recruiter-export.csv"
    up = await client.post("/api/files", files={"file": (path.name, path.read_bytes(), "text/csv")})
    key = up.json()["key"]
    use_llm(FakeLLM([tool_turn("write_brief", {"notes": ""}), text_turn("Done.")]))

    r, _ = await send(client, PAYMENTS_JD, search_id=search_id, files=[key])
    assert r.status_code == 200, r.text
    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    source = Brief.model_validate(search.brief).source.value
    assert source.kind == "paste"
    assert source.file is None
    assert source.text == PAYMENTS_JD.strip()


async def test_a_failed_run_says_so_in_the_turn(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate an error please", search_id=search_id)
    names = [e.event for e in events]
    assert names == ["message", "error", "done"]
    assert events[1].data == {
        "text": "Parley couldn't finish this reply. Your message is saved, so you can try again."
    }
    turns = (await client.get("/api/turns", params={"search": search_id})).json()["turns"]
    assert turns[1]["body"].endswith("so you can try again.")
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 0


async def test_an_answer_cut_off_mid_sentence_says_so(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    use_llm(FakeLLM([text_turn("Here's where things stand: Maya", stop_reason="max_tokens")]))
    _, events = await send(client, "How's it going?")
    notice = "Parley couldn't finish this reply. Your message is saved, so you can try again."
    assert [e.data for e in events if e.event == "error"] == [{"text": notice}]
    assert text_of(events) == "Here's where things stand: Maya"
    row = await session.scalar(select(Turn).where(Turn.speaker == "parley"))
    assert row is not None
    assert row.body == f"Here's where things stand: Maya\n\n{notice}"
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    assert finished.data["status"] == "error"


async def test_a_long_run_stops_at_the_budget(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate a long run", search_id=search_id)
    [error] = [e for e in events if e.event == "error"]
    assert "more work than one reply allows" in string(error.data["text"])
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    assert finished.data["status"] == "over_budget"


async def test_the_daily_allowance_pauses_agent_work(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    _, events = await send(client, "simulate the daily limit", search_id=search_id)
    assert "used up today's allowance" in text_of(events)
    [error] = [e for e in events if e.event == "error"]
    assert "Parley has used today's allowance" in string(error.data["text"])

    calls = llm.calls
    _, events = await send(client, "What's next?", search_id=search_id)
    assert [e.event for e in events] == ["message", "error", "done"]
    assert llm.calls == calls  # no model call once the allowance is spent

    # The allowance is the recruiter's, so another search and Today wait too.
    other = await new_search(client)
    _, events = await send(client, "Hello", search_id=other)
    assert [e.event for e in events] == ["message", "error", "done"]
    _, events = await send(client, "Hello")
    assert [e.event for e in events] == ["message", "error", "done"]
    assert llm.calls == calls


async def test_the_second_turn_keeps_the_stable_prefix(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    await send(client, "Hello", search_id=search_id)
    await send(client, "Hello again", search_id=search_id)
    # The role prompt (after the tools) and the thread's subject carry the cache breakpoints;
    # the recruiter block sits between them.
    system = llm.seen_system[1]
    assert system[0].cache
    assert system[0].text.startswith("# Who you are")
    assert not system[1].cache
    assert system[1].text.startswith("# The recruiter")
    assert system[2].cache
    assert system[2].text.startswith("# This thread")
    assert system[0] == llm.seen_system[0][0]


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
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    """The attached file can no longer be read by the time Parley starts its turn. That fails
    outside the agent run, which catches its own failures: the last resort still ends the
    stream and says so on the saved turn."""
    user = await make_user()
    sign_in(client, user)
    search_id = await new_search(client)
    files = {"file": ("jd.txt", b"Staff Engineer", "text/plain")}
    key = (await client.post("/api/files", files=files)).json()["key"]
    local = storage.backend()
    assert isinstance(local, storage.LocalStorage)
    async with get_sessionmaker()() as holder:
        await lock_thread(holder, user.id, uuid.UUID(search_id))
        chatting = asyncio.create_task(send(client, "Hi", search_id=search_id, files=[key]))
        await held_on_lock()
        details = list((local.root / storage.user_prefix(user.id)).rglob("*.json"))
        assert details
        for path in details:
            path.chmod(0)
        await holder.rollback()
    try:
        _, events = await asyncio.wait_for(chatting, timeout=20)
    finally:
        for path in details:
            path.chmod(0o644)
    assert [e.event for e in events] == ["message", "error", "done"]
    reply_id = events[0].data["id"]
    assert events[1].data == {
        "text": "Parley couldn't finish this reply. Your message is saved, so you can try again."
    }
    assert events[2].data == {"id": reply_id}
    assert llm.calls == 0

    turns = (await client.get("/api/turns", params={"search": search_id})).json()["turns"]
    assert [m["speaker"] for m in turns] == ["you", "parley"]
    assert turns[1]["id"] == reply_id
    assert turns[1]["body"].endswith("so you can try again.")


async def test_brief_parsing_counts_against_the_run_and_the_day(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search_id = await new_search(client)
    await send(client, PAYMENTS_JD, search_id=search_id)
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    assert finished.search_id == uuid.UUID(search_id)
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    assert await tokens_today(session, user.id, tz) == count_of(finished.data, "tokens") > 0


class Held(FakeLLM):
    """A scripted run that holds the turn numbered `before_call` until the test lets it go."""

    def __init__(self, script: list[LLMTurn] | None = None, before_call: int = 0) -> None:
        super().__init__(script or [text_turn("Here you go.")])
        self.before_call = before_call
        self.started = asyncio.Event()
        self.go = asyncio.Event()

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        if self.calls == self.before_call:
            self.started.set()
            await self.go.wait()
        async for item in super().stream(
            system=system, history=history, tools=tools, effort=effort
        ):
            yield item


async def test_a_card_edit_during_a_run_survives_the_run(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    fake = Held(
        [
            tool_turn(
                "set_brief_section",
                {"section": "objective", "value_json": json.dumps("Hire a payments lead.")},
            ),
            tool_turn("set_brief_section", {"section": "line", "value_json": "90"}),
            text_turn("Done."),
        ],
        before_call=1,
    )
    use_llm(fake)
    sign_in(client, await make_user())
    search_id = await new_search(client)
    sending = asyncio.create_task(send(client, "Tighten the plan.", search_id=search_id))
    await asyncio.wait_for(fake.started.wait(), timeout=10)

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
    assert events[-1].event == "done"
    assert "error" not in [e.event for e in events]

    search = await session.get(Search, uuid.UUID(search_id))
    assert search is not None
    brief = Brief.model_validate(search.brief)
    # Both changes are there: the Planner's objective, and the recruiter's bar, which the
    # Planner's second turn saw as theirs and was refused for.
    assert (brief.objective.value, brief.objective.by) == ("Hire a payments lead.", "parley")
    assert (brief.line.value, brief.line.by) == (70, "you")
    second = fake.seen_history[2][-1]
    assert isinstance(second, ToolResults)
    assert second.results[0].is_error
    assert "The recruiter set line themselves" in string(second.results[0].content["error"])


async def test_a_card_edit_while_the_description_is_read_is_kept(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    class SlowBrief(FakeLLM):
        def __init__(self) -> None:
            super().__init__()
            self.reading = asyncio.Event()
            self.go = asyncio.Event()

        async def structured(
            self,
            *,
            name: str,
            system: str,
            user: str,
            schema: type[BaseModel],
            effort: Effort,
        ) -> Structured:
            self.reading.set()
            await self.go.wait()
            return await super().structured(
                name=name, system=system, user=user, schema=schema, effort=effort
            )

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
    assert (brief.line.value, brief.line.by) == (65, "you")
    assert brief.role.by == "parley"
    assert brief.role.value.company == "Northwind"


async def test_sending_validates_the_request(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    r = await client.post("/api/chat", json={"body": "   "})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "empty_message"
    r = await client.post("/api/chat", json={"body": "x", "search_id": str(uuid.uuid4())})
    assert r.status_code == 404
    r = await client.post("/api/chat", json={"body": "x", "files": ["0" * 32]})
    assert r.status_code == 404
    r = await client.post("/api/chat", json={"body": "x", "files": ["../../etc"]})
    assert r.status_code == 404


async def test_thread_pages_and_other_threads(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Role", brief=Brief())
    session.add(search)
    await session.flush()
    base = datetime.now(UTC) - timedelta(hours=1)
    for i in range(5):
        session.add(
            Turn(
                user_id=user.id,
                search_id=search.id,
                speaker="you" if i % 2 == 0 else "parley",
                body=f"m{i}",
                created_at=base + timedelta(minutes=i),
            )
        )
    # A summary turn folds older turns for the model; the thread never lists it.
    session.add(
        Turn(
            user_id=user.id,
            search_id=search.id,
            speaker="parley",
            kind="summary",
            body="So far",
            created_at=base + timedelta(minutes=2, seconds=30),
        )
    )
    await session.commit()

    first = (await client.get("/api/turns", params={"search": str(search.id), "limit": 2})).json()
    assert [m["body"] for m in first["turns"]] == ["m3", "m4"]
    second = (
        await client.get(
            "/api/turns",
            params={"search": str(search.id), "limit": 2, "before": first["before"]},
        )
    ).json()
    assert [m["body"] for m in second["turns"]] == ["m1", "m2"]
    third = (
        await client.get(
            "/api/turns",
            params={"search": str(search.id), "limit": 2, "before": second["before"]},
        )
    ).json()
    assert [m["body"] for m in third["turns"]] == ["m0"]
    assert third["before"] is None
    assert (await client.get("/api/turns", params={"today": 1})).json()["turns"] == []

    queries: list[dict[str, str | int]] = [{}, {"today": 1, "search": str(search.id)}]
    for params in queries:
        r = await client.get("/api/turns", params=params)
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "bad_query"
    r = await client.get("/api/turns", params={"search": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_the_model_sees_turns_after_the_latest_summary(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    base = datetime.now(UTC) - timedelta(hours=1)
    rows = [
        ("you", "message", "old question"),
        ("parley", "message", "old answer"),
        ("parley", "summary", "They asked about the role."),
        ("you", "message", "new question"),
        ("parley", "message", "new answer"),
    ]
    for i, (speaker, kind, body) in enumerate(rows):
        session.add(
            Turn(
                user_id=user.id,
                speaker=speaker,
                kind=kind,
                body=body,
                created_at=base + timedelta(minutes=i),
            )
        )
    await session.commit()
    built = await context.build(session, user, None, FakeLLM())
    texts = [getattr(m, "text", "") for m in built.history]
    assert "old question" not in " ".join(texts)
    assert texts[0].endswith("They asked about the role.")
    assert texts[-2:] == ["new question", "new answer"]


async def test_no_turn_sends_anything(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    search_id = await new_search(client)
    await send(client, PAYMENTS_JD, search_id=search_id)
    await send(client, "start it", search_id=search_id)

    outbound = await session.scalar(select(func.count()).select_from(Message))
    assert outbound == 0


async def test_an_update_waits_for_the_chat_turn_in_its_thread(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, app: FastAPI
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = Held()
    app.dependency_overrides[get_llm] = lambda: fake
    sign_in(client, setup.user)
    chatting = asyncio.create_task(send(client, "How's it going?", search_id=str(setup.search.id)))
    await asyncio.wait_for(fake.started.wait(), timeout=10)

    async def post_update() -> uuid.UUID:
        async with get_sessionmaker()() as s:
            row = await turns.write_turn(
                s,
                user_id=setup.user.id,
                search_id=setup.search.id,
                speaker="parley",
                kind="update",
                body="Found 2 people.",
                key="round:test:1",
            )
            await s.commit()
            return row.id

    posting = asyncio.create_task(post_update())
    await held_on_lock()
    # The chat turn holds the thread, so the update is still waiting for it.
    assert not posting.done()
    # Another thread isn't held.
    async with get_sessionmaker()() as s:
        await turns.write_turn(
            s, user_id=setup.user.id, search_id=None, speaker="parley", kind="update", body="x"
        )
        await s.commit()

    fake.go.set()
    _, events = await asyncio.wait_for(chatting, timeout=20)
    update_id = await asyncio.wait_for(posting, timeout=10)
    assert text_of(events) == "Here you go."
    rows = (
        await session.scalars(
            select(Turn).where(Turn.search_id == setup.search.id).order_by(Turn.created_at)
        )
    ).all()
    assert [(t.speaker, t.kind) for t in rows] == [
        ("you", "message"),
        ("parley", "message"),
        ("parley", "update"),
    ]
    assert rows[-1].id == update_id
    assert rows[1].body == "Here you go."


async def test_a_second_message_waits_for_the_turn_before_it(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, app: FastAPI
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = Held([text_turn("First."), text_turn("Second.")])
    app.dependency_overrides[get_llm] = lambda: fake
    sign_in(client, setup.user)
    first = asyncio.create_task(send(client, "One", search_id=str(setup.search.id)))
    await asyncio.wait_for(fake.started.wait(), timeout=10)
    second = asyncio.create_task(send(client, "Two", search_id=str(setup.search.id)))
    await held_on_lock()
    assert fake.calls == 0
    assert not second.done()
    fake.go.set()
    _, one = await asyncio.wait_for(first, timeout=20)
    _, two = await asyncio.wait_for(second, timeout=20)
    assert (text_of(one), text_of(two)) == ("First.", "Second.")
    # The second turn saw the first one's answer.
    assert "First." in [getattr(m, "text", "") for m in fake.seen_history[1]]


async def test_two_messages_sent_at_once_each_see_only_what_came_before(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, use_llm: UseLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = use_llm(FakeLLM([text_turn("Answer A."), text_turn("Answer B.")]))
    sign_in(client, setup.user)
    search_id = str(setup.search.id)
    # Both messages are saved before either reply runs, as when the recruiter sends twice fast.
    async with reply.thread_lock(setup.user.id, setup.search.id):
        first = asyncio.create_task(send(client, "One", search_id=search_id))
        await held_on_lock()
        second = asyncio.create_task(send(client, "Two", search_id=search_id))
        await held_on_lock(2)
    await asyncio.wait_for(asyncio.gather(first, second), timeout=20)

    said = [[getattr(m, "text", "") for m in history] for history in fake.seen_history]
    [for_one] = [s for s in said if s[-1] == "One"]
    [for_two] = [s for s in said if s[-1] == "Two"]
    # Whichever ran first, the answer to "One" never saw the later "Two".
    assert for_one == ["One"]
    assert for_two[0] == "One"


async def test_the_reply_runs_when_the_client_leaves_before_reading(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, app: FastAPI
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = FakeLLM([text_turn("Here you go."), text_turn("Anything else?")])
    app.dependency_overrides[get_llm] = lambda: fake
    body = json.dumps({"body": "How's it going?", "search_id": str(setup.search.id)}).encode()
    scope: asgi.Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "server": ("test", 80),
        "client": ("127.0.0.1", 1234),
        "root_path": "",
        "path": "/api/chat",
        "raw_path": b"/api/chat",
        "query_string": b"",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"authorization", f"Bearer {token_for(setup.user)}".encode()),
        ],
    }
    inbox: list[asgi.Message] = [{"type": "http.request", "body": body, "more_body": False}]
    started: list[int] = []

    async def receive() -> asgi.Message:
        return inbox.pop(0) if inbox else {"type": "http.disconnect"}

    async def respond(message: asgi.Message) -> None:
        if message["type"] == "http.response.start":
            started.append(message["status"])
            # The client is gone as the response starts, so the stream is never read.
            await asyncio.sleep(0)

    await app(scope, receive, respond)
    assert started == [200]

    async def answered() -> str | None:
        async with get_sessionmaker()() as s:
            return await s.scalar(
                select(Turn.body).where(Turn.search_id == setup.search.id, Turn.speaker == "parley")
            )

    await eventually(answered, lambda body: body == "Here you go.")
    sign_in(client, setup.user)
    await send(client, "Thanks", search_id=str(setup.search.id))
    rows = (
        await session.scalars(
            select(Turn).where(Turn.search_id == setup.search.id).order_by(Turn.created_at)
        )
    ).all()
    assert [(t.speaker, t.body) for t in rows] == [
        ("you", "How's it going?"),
        ("parley", "Here you go."),
        ("you", "Thanks"),
        ("parley", "Anything else?"),
    ]
