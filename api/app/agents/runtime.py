"""The agent runtime (`.docs/agent-runtime.md` section 4).

A *run* is one role (Planner, Sourcer or Writer) working on one trigger: the model gets the
role's tools, the runtime executes each tool it asks for, sends the results back in one user
message, and loops until the model stops or a limit trips.

- **Limits per run:** `MAX_STEPS` model turns, `RUN_TOKEN_BUDGET` tokens and `RUN_SECONDS` of
  wall time. A run that hits one stops before the next turn's tools run.
- **Daily cap:** each recruiter may spend `settings.daily_tokens` per day in their time zone
  (`app.activity.tokens_today`), summed from the `run.finished` rows (runs, and reply readings)
  and the Guard's `message.guarded` rows. Callers check it before a run.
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
  (`RunInputs.progress`).
- **Tools** take a Pydantic model as input. Its JSON schema is what the model sees (sent with
  `strict: true`), and every input is validated against it before the tool runs, because
  streamed tool input can arrive truncated. Each tool runs in a savepoint, so a failed write
  rolls back that tool and not the run.

The loop's rules are the pure state machine in `app.agents.engine`, which also holds the
neutral conversation model (`UserText`, `AssistantTurn`, `ToolResults`); `run_agent` drives it,
calling the model, running the tools, keeping the deadline and writing the trace and the ledger.
`app.agents.claude.ClaudeLLM` translates the conversation to the Messages API, and
`app.agents.fake.FakeLLM` scripts it for tests and the end-to-end stack. Nothing here imports the
Anthropic SDK.
"""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.activity import RUN_FINISHED, record
from app.agents import engine
from app.agents.engine import (
    JsonObject,
    LLMTurn,
    Msg,
    RunStatus,
    ToolCall,
    ToolResult,
    Usage,
)
from app.providers.people import PersonHit
from app.shapes import CardRef, FileRef
from app.tables import Activity, Candidate, Decision, Json, Message, Person, Search, User

log = logging.getLogger("parley.agents")

MAX_STEPS = 12
RUN_TOKEN_BUDGET = 50_000
RUN_SECONDS = 90.0
# Seconds before a chat turn tries again a model call that failed before it streamed anything.
RETRY_DELAY = 1.0

Effort = Literal["low", "medium", "high", "xhigh", "max"]
# What a tool does beyond computing its result. A tool with none only shows a card or makes a
# structured call whose result the caller writes.
Effect = Literal["read", "write", "signal", "external", "spend"]
# What a tool needs the run to be about: any run of the recruiter's, a search, or one candidate.
Scope = Literal["recruiter", "search", "candidate"]


@dataclass(frozen=True)
class SystemBlock:
    """One part of the system prompt. `cache` puts a cache breakpoint after it."""

    text: str
    cache: bool = False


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

    data: Json
    usage: Usage


class LLMError(Exception):
    """The model couldn't be reached or answered with something unusable. `retryable` is False
    for an answer that fails the same way every time (a 4xx other than 408, 409 and 429: a
    schema the API can't compile, a changed thinking prefix), which isn't asked again."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


def retryable_status(status: int) -> bool:
    """Whether a model API answer with this status may work if asked again: a timeout, a
    conflict, a rate limit or the provider's own failure."""
    return status in (408, 409, 429) or status >= 500


class AgentLLM(Protocol):
    def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence["AnyTool"],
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


@dataclass(frozen=True)
class CardAdded:
    type: str
    ref: str


@dataclass(frozen=True)
class StatusLine:
    text: str


@dataclass
class RunInputs:
    """What triggered the run, for the tools that need it."""

    # A chat turn: the recruiter's latest message with its files' text (`write_brief` reads
    # it), the files' text alone (a brief's source), the files and the message as written.
    text: str = ""
    source_text: str = ""
    files: list[FileRef] = field(default_factory=list)
    body: str = ""
    # A Writer run that rewrites one draft in place, and whether its answer can go alone.
    rewrite: uuid.UUID | None = None
    confident: bool = False
    # A sourcing round: its key, whether it (or an earlier attempt) searched People Data Labs,
    # the outcome per candidate it scored, the credit proposals it asked, and what the search
    # found that hasn't been added yet. `no_match` is a search PDL answered with nobody, and
    # `pdl_out_of_credits` one it refused because Parley's account had no credits left.
    round: str | None = None
    searched: bool = False
    searched_before: bool = False
    scored: dict[str, str] = field(default_factory=dict)
    proposals: list[str] = field(default_factory=list)
    hits: dict[str, PersonHit] = field(default_factory=dict)
    no_match: bool = False
    pdl_out_of_credits: bool = False
    # Seconds this run has waited out People Data Labs' rate limit (`sourcer.RATE_BUDGET`).
    rate_waited: float = 0.0

    def progress(self) -> Json:
        """A sourcing round's progress, copied onto its ledger row at each committed step, so
        an activity retried after this run died can carry on from it."""
        if self.round is None:
            return {}
        out: Json = {"round": self.round, "searched": self.searched}
        if self.scored:
            out["scored"] = dict(self.scored)
        if self.proposals:
            out["proposals"] = list(self.proposals)
        return out


@dataclass
class RunContext:
    """What a tool can see and touch during a run."""

    session: AsyncSession
    user: User
    search: Search | None
    run_id: uuid.UUID
    role: str
    llm: "AgentLLM"
    inputs: RunInputs = field(default_factory=RunInputs)
    # Cards the run adds to its reply, in order, and events waiting to be streamed.
    cards: list[CardRef] = field(default_factory=list)
    pending: list[CardAdded | StatusLine] = field(default_factory=list)
    # Set when `pending` gains an event, so the loop streams it while the tool is still working
    # (a status line such as "Filling in Maya's profile" is only useful while it's true).
    woken: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    # Tokens spent on the run's own model requests outside its turns (brief parsing, the
    # thread's summary) that the loop hasn't counted yet.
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
    # People the run has looked for an address for (`find_email`), found or not.
    looked_up: set[uuid.UUID] = field(default_factory=set)

    def note_change(self, search: Search, line: str) -> None:
        lines = self.changed.setdefault(search.id, [])
        if line not in lines:
            lines.append(line)

    def charge(self, credits: int) -> None:
        self.credits += max(0, credits)

    def show(self, card_type: str, ref: str) -> None:
        card = CardRef(type=card_type, ref=ref)
        if card not in self.cards:
            self.cards.append(card)
            self.pending.append(CardAdded(card_type, ref))
            self.woken.set()

    def status(self, text: str) -> None:
        self.pending.append(StatusLine(text))
        self.woken.set()

    async def spend(self, task: str, usage: Usage, *, counts_toward_run: bool = True) -> None:
        """Count one of the run's own model requests (structured output) against the run's
        budget and the day's allowance (through the run's `run.finished` row).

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

    def take_spent(self) -> int:
        spent, self.spent = self.spent, 0
        return spent


@dataclass(frozen=True)
class Bound:
    """A tool call whose input passed the tool's model, ready to run."""

    args: BaseModel
    run: Callable[[RunContext], Awaitable[JsonObject]]


class AnyTool(Protocol):
    """A tool of any input model, as roles, the runtime and the model clients hold them."""

    @property
    def name(self) -> str: ...
    @property
    def description(self) -> str: ...
    @property
    def effects(self) -> frozenset[Effect]: ...
    @property
    def scope(self) -> Scope: ...
    def schema(self) -> JsonObject: ...
    def bind(self, raw: Json) -> Bound:
        """The call with its input validated. Raises `ValidationError`."""
        ...


@dataclass(frozen=True)
class Tool[I: BaseModel]:
    name: str
    description: str
    input_model: type[I]
    run: Callable[[RunContext, I], Awaitable[JsonObject]]
    effects: frozenset[Effect] = frozenset()
    scope: Scope = "recruiter"

    def schema(self) -> JsonObject:
        return self.input_model.model_json_schema()

    def bind(self, raw: Json) -> Bound:
        args = self.input_model.model_validate(raw)
        return Bound(args, lambda ctx: self.run(ctx, args))


class ToolFailed(Exception):
    """A tool refusing its input with a message the model can act on."""


@dataclass(frozen=True)
class RunFinished:
    run_id: uuid.UUID
    status: RunStatus
    text: str
    tokens: int
    steps: int
    error: str | None = None


RunEvent = TextDelta | CardAdded | StatusLine | RunFinished


def _summary(value: object, limit: int = 300) -> str:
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


Owned = type[Search] | type[Candidate] | type[Person] | type[Message] | type[Decision]
About = InstrumentedAttribute[uuid.UUID] | InstrumentedAttribute[uuid.UUID | None]

# Input fields that name a row: the table each must be found in for the run's recruiter, and the
# column that says which candidate the row is about (None for rows about no one candidate).
OWNED_IDS: dict[str, tuple[Owned, str, About | None]] = {
    "search_id": (Search, "search", None),
    "candidate_id": (Candidate, "candidate", Candidate.id),
    "person_id": (Person, "person", None),
    "message_id": (Message, "message", Message.candidate_id),
    "reply_id": (Message, "reply", Message.candidate_id),
    "decision_id": (Decision, "decision", Decision.candidate_id),
    "candidate_ids": (Candidate, "candidate", Candidate.id),
    "decision_ids": (Decision, "decision", Decision.candidate_id),
}


async def _owned_id(
    ctx: RunContext,
    table: Owned,
    noun: str,
    about: About | None,
    value: str,
) -> str:
    if not value.strip():
        return ""
    try:
        row_id = uuid.UUID(value.strip())
    except ValueError:
        raise ToolFailed(f"{value} isn't a {noun} id.") from None
    found = await ctx.session.execute(
        select(table.id, about if about is not None else table.id).where(
            table.id == row_id, table.user_id == ctx.user.id
        )
    )
    row = found.first()
    if row is None:
        raise ToolFailed(f"There's no {noun} {value}.")
    if about is not None and ctx.candidate_id is not None and row[1] != ctx.candidate_id:
        if noun == "candidate":
            raise ToolFailed("This run is about another candidate.")
        raise ToolFailed(f"That {noun} is about another candidate, and this run is about one.")
    return str(row_id)


async def check_owner(ctx: RunContext, args: BaseModel) -> None:
    """Every id in a tool's input names a row of the run's recruiter and, in a run about one
    candidate, a row about that candidate. Each id is rewritten in its canonical form, so the
    tool parses the id that was checked. Raises `ToolFailed`."""
    for name, (table, noun, about) in OWNED_IDS.items():
        raw = getattr(args, name, None)
        if isinstance(raw, str):
            setattr(args, name, await _owned_id(ctx, table, noun, about, raw))
        elif isinstance(raw, list):
            setattr(args, name, [await _owned_id(ctx, table, noun, about, str(v)) for v in raw])


async def check_scope(ctx: RunContext, tool: AnyTool, args: BaseModel) -> None:
    """The run has what the tool needs, and it belongs to the run's recruiter."""
    if ctx.search is not None and ctx.search.user_id != ctx.user.id:
        raise ToolFailed("This run's search belongs to someone else.")
    if tool.scope in ("search", "candidate") and ctx.search is None:
        raise ToolFailed(
            "This needs a search, and this conversation has none. Open the search it's about, "
            "or paste a job description first."
        )
    if tool.scope == "candidate" and ctx.candidate_id is None:
        raise ToolFailed("This needs a candidate, and this run isn't about one.")
    await check_owner(ctx, args)


async def _refresh(ctx: RunContext) -> None:
    """Re-read the run's recruiter and search before each tool: a run can last minutes, and its
    gate, credit and status checks have to see the rules and the status as they are now, not
    as they were when it started."""
    await ctx.session.flush()
    user = await ctx.session.get(User, ctx.user.id, populate_existing=True)
    if user is None:
        raise ToolFailed("This account no longer exists.")
    ctx.user = user
    if ctx.search is not None:
        search = await ctx.session.get(Search, ctx.search.id, populate_existing=True)
        if search is None:
            raise ToolFailed("This search no longer exists.")
        ctx.search = search


async def _run_tool(ctx: RunContext, by_name: dict[str, AnyTool], call: ToolCall) -> ToolResult:
    tool = by_name.get(call.name)
    if tool is None:
        return ToolResult(call.id, {"error": f"There is no tool called {call.name}."}, True)
    try:
        bound = tool.bind(call.input)
    except ValidationError as e:
        errors = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}" for err in e.errors()
        )
        return ToolResult(call.id, {"error": f"The input didn't match the schema: {errors}"}, True)
    try:
        await _refresh(ctx)
        await check_scope(ctx, tool, bound.args)
        if "spend" in tool.effects:
            from app.agents import credits

            # Outside the tool's savepoint: the proposal it may write stays when it refuses.
            await credits.ensure(ctx)
        async with ctx.session.begin_nested():
            result = await bound.run(ctx)
    except ToolFailed as e:
        return ToolResult(call.id, {"error": str(e)}, True)
    except Exception as e:
        # A bug, not a refusal: the model hears about it, and so do the logs and Sentry.
        log.exception("tool %s failed in a %s run", call.name, ctx.role)
        return ToolResult(call.id, {"error": f"{type(e).__name__}: {e}"}, True)
    return ToolResult(call.id, result)


async def _run_tool_streaming(
    ctx: RunContext, by_name: dict[str, AnyTool], call: ToolCall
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


async def _call_model(
    ctx: RunContext,
    deadline: _Deadline,
    *,
    system: list[SystemBlock],
    history: list[Msg],
    tools: Sequence[AnyTool],
    effort: Effort,
) -> AsyncGenerator[TextDelta | TurnDone]:
    """One model turn, streaming its text, then the finished turn if the stream gave one.
    Raises `LLMError`."""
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
    if turn is not None:
        yield TurnDone(turn)


def _step_log(
    ctx: RunContext, steps: int, turn: LLMTurn, calls: list[dict[str, str | bool]]
) -> None:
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


async def run_agent(
    ctx: RunContext,
    *,
    system: list[SystemBlock],
    history: list[Msg],
    tools: Sequence[AnyTool],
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
    limits = engine.Limits(max_steps=max_steps, token_budget=token_budget)
    deadline = _Deadline(seconds)
    retried = 0
    # The run's ledger row, once a committed step has written it.
    ledger: Activity | None = None
    state, command = engine.step(engine.start(history), engine.Start(ctx.take_spent()), limits)

    while not isinstance(command, engine.Finish):
        event: engine.Input
        try:
            match command:
                case engine.CallModel() if deadline.passed():
                    event = engine.TimedOut(ctx.take_spent())
                case engine.CallModel(history=sent):
                    turn: LLMTurn | None = None
                    while True:
                        streamed = False
                        try:
                            async with contextlib.aclosing(
                                _call_model(
                                    ctx,
                                    deadline,
                                    system=system,
                                    history=list(sent),
                                    tools=tools,
                                    effort=effort,
                                )
                            ) as items:
                                async for item in items:
                                    if isinstance(item, TextDelta):
                                        streamed = True
                                        yield item
                                    else:
                                        turn = item.turn
                        except LLMError as e:
                            if (
                                not e.retryable
                                or streamed
                                or retried >= retries
                                or deadline.left() <= RETRY_DELAY
                            ):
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
                        # Outside the retry: a stream that ended without a turn isn't tried again.
                        raise LLMError("The model's reply ended before it finished.")
                    event = engine.ModelReplied(turn, ctx.take_spent())
                case engine.RunTool(call=call):
                    result: ToolResult | None = None
                    async with contextlib.aclosing(
                        _run_tool_streaming(ctx, by_name, call)
                    ) as running:
                        async for update in running:
                            if isinstance(update, ToolResult):
                                result = update
                            else:
                                yield update
                    assert result is not None
                    while ctx.pending:
                        yield ctx.pending.pop(0)
                    event = engine.ToolRan(result, ctx.take_spent())
                case engine.EndStep(turn=done, results=results):
                    calls: list[dict[str, str | bool]] = [
                        {
                            "name": c.name,
                            "input": _summary(c.input),
                            "result": _summary(r.content),
                            "error": r.is_error,
                        }
                        for c, r in zip(done.tool_calls, results, strict=True)
                    ]
                    _step_log(ctx, state.steps, done, calls)
                    if ctx.commit_steps:
                        ledger = await _keep_ledger(
                            ctx, ledger, "running", state.steps, state.tokens, None
                        )
                        await ctx.session.commit()
                    event = engine.StepEnded(ctx.take_spent())
        except TimeoutError:
            event = engine.TimedOut(ctx.take_spent())
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
            # A model that can't be reached is expected now and then and is shown to the
            # recruiter as a notice; anything else is a bug worth an error report.
            extra = {"run_id": str(ctx.run_id), "role": ctx.role, "steps": state.steps}
            if isinstance(e, LLMError):
                log.warning("agent run failed: %s", error, extra=extra)
            else:
                log.exception("agent run failed", extra=extra)
            event = engine.Failed(error, ctx.take_spent())
        state, command = engine.step(state, event, limits)

    if command.turn is not None:
        _step_log(ctx, state.steps, command.turn, [])
    await _keep_ledger(ctx, ledger, command.status, state.steps, state.tokens, command.error)
    yield RunFinished(
        ctx.run_id, command.status, command.text, state.tokens, state.steps, command.error
    )


async def _keep_ledger(
    ctx: RunContext,
    row: Activity | None,
    status: RunStatus | Literal["running"],
    steps: int,
    tokens: int,
    error: str | None,
) -> Activity:
    """Write the run's `run.finished` row, or bring the one an earlier step wrote up to date."""
    data: Json = {
        "role": ctx.role,
        "status": status,
        "steps": steps,
        "tokens": max(0, tokens + ctx.side_tokens - ctx.child_tokens),
        "credits": ctx.credits,
        "error": error,
        **({"parent_run_id": str(ctx.parent_run_id)} if ctx.parent_run_id else {}),
        **ctx.inputs.progress(),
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
