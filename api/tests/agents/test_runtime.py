"""The agent loop: tools, validation, limits, the trace and the daily cap."""

import asyncio
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import day_start, tokens_today
from app.agents.engine import AssistantTurn, JsonObject, Msg, ToolResults, Usage, UserText
from app.agents.fake import FakeLLM, calls_turn, text_turn, tool_turn
from app.agents.runtime import (
    MAX_STEPS,
    RUN_SECONDS,
    AgentLLM,
    AnyTool,
    CardAdded,
    Effort,
    LLMError,
    RunContext,
    RunEvent,
    RunFinished,
    StatusLine,
    StreamItem,
    SystemBlock,
    TextDelta,
    Tool,
    ToolFailed,
    run_agent,
)
from app.tables import Activity, Search, User
from tests.conftest import MakeUser
from tests.helpers import string


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str


async def add_search(ctx: RunContext, args: Note) -> JsonObject:
    ctx.status("Saving")
    search = Search(user_id=ctx.user.id, title=args.title)
    ctx.session.add(search)
    await ctx.session.flush()
    ctx.show("plan", f"search:{search.id}")
    return {"id": str(search.id)}


async def explode(ctx: RunContext, args: Note) -> JsonObject:
    ctx.session.add(Search(user_id=ctx.user.id, title="half-written"))
    await ctx.session.flush()
    raise RuntimeError("disk on fire")


async def refuse(ctx: RunContext, args: Note) -> JsonObject:
    raise ToolFailed("Ask the recruiter first.")


TOOLS = [
    Tool("add_search", "Add a search.", Note, add_search),
    Tool("explode", "Fails after writing.", Note, explode),
    Tool("refuse", "Always refuses.", Note, refuse),
]


async def run(
    session: AsyncSession,
    user: User,
    llm: AgentLLM,
    *,
    max_steps: int = MAX_STEPS,
    seconds: float = RUN_SECONDS,
    retries: int = 0,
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
            max_steps=max_steps,
            seconds=seconds,
            retries=retries,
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

    assert finished.status == "done"
    assert finished.text == "Added it."
    assert finished.steps == 2
    assert finished.tokens == 60
    kinds = [type(e).__name__ for e in events]
    assert kinds == ["StatusLine", "CardAdded", "TextDelta", "RunFinished"]
    assert isinstance(events[0], StatusLine)
    assert events[0].text == "Saving"
    assert isinstance(events[1], CardAdded)
    assert events[1].type == "plan"
    # The tool's result went back to the model in one user message.
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults)
    assert not results.results[0].is_error
    assert results.results[0].content["id"]

    # The steps are traces, not activity: the run ends with one row carrying its tokens.
    rows = (await session.scalars(select(Activity).order_by(Activity.created_at))).all()
    assert [r.verb for r in rows] == ["run.finished"]
    assert rows[0].run_id == finished.run_id
    assert rows[0].actor == "parley"
    assert rows[0].data == {
        "role": "planner",
        "status": "done",
        "steps": 2,
        "tokens": 60,
        "credits": 0,
        "error": None,
    }


async def test_a_tools_status_lines_stream_while_it_is_still_working(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A status line reaches the reply while the tool is still running, so "Filling in Maya's
    profile" shows during the lookup, not after it."""
    user = await make_user()
    heard = asyncio.Event()

    async def slow_lookup(ctx: RunContext, args: Note) -> JsonObject:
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

    async def forever(ctx: RunContext, args: Note) -> JsonObject:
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
    assert isinstance(events, AsyncGenerator)
    await events.aclose()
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
    messages = [string(e.results[0].content["error"]) for e in errors if isinstance(e, ToolResults)]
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
    assert finished.status == "max_steps"
    assert finished.steps == 3

    # Over the token budget: the turn's tools don't run.
    big = FakeLLM([tool_turn("add_search", {"title": "x"}, usage=Usage(input_tokens=60_000))])
    _, finished = await run(session, user, big)
    assert finished.status == "over_budget"
    assert (await session.scalars(select(Search))).all() == []


async def test_cached_reads_count_a_tenth_toward_the_run_budget(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    cached = Usage(input_tokens=1_000, output_tokens=100, cache_read_input_tokens=200_000)
    llm = FakeLLM([tool_turn("add_search", {"title": "x"}, usage=cached), text_turn("Done.")])
    _, finished = await run(session, user, llm)
    assert finished.status == "done"
    # The day still counts every token.
    assert finished.tokens == cached.total + 30


class FailsOnce(FakeLLM):
    def __init__(self) -> None:
        super().__init__([text_turn("Back.")])
        self.failed = False

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        if not self.failed:
            self.failed = True
            raise LLMError("The model is rate limited; try again shortly.")
        async for item in super().stream(
            system=system, history=history, tools=tools, effort=effort
        ):
            yield item


async def test_a_failed_model_call_is_retried_when_the_run_allows(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.agents.runtime.RETRY_DELAY", 0.0)
    user = await make_user()
    _, finished = await run(session, user, FailsOnce(), retries=1)
    assert finished.status == "done"
    assert finished.text == "Back."
    _, finished = await run(session, user, FailsOnce())
    assert finished.status == "error"
    assert "rate limited" in (finished.error or "")


async def test_a_turn_with_two_calls_and_text_runs_both_and_sends_the_thinking_back(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    both = calls_turn(
        [("add_search", {"title": "Payments"}), ("add_search", {"title": "Platform"})],
        text="Adding both.",
        step=1,
    )
    llm = FakeLLM([both, text_turn("Added them.")])
    events, finished = await run(session, user, llm)
    assert finished.status == "done"
    assert finished.text == "Added them."
    # Both tools ran in one step, and their results went back together, in order.
    assert finished.steps == 2
    titles = (await session.scalars(select(Search.title).order_by(Search.title))).all()
    assert titles == ["Payments", "Platform"]
    *_, said, results = llm.seen_history[1]
    assert isinstance(said, AssistantTurn)
    assert isinstance(results, ToolResults)
    assert [r.call_id for r in results.results] == [c.id for c in both.tool_calls]
    # The thinking block came back exactly as the model gave it.
    assert said.raw == both.raw
    assert both.raw is not None
    assert both.raw[0]["type"] == "thinking"
    assert [type(e).__name__ for e in events].count("CardAdded") == 2


async def test_the_fake_refuses_a_thinking_block_that_came_back_changed() -> None:
    turn = calls_turn([("add_search", {"title": "x"})], step=3)
    llm = FakeLLM([turn, text_turn("Never read.")])
    [_ async for _ in llm.stream(system=[], history=[UserText("Go")], tools=[], effort="low")]
    assert turn.raw is not None
    changed = [{**turn.raw[0], "signature": "edited"}, *turn.raw[1:]]
    history: list[Msg] = [UserText("Go"), AssistantTurn(turn.text, turn.tool_calls, changed)]
    with pytest.raises(LLMError) as e:
        [_ async for _ in llm.stream(system=[], history=history, tools=[], effort="low")]
    assert not e.value.retryable


class Refuses(FakeLLM):
    """A model API that refuses the request as malformed, the same way every time."""

    def __init__(self) -> None:
        super().__init__([text_turn("Never read.")])
        self.calls = 0

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        self.calls += 1
        if self.calls:
            raise LLMError("The model answered with status 400.", retryable=False)
        yield TextDelta("")


async def test_a_request_the_model_api_refuses_is_not_retried(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.agents.runtime.RETRY_DELAY", 0.0)
    user = await make_user()
    refuses = Refuses()
    _, finished = await run(session, user, refuses, retries=2)
    assert finished.status == "error"
    assert "status 400" in (finished.error or "")
    assert refuses.calls == 1


class Empty(FakeLLM):
    def __init__(self) -> None:
        super().__init__([text_turn("Never read.")])
        self.calls = 0

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        self.calls += 1
        # An empty delta streams nothing, so the call can still be tried again.
        yield TextDelta("")


async def test_a_stream_that_ends_without_a_turn_is_not_retried(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.agents.runtime.RETRY_DELAY", 0.0)
    user = await make_user()
    empty = Empty()
    _, finished = await run(session, user, empty, retries=1)
    assert finished.status == "error"
    assert finished.error == "LLMError: The model's reply ended before it finished."
    assert empty.calls == 1


async def test_refusals_and_cut_off_turns_never_run_tools(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    refused = FakeLLM([tool_turn("add_search", {"title": "x"}, stop_reason="refusal")])
    _, finished = await run(session, user, refused)
    assert finished.status == "refused"
    cut = FakeLLM([tool_turn("add_search", {"title": "x"}, stop_reason="max_tokens")])
    _, finished = await run(session, user, cut)
    assert finished.status == "error"
    assert finished.error is not None
    assert (await session.scalars(select(Search))).all() == []


class Slow(FakeLLM):
    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        await asyncio.sleep(5)
        yield TextDelta("late")


class Silent(FakeLLM):
    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        yield TextDelta("half a thought")


async def test_timeouts_errors_and_truncated_streams(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    _, finished = await run(session, user, Slow(), seconds=0.05)
    assert finished.status == "timeout"
    _, finished = await run(session, user, FakeLLM([]))
    assert finished.status == "error"
    assert "no more turns" in (finished.error or "")
    _, finished = await run(session, user, Silent())
    assert finished.status == "error"
    rows = (await session.scalars(select(Activity).where(Activity.verb == "run.finished"))).all()
    assert [r.data["status"] for r in rows] == ["timeout", "error", "error"]


async def test_daily_tokens_count_today_per_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    search = Search(user_id=user.id, title="S")
    session.add(search)
    await session.flush()
    tz = "America/Toronto"
    today = day_start(tz)

    def run_row(search_id: object, tokens: int, at: datetime) -> Activity:
        return Activity(
            user_id=user.id,
            actor="parley",
            verb="run.finished",
            search_id=search_id,
            data={"tokens": tokens},
            created_at=at,
        )

    session.add_all(
        [
            run_row(search.id, 100, today + timedelta(hours=1)),
            run_row(search.id, 50, today + timedelta(hours=2)),
            run_row(search.id, 999, today - timedelta(minutes=1)),
            run_row(None, 7, today + timedelta(hours=1)),
        ]
    )
    await session.flush()
    # The allowance is per recruiter: every run today, in any thread.
    assert await tokens_today(session, user.id, tz) == 157


def test_day_start_follows_the_recruiters_time_zone() -> None:
    now = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)  # 22:00 on the 27th in Toronto
    start = day_start("America/Toronto", now)
    assert start.isoformat() == "2026-11-27T00:00:00-05:00"


def test_history_types_are_plain_data() -> None:
    history: list[Msg] = [UserText("hi")]
    assert history[0] == UserText("hi")
