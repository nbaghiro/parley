"""The agent runtime (`.docs/agent-runtime.md` section 4).

A *run* is one role (Planner, Sourcer or Writer) working on one trigger: the model gets the
role's tools, the runtime executes each tool it asks for, sends the results back in one user
message, and loops until the model stops or a limit trips.

- **Limits per run:** `MAX_STEPS` model turns, `RUN_TOKEN_BUDGET` tokens and `RUN_SECONDS` of
  wall time. A run that hits one stops before the next turn's tools run.
- **Daily cap:** each recruiter may spend `settings.daily_tokens` per day in their time zone
  (`daily_tokens`), summed from the `run.finished` activity rows. Callers check it before a run.
- **Tools** declare their effects (`read`, `write`, `signal`, `external`, `spend`) and what they
  need in scope (a recruiter, a search or a candidate). Before a tool runs, the runtime checks
  the scope, checks that every id in its input belongs to the run's recruiter (`check_owner`),
  and for a `spend` tool that the search has provider credits left (`app.agents.credits`).
- **Trace:** every model turn is logged (the `parley.agents` logger) under one `run_id`, with
  the tools it called, a summary of their inputs and results, and the token usage. The run ends
  with one `run.finished` activity row carrying its tokens. A tool's own structured-output
  request (brief parsing) counts against the run's budget like a step does
  (`RunContext.spend`).
- **The ledger row lands with each step:** a run that commits its steps (`commit_steps`) writes
  its `run.finished` row with the first step and updates it with every later one, in the same
  transaction as the step's writes, with status `running` until the run ends. A worker that
  dies or an activity that times out mid-run (a `CancelledError`, which the loop doesn't catch)
  still leaves the tokens and credits of every committed step on the ledger, so budgets and
  credit allowances count them, and a retried activity can read what the run got through
  (`RunContext.carry`).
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
import copy
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import RUN_FINISHED, record, tokens_today
from app.tables import Activity, Candidate, Decision, Message, Person, Search, User

log = logging.getLogger("parley.agents")

MAX_STEPS = 12
RUN_TOKEN_BUDGET = 50_000
RUN_SECONDS = 90.0
# A chat turn retries a model call that failed before it streamed anything this many times.
RETRY_DELAY = 1.0

Effort = Literal["low", "medium", "high", "xhigh", "max"]
JsonObject = dict[str, Any]
# What a tool does beyond computing its result. A tool with none only shows a card or makes a
# structured call whose result the caller writes.
Effect = Literal["read", "write", "signal", "external", "spend"]
EFFECTS: tuple[Effect, ...] = ("read", "write", "signal", "external", "spend")
# What a tool needs the run to be about: any run of the recruiter's, a search, or one candidate.
Scope = Literal["recruiter", "search", "candidate"]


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

    @property
    def weighted(self) -> int:
        """What a run's budget counts: cache reads at a tenth, as they're billed, so a turn
        that rereads a cached context each step isn't stopped for it."""
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_creation_input_tokens
            + self.cache_read_input_tokens // 10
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
    # Tokens spent outside the run's budget (bulk scoring), still counted against the day.
    side_tokens: int = 0
    # Tokens of runs started inside this one (a Writer sub-run). They count against this run's
    # budget, but the sub-run's own `run.finished` row carries them for the day.
    child_tokens: int = 0
    # A Writer run is about one candidate; tools scoped to a candidate only touch this one.
    candidate_id: uuid.UUID | None = None
    # The run that started this one (a Writer sub-run inside a Planner turn).
    parent_run_id: uuid.UUID | None = None
    # Provider credits the run's tools spent (`charge`), recorded on its `run.finished` row.
    credits: int = 0
    # Searches a chat turn changed, with a short line each, so a turn on Today can tell each
    # search's own thread what changed there.
    changed: dict[uuid.UUID, list[str]] = field(default_factory=dict)
    # People the run has looked for a work address for (`find_email`), found or not.
    looked_up: set[uuid.UUID] = field(default_factory=set)
    # Keys of `inputs` copied onto the run's ledger row at each committed step, so an activity
    # retried after this run died can carry on from them (a sourcing round's `scored`). Values
    # must be JSON.
    carry: tuple[str, ...] = ()

    def note_change(self, search: Search, line: str) -> None:
        lines = self.changed.setdefault(search.id, [])
        if line not in lines:
            lines.append(line)

    def charge(self, credits: int) -> None:
        self.credits += max(0, credits)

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
        """Count a tool's own model request (structured output) against the run's budget and
        the day's allowance (through the run's `run.finished` row).

        Bulk scoring passes `counts_toward_run=False`: one import can score up to
        `scorer.BATCH` people, which would trip the per-run budget meant to stop a runaway
        loop. Those requests are bounded by the batch size and still count against the day."""
        if counts_toward_run:
            self.spent += usage.total
        else:
            self.side_tokens += usage.total
        log.info(
            "structured %s",
            task,
            extra={"run_id": str(self.run_id), "role": self.role, "tokens": usage.total},
        )


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    run: Callable[[RunContext, Any], Awaitable[JsonObject]]
    effects: frozenset[Effect] = frozenset()
    scope: Scope = "recruiter"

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


# Input fields that name a row, and the table each must be found in for the run's recruiter.
OWNED_IDS: dict[str, tuple[type[Any], str]] = {
    "search_id": (Search, "search"),
    "candidate_id": (Candidate, "candidate"),
    "person_id": (Person, "person"),
    "message_id": (Message, "message"),
    "reply_id": (Message, "reply"),
    "decision_id": (Decision, "decision"),
    "candidate_ids": (Candidate, "candidate"),
    "decision_ids": (Decision, "decision"),
}


async def check_owner(ctx: RunContext, args: BaseModel) -> None:
    """Every id in a tool's input names a row of the run's recruiter. Raises `ToolFailed`."""
    for name, (table, noun) in OWNED_IDS.items():
        raw = getattr(args, name, None)
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            try:
                row_id = uuid.UUID(str(value).strip())
            except ValueError:
                raise ToolFailed(f"{value} isn't a {noun} id.") from None
            found = await ctx.session.scalar(
                select(table.id).where(table.id == row_id, table.user_id == ctx.user.id)
            )
            if found is None:
                raise ToolFailed(f"There's no {noun} {value}.")


async def check_scope(ctx: RunContext, tool: Tool, args: BaseModel) -> None:
    """The run has what the tool needs, and it belongs to the run's recruiter."""
    if ctx.search is not None and ctx.search.user_id != ctx.user.id:
        raise ToolFailed("This run's search belongs to someone else.")
    if tool.scope in ("search", "candidate") and ctx.search is None:
        raise ToolFailed(
            "This needs a search, and this conversation has none. Open the search it's about, "
            "or paste a job description first."
        )
    if tool.scope == "candidate":
        if ctx.candidate_id is None:
            raise ToolFailed("This needs a candidate, and this run isn't about one.")
        named = getattr(args, "candidate_id", None)
        if named and str(named).strip() != str(ctx.candidate_id):
            raise ToolFailed("This run is about another candidate.")
    await check_owner(ctx, args)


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
        await check_scope(ctx, tool, parsed)
        if "spend" in tool.effects:
            from app.agents import credits

            # Outside the tool's savepoint: the proposal it may write stays when it refuses.
            await credits.ensure(ctx)
        async with ctx.session.begin_nested():
            result = await tool.run(ctx, parsed)
    except ToolFailed as e:
        return ToolResult(call.id, {"error": str(e)}, True)
    except Exception as e:
        # A bug, not a refusal: the model hears about it, and so do the logs and Sentry.
        log.exception("tool %s failed in a %s run", call.name, ctx.role)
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
    retries: int = 0,
) -> AsyncIterator[RunEvent]:
    """Run one role to completion, yielding text deltas, cards and status lines as they happen
    and a `RunFinished` last. Writes the trace to `log` in `ctx.session`. Commits only after a
    step's tools have run, and only when `ctx.commit_steps` is set. A model call that fails
    before it streams anything is tried again, up to `retries` times in the run."""
    by_name = {t.name: t for t in tools}
    history = list(history)
    deadline = _Deadline(seconds)
    tokens = 0
    # What the budget counts (`Usage.weighted`); `tokens` is the full count for the day.
    budget_used = 0
    retried = 0
    steps = 0
    status: RunStatus = "max_steps"
    final_text = ""
    error: str | None = None
    # The run's ledger row, once a committed step has written it.
    ledger: Activity | None = None

    async def step_log(turn: LLMTurn, calls: list[dict[str, Any]]) -> None:
        log.info(
            "run step",
            extra={
                "run_id": str(ctx.run_id),
                "role": ctx.role,
                "step": steps,
                "stop_reason": turn.stop_reason,
                "text": _summary(turn.text),
                "tools": calls,
                "tokens": turn.usage.total,
            },
        )

    try:
        for _ in range(max_steps):
            if deadline.passed():
                status = "timeout"
                break
            turn: LLMTurn | None = None
            while True:
                streamed = False
                stream = ctx.llm.stream(system=system, history=history, tools=tools, effort=effort)
                try:
                    try:
                        while (item := await _next(stream, deadline)) is not None:
                            if isinstance(item, TextDelta):
                                if item.text:
                                    streamed = True
                                    yield item
                            else:
                                turn = item.turn
                    finally:
                        close = getattr(stream, "aclose", None)
                        if close is not None:
                            await close()
                except LLMError as e:
                    if streamed or retried >= retries or deadline.left() <= RETRY_DELAY:
                        raise
                    retried += 1
                    log.warning(
                        "model call failed, trying again: %s",
                        e,
                        extra={"run_id": str(ctx.run_id), "role": ctx.role},
                    )
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                break
            if turn is None:
                raise LLMError("The model's reply ended before it finished.")
            steps += 1
            tokens += turn.usage.total
            budget_used += turn.usage.weighted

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
            if budget_used > token_budget:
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
            budget_used += ctx.spent
            ctx.spent = 0
            await step_log(turn, calls)
            history.append(ToolResults(results))
            if ctx.commit_steps:
                ledger = await _keep_ledger(ctx, ledger, "running", steps, tokens, None)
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

    await _keep_ledger(ctx, ledger, status, steps, tokens, error)
    yield RunFinished(ctx.run_id, status, final_text, tokens, steps, error)


async def _keep_ledger(
    ctx: RunContext,
    row: Activity | None,
    status: RunStatus | Literal["running"],
    steps: int,
    tokens: int,
    error: str | None,
) -> Activity:
    """Write the run's `run.finished` row, or bring the one an earlier step wrote up to date."""
    data: dict[str, Any] = {
        "role": ctx.role,
        "status": status,
        "steps": steps,
        "tokens": max(0, tokens + ctx.side_tokens - ctx.child_tokens),
        "credits": ctx.credits,
        "error": error,
        **({"parent_run_id": str(ctx.parent_run_id)} if ctx.parent_run_id else {}),
        # Copies: the run goes on changing its inputs in place after this step.
        **{k: copy.deepcopy(ctx.inputs[k]) for k in ctx.carry if k in ctx.inputs},
    }
    if row is None:
        return await record(
            ctx.session,
            user_id=ctx.user.id,
            actor="parley",
            verb=RUN_FINISHED,
            search_id=ctx.search.id if ctx.search is not None else None,
            run_id=ctx.run_id,
            data=data,
        )
    # A new dict, so the JSONB column is seen as changed.
    row.data = data
    await ctx.session.flush()
    return row


# --- the daily cap ---------------------------------------------------------------------------


async def daily_tokens(
    session: AsyncSession, user: User, tz: str, now: datetime | None = None
) -> int:
    """Tokens the recruiter's runs spent today, in their time zone."""
    return await tokens_today(session, user.id, tz, now=now)
