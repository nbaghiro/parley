"""The agent loop: tools, validation, limits, the trace and the daily cap."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.runtime import (
    CardAdded,
    LLMError,
    Msg,
    RunContext,
    RunEvent,
    RunFinished,
    StatusLine,
    StreamItem,
    SystemBlock,
    TextDelta,
    Tool,
    ToolFailed,
    ToolResults,
    Usage,
    UserText,
    daily_tokens,
    day_start,
    run_agent,
)
from app.tables import Log, Search, User
from tests.conftest import MakeUser


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str


async def add_search(ctx: RunContext, args: Note) -> dict[str, Any]:
    ctx.status("Saving")
    search = Search(user_id=ctx.user.id, title=args.title)
    ctx.session.add(search)
    await ctx.session.flush()
    ctx.show("plan", f"search:{search.id}")
    return {"id": str(search.id)}


async def explode(ctx: RunContext, args: Note) -> dict[str, Any]:
    ctx.session.add(Search(user_id=ctx.user.id, title="half-written"))
    await ctx.session.flush()
    raise RuntimeError("disk on fire")


async def refuse(ctx: RunContext, args: Note) -> dict[str, Any]:
    raise ToolFailed("Ask the recruiter first.")


TOOLS = [
    Tool("add_search", "Add a search.", Note, add_search),
    Tool("explode", "Fails after writing.", Note, explode),
    Tool("refuse", "Always refuses.", Note, refuse),
]


async def run(
    session: AsyncSession, user: User, llm: Any, **limits: Any
) -> tuple[list[RunEvent], RunFinished]:
    ctx = RunContext(
        session=session, user=user, search=None, run_id=uuid.uuid4(), role="planner", llm=llm
    )
    events = [
        e
        async for e in run_agent(
            ctx,
            system=[SystemBlock("You are a test.", cache=True)],
            history=[UserText("Go")],
            tools=TOOLS,
            effort="low",
            **limits,
        )
    ]
    finished = events[-1]
    assert isinstance(finished, RunFinished)
    return events, finished


async def test_a_tool_runs_and_its_result_goes_back(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    llm = FakeLLM([tool_turn("add_search", {"title": "Payments"}), text_turn("Added it.")])
    events, finished = await run(session, user, llm)

    assert finished.status == "done" and finished.text == "Added it." and finished.steps == 2
    assert finished.tokens == 60
    kinds = [type(e).__name__ for e in events]
    assert kinds == ["StatusLine", "CardAdded", "TextDelta", "RunFinished"]
    assert isinstance(events[0], StatusLine) and events[0].text == "Saving"
    assert isinstance(events[1], CardAdded) and events[1].type == "plan"
    # The tool's result went back to the model in one user message.
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults) and not results.results[0].is_error
    assert results.results[0].content["id"]

    rows = (await session.scalars(select(Log).order_by(Log.created_at))).all()
    assert [r.verb for r in rows] == ["run.step", "run.step", "run.finished"]
    assert {r.run_id for r in rows} == {finished.run_id}
    assert rows[0].data["tools"][0]["name"] == "add_search"
    assert rows[0].data["usage"]["input_tokens"] == 10
    assert rows[2].data == {"status": "done", "steps": 2, "tokens": 60, "error": None}


async def test_a_tools_status_lines_stream_while_it_is_still_working(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A status line reaches the reply while the tool is still running, so "Filling in Maya's
    profile" shows during the lookup, not after it."""
    user = await make_user()
    heard = asyncio.Event()

    async def slow_lookup(ctx: RunContext, args: Note) -> dict[str, Any]:
        ctx.status("Looking it up")
        # Only finishes once the status line has been streamed out of the loop.
        await asyncio.wait_for(heard.wait(), timeout=2)
        ctx.status("Writing it down")
        return {"ok": True}

    ctx = RunContext(
        session=session,
        user=user,
        search=None,
        run_id=uuid.uuid4(),
        role="planner",
        llm=FakeLLM([tool_turn("slow_lookup", {"title": "x"}), text_turn("Done.")]),
    )
    seen: list[str] = []
    async for event in run_agent(
        ctx,
        system=[SystemBlock("You are a test.", cache=True)],
        history=[UserText("Go")],
        tools=[Tool("slow_lookup", "Looks something up.", Note, slow_lookup)],
        effort="low",
    ):
        if isinstance(event, StatusLine):
            seen.append(event.text)
            heard.set()
        if isinstance(event, RunFinished):
            assert event.status == "done"
    assert seen == ["Looking it up", "Writing it down"]


async def test_a_reply_that_stops_listening_cancels_the_running_tool(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    cancelled = asyncio.Event()

    async def forever(ctx: RunContext, args: Note) -> dict[str, Any]:
        ctx.status("Working")
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {}

    ctx = RunContext(
        session=session,
        user=user,
        search=None,
        run_id=uuid.uuid4(),
        role="planner",
        llm=FakeLLM([tool_turn("forever", {"title": "x"}), text_turn("Done.")]),
    )
    events = run_agent(
        ctx,
        system=[SystemBlock("You are a test.", cache=True)],
        history=[UserText("Go")],
        tools=[Tool("forever", "Never ends.", Note, forever)],
        effort="low",
    )
    async for event in events:
        if isinstance(event, StatusLine):
            break
    await events.aclose()  # type: ignore[attr-defined]
    assert cancelled.is_set()


async def test_bad_inputs_and_unknown_tools_are_reported_not_run(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    llm = FakeLLM(
        [
            tool_turn("add_search", {"title": 7}),
            tool_turn("add_search", {"title": "x", "extra": True}),
            tool_turn("drop_tables", {}),
            tool_turn("refuse", {"title": "x"}),
            text_turn("Fine."),
        ]
    )
    _, finished = await run(session, user, llm)
    assert finished.status == "done"
    errors = [h[-1] for h in llm.seen_history[1:]]
    assert all(isinstance(e, ToolResults) and e.results[0].is_error for e in errors)
    messages = [e.results[0].content["error"] for e in errors if isinstance(e, ToolResults)]
    assert "didn't match the schema" in messages[0]
    assert "didn't match the schema" in messages[1]
    assert messages[2] == "There is no tool called drop_tables."
    assert messages[3] == "Ask the recruiter first."
    assert (await session.scalars(select(Search))).all() == []


async def test_a_failing_tool_rolls_back_only_itself(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    llm = FakeLLM(
        [
            tool_turn("explode", {"title": "x"}),
            tool_turn("add_search", {"title": "kept"}),
            text_turn("Done."),
        ]
    )
    _, finished = await run(session, user, llm)
    assert finished.status == "done"
    titles = [s.title for s in (await session.scalars(select(Search))).all()]
    assert titles == ["kept"]


async def test_limits_stop_the_run(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    loop = FakeLLM([tool_turn("refuse", {"title": "x"})] * 3)
    _, finished = await run(session, user, loop, max_steps=3)
    assert finished.status == "max_steps" and finished.steps == 3

    # Over the token budget: the turn's tools don't run.
    big = FakeLLM([tool_turn("add_search", {"title": "x"}, usage=Usage(input_tokens=60_000))])
    _, finished = await run(session, user, big)
    assert finished.status == "over_budget"
    assert (await session.scalars(select(Search))).all() == []


async def test_refusals_and_cut_off_turns_never_run_tools(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    refused = FakeLLM([tool_turn("add_search", {"title": "x"}, stop_reason="refusal")])
    _, finished = await run(session, user, refused)
    assert finished.status == "refused"
    cut = FakeLLM([tool_turn("add_search", {"title": "x"}, stop_reason="max_tokens")])
    _, finished = await run(session, user, cut)
    assert finished.status == "error" and finished.error is not None
    assert (await session.scalars(select(Search))).all() == []


class Slow(FakeLLM):
    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamItem]:
        await asyncio.sleep(5)
        yield TextDelta("late")


class Failing(FakeLLM):
    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamItem]:
        raise LLMError("unreachable")
        yield TextDelta("")  # pragma: no cover


class Silent(FakeLLM):
    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamItem]:
        yield TextDelta("half a thought")


async def test_timeouts_errors_and_truncated_streams(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    _, finished = await run(session, user, Slow(), seconds=0.05)
    assert finished.status == "timeout"
    _, finished = await run(session, user, Failing())
    assert finished.status == "error" and "unreachable" in (finished.error or "")
    _, finished = await run(session, user, Silent())
    assert finished.status == "error"
    rows = (await session.scalars(select(Log).where(Log.verb == "run.finished"))).all()
    assert [r.data["status"] for r in rows] == ["timeout", "error", "error"]


async def test_daily_tokens_count_today_per_thread(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    search = Search(user_id=user.id, title="S")
    session.add(search)
    await session.flush()
    tz = "America/Toronto"
    today = day_start(tz)

    def step(subject: str, tokens: int, at: datetime) -> Log:
        return Log(
            user_id=user.id,
            actor="planner",
            verb="run.step",
            subject=subject,
            data={"tokens": tokens},
            created_at=at,
        )

    session.add_all(
        [
            step(f"search:{search.id}", 100, today + timedelta(hours=1)),
            step(f"search:{search.id}", 50, today + timedelta(hours=2)),
            step(f"search:{search.id}", 999, today - timedelta(minutes=1)),
            step(f"user:{user.id}", 7, today + timedelta(hours=1)),
        ]
    )
    await session.flush()
    assert await daily_tokens(session, user, search, tz) == 150
    assert await daily_tokens(session, user, None, tz) == 7


def test_day_start_follows_the_recruiters_time_zone() -> None:
    now = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)  # 22:00 on the 27th in Toronto
    start = day_start("America/Toronto", now)
    assert start.isoformat() == "2026-11-27T00:00:00-05:00"


def test_history_types_are_plain_data() -> None:
    history: list[Msg] = [UserText("hi")]
    assert history[0] == UserText("hi")
