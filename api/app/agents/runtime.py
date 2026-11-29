"""The agent runtime (plan section 7.1), ported from Sourcewell's `core/runtime.py`.

A *run* is one role (Planner, Sourcer or Writer) working on one trigger: the model gets the
role's tools, the runtime executes each tool it asks for, sends the results back in one user
message, and loops until the model stops or a limit trips.

- **Limits per run:** `MAX_STEPS` model turns, `RUN_TOKEN_BUDGET` tokens and `RUN_SECONDS` of
  wall time. A run that hits one stops before the next turn's tools run.
- **Daily cap:** each search (or a recruiter's Today thread) may spend
  `settings.search_daily_tokens` per day in the recruiter's time zone (`daily_tokens`). Callers
  check it before a run and raise a `notice` when it's spent.
- **Trace:** every model turn is a `run.step` log row under one `run_id`, with the tools it
  called, a summary of their inputs and results, and the token usage. The run ends with a
  `run.finished` row. A tool's own structured-output request (brief parsing) is a
  `run.structured` row with its usage, and counts against the run's budget and the daily cap
  like a step does (`RunContext.spend`).
- **Tools** take a Pydantic model as input. Its JSON schema is what the model sees (sent with
  `strict: true`), and every input is validated against it before the tool runs, because
  streamed tool input can arrive truncated. Each tool runs in a savepoint, so a failed write
  rolls back that tool and not the run.

The loop speaks a neutral conversation model (`UserText`, `AssistantTurn`, `ToolResults`).
`app.agents.claude.ClaudeLLM` translates it to the Messages API, and `app.agents.fake.FakeLLM`
scripts it for tests and the end-to-end stack. Nothing here imports the Anthropic SDK.
"""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from datetime import time as clock
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError
from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.log import write_log
from app.tables import Log, Search, User

log = logging.getLogger("parley.agents")

MAX_STEPS = 12
RUN_TOKEN_BUDGET = 50_000
RUN_SECONDS = 90.0

Effort = Literal["low", "medium", "high", "xhigh", "max"]
JsonObject = dict[str, Any]


# --- the neutral conversation model ----------------------------------------------------------


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: JsonObject


@dataclass(frozen=True)
class UserText:
    text: str


@dataclass(frozen=True)
class AssistantTurn:
    """A turn the model produced. `raw` holds the provider's own content blocks (thinking
    included) so they go back unchanged within a run; earlier turns from the thread carry
    only their text."""

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: list[JsonObject] | None = None


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: JsonObject
    is_error: bool = False


@dataclass(frozen=True)
class ToolResults:
    """Results for every tool call of the preceding assistant turn, sent as one message."""

    results: list[ToolResult]


Msg = UserText | AssistantTurn | ToolResults


@dataclass(frozen=True)
class SystemBlock:
    """One part of the system prompt. `cache` puts a cache breakpoint after it."""

    text: str
    cache: bool = False


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_input_tokens
            + self.cache_creation_input_tokens
        )

    def as_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
        }


@dataclass(frozen=True)
class LLMTurn:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    # end_turn, tool_use, max_tokens, refusal, pause_turn, ...
    stop_reason: str = "end_turn"
    raw: list[JsonObject] | None = None


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class TurnDone:
    turn: LLMTurn


StreamItem = TextDelta | TurnDone


@dataclass(frozen=True)
class Structured:
    """A structured-output answer: the JSON object and what the request cost."""

    data: JsonObject
    usage: Usage


class LLMError(Exception):
    """The model couldn't be reached or answered with something unusable."""


class AgentLLM(Protocol):
    def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: list["Tool"],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]: ...

    async def structured(
        self,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        effort: Effort,
    ) -> Structured:
        """One request with structured output (`output_config.format`): returns the JSON object
        the model produced for `schema` and the request's token usage. `name` identifies the
        task (the fake keys on it)."""
        ...


# --- tools -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class CardAdded:
    type: str
    ref: str


@dataclass(frozen=True)
class StatusLine:
    text: str


@dataclass
class RunContext:
    """What a tool can see and touch during a run."""

    session: AsyncSession
    user: User
    search: Search | None
    run_id: uuid.UUID
    role: str
    llm: "AgentLLM"
    # What triggered the run, for tools that need it (the Planner's `write_brief` reads the
    # recruiter's latest message and its attached files from here).
    inputs: dict[str, Any] = field(default_factory=dict)
    # Cards the run adds to its reply, in order, and events waiting to be streamed.
    cards: list[dict[str, str]] = field(default_factory=list)
    pending: list[CardAdded | StatusLine] = field(default_factory=list)
    # Set when `pending` gains an event, so the loop streams it while the tool is still working
    # (a status line such as "Filling in Maya's profile" is only useful while it's true).
    woken: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    # Tokens tools spent on their own model requests (brief parsing) since the last step. The
    # loop adds them to the run's budget.
    spent: int = 0
    # Commit after each step, so a tool's writes (and the row locks it took) don't wait for the
    # whole run. The chat reply sets it; tests that inspect one transaction leave it off.
    commit_steps: bool = False

    def show(self, card_type: str, ref: str) -> None:
        entry = {"type": card_type, "ref": ref}
        if entry not in self.cards:
            self.cards.append(entry)
            self.pending.append(CardAdded(card_type, ref))
            self.woken.set()

    def status(self, text: str) -> None:
        self.pending.append(StatusLine(text))
        self.woken.set()

    async def spend(self, task: str, usage: Usage, *, counts_toward_run: bool = True) -> None:
        """Count a tool's own model request (structured output) against the run's budget and,
        through a `run.structured` log row, against the daily allowance.

        Bulk scoring passes `counts_toward_run=False`: one import can score up to
        `scorer.BATCH` people, which would trip the per-run budget meant to stop a runaway
        loop. Those requests are bounded by the batch size and still count against the day."""
        if counts_toward_run:
            self.spent += usage.total
        await write_log(
            self.session,
            user_id=self.user.id,
            actor=self.role,
            verb="run.structured",
            subject=self.subject,
            run_id=self.run_id,
            data={"task": task, "usage": usage.as_dict(), "tokens": usage.total},
        )

    @property
    def subject(self) -> str:
        return run_subject(self.user, self.search)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    run: Callable[[RunContext, Any], Awaitable[JsonObject]]

    def schema(self) -> JsonObject:
        return self.input_model.model_json_schema()


class ToolFailed(Exception):
    """A tool refusing its input with a message the model can act on."""


# --- the loop --------------------------------------------------------------------------------

RunStatus = Literal["done", "error", "over_budget", "timeout", "max_steps", "refused"]


@dataclass(frozen=True)
class RunFinished:
    run_id: uuid.UUID
    status: RunStatus
    text: str
    tokens: int
    steps: int
    error: str | None = None


RunEvent = TextDelta | CardAdded | StatusLine | RunFinished


def run_subject(user: User, search: Search | None) -> str:
    return f"search:{search.id}" if search is not None else f"user:{user.id}"


def _summary(value: Any, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str, sort_keys=True)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class _Deadline:
    def __init__(self, seconds: float) -> None:
        self.at = time.monotonic() + seconds

    def passed(self) -> bool:
        return time.monotonic() >= self.at

    def left(self) -> float:
        return max(0.0, self.at - time.monotonic())


async def _next(stream: AsyncIterator[StreamItem], deadline: _Deadline) -> StreamItem | None:
    try:
        return await asyncio.wait_for(anext(stream), timeout=deadline.left())
    except StopAsyncIteration:
        return None


async def _run_tool(ctx: RunContext, by_name: dict[str, Tool], call: ToolCall) -> ToolResult:
    tool = by_name.get(call.name)
    if tool is None:
        return ToolResult(call.id, {"error": f"There is no tool called {call.name}."}, True)
    try:
        parsed = tool.input_model.model_validate(call.input)
    except ValidationError as e:
        errors = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}" for err in e.errors()
        )
        return ToolResult(call.id, {"error": f"The input didn't match the schema: {errors}"}, True)
    try:
        async with ctx.session.begin_nested():
            result = await tool.run(ctx, parsed)
    except ToolFailed as e:
        return ToolResult(call.id, {"error": str(e)}, True)
    except Exception as e:
        return ToolResult(call.id, {"error": f"{type(e).__name__}: {e}"}, True)
    return ToolResult(call.id, result)


async def _run_tool_streaming(
    ctx: RunContext, by_name: dict[str, Tool], call: ToolCall
) -> AsyncGenerator[CardAdded | StatusLine | ToolResult]:
    """Run one tool, yielding the cards and status lines it adds as it adds them, then its
    result. The tool runs as a task; nothing but the tool touches `ctx.session` meanwhile, since
    the events go straight to the reply's stream. If the consumer stops listening, the tool is
    cancelled rather than left running on the session."""
    task = asyncio.ensure_future(_run_tool(ctx, by_name, call))
    try:
        while True:
            while ctx.pending:
                yield ctx.pending.pop(0)
            if task.done():
                break
            ctx.woken.clear()
            if ctx.pending:
                continue
            woke = asyncio.ensure_future(ctx.woken.wait())
            try:
                await asyncio.wait({task, woke}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                woke.cancel()
        yield task.result()
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


async def run_agent(
    ctx: RunContext,
    *,
    system: list[SystemBlock],
    history: list[Msg],
    tools: list[Tool],
    effort: Effort,
    max_steps: int = MAX_STEPS,
    token_budget: int = RUN_TOKEN_BUDGET,
    seconds: float = RUN_SECONDS,
) -> AsyncIterator[RunEvent]:
    """Run one role to completion, yielding text deltas, cards and status lines as they happen
    and a `RunFinished` last. Writes the trace to `log` in `ctx.session`. Commits only after a
    step's tools have run, and only when `ctx.commit_steps` is set."""
    by_name = {t.name: t for t in tools}
    history = list(history)
    deadline = _Deadline(seconds)
    tokens = 0
    steps = 0
    status: RunStatus = "max_steps"
    final_text = ""
    error: str | None = None

    async def step_log(turn: LLMTurn, calls: list[dict[str, Any]]) -> None:
        await write_log(
            ctx.session,
            user_id=ctx.user.id,
            actor=ctx.role,
            verb="run.step",
            subject=ctx.subject,
            run_id=ctx.run_id,
            data={
                "step": steps,
                "stop_reason": turn.stop_reason,
                "text": _summary(turn.text),
                "tools": calls,
                "usage": turn.usage.as_dict(),
                "tokens": turn.usage.total,
            },
        )

    try:
        for _ in range(max_steps):
            if deadline.passed():
                status = "timeout"
                break
            turn: LLMTurn | None = None
            stream = ctx.llm.stream(system=system, history=history, tools=tools, effort=effort)
            try:
                while (item := await _next(stream, deadline)) is not None:
                    if isinstance(item, TextDelta):
                        if item.text:
                            yield item
                    else:
                        turn = item.turn
            finally:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()
            if turn is None:
                raise LLMError("The model's reply ended before it finished.")
            steps += 1
            tokens += turn.usage.total

            if turn.stop_reason == "refusal":
                await step_log(turn, [])
                status, final_text = "refused", turn.text
                break
            if not turn.tool_calls:
                await step_log(turn, [])
                status, final_text = "done", turn.text
                break
            if turn.stop_reason == "max_tokens":
                # A tool input cut off at max_tokens can still parse; never run it.
                await step_log(turn, [])
                status, error = "error", "The reply was cut off before it finished."
                break
            if tokens > token_budget:
                await step_log(turn, [])
                status = "over_budget"
                break

            history.append(AssistantTurn(turn.text, turn.tool_calls, turn.raw))
            results: list[ToolResult] = []
            calls: list[dict[str, Any]] = []
            for call in turn.tool_calls:
                result: ToolResult | None = None
                async with contextlib.aclosing(_run_tool_streaming(ctx, by_name, call)) as items:
                    async for event in items:
                        if isinstance(event, ToolResult):
                            result = event
                        else:
                            yield event
                assert result is not None
                results.append(result)
                calls.append(
                    {
                        "name": call.name,
                        "input": _summary(call.input),
                        "result": _summary(result.content),
                        "error": result.is_error,
                    }
                )
                while ctx.pending:
                    yield ctx.pending.pop(0)
            tokens += ctx.spent
            ctx.spent = 0
            await step_log(turn, calls)
            history.append(ToolResults(results))
            if ctx.commit_steps:
                await ctx.session.commit()
    except TimeoutError:
        status = "timeout"
    except Exception as e:
        status, error = "error", f"{type(e).__name__}: {e}"
        # A model that can't be reached is expected now and then and is shown to the
        # recruiter as a notice; anything else is a bug worth an error report.
        extra = {"run_id": str(ctx.run_id), "role": ctx.role, "steps": steps}
        if isinstance(e, LLMError):
            log.warning("agent run failed: %s", error, extra=extra)
        else:
            log.exception("agent run failed", extra=extra)

    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="run.finished",
        subject=ctx.subject,
        run_id=ctx.run_id,
        data={"status": status, "steps": steps, "tokens": tokens, "error": error},
    )
    yield RunFinished(ctx.run_id, status, final_text, tokens, steps, error)


# --- the daily cap ---------------------------------------------------------------------------


# Log rows that carry a `tokens` count: the model turns and tools' structured requests.
SPENDING_VERBS = ("run.step", "run.structured")


def day_start(tz: str, now: datetime | None = None) -> datetime:
    """Midnight today in `tz`, as an aware datetime."""
    zone = ZoneInfo(tz)
    local = (now or datetime.now(UTC)).astimezone(zone)
    return datetime.combine(local.date(), clock(0), tzinfo=zone)


async def daily_tokens(
    session: AsyncSession, user: User, search: Search | None, tz: str, now: datetime | None = None
) -> int:
    """Tokens spent today (recruiter's time zone) by runs on this search, or on the recruiter's
    Today thread when `search` is None."""
    spent = await session.scalar(
        select(func.coalesce(func.sum(Log.data["tokens"].astext.cast(Integer)), 0)).where(
            Log.user_id == user.id,
            Log.verb.in_(SPENDING_VERBS),
            Log.subject == run_subject(user, search),
            Log.created_at >= day_start(tz, now),
        )
    )
    return int(spent or 0)
