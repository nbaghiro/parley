"""The agent loop as a pure state machine (`.docs/agent-runtime.md` section 4).

The neutral conversation model (`UserText`, `AssistantTurn`, `ToolResults`) and the loop's rules
live here, with no I/O: `step(state, input, limits)` takes what just happened and returns the
next state and one command for the driver (`app.agents.runtime.run_agent`) to carry out. The
driver calls the model, runs tools, logs, commits and keeps the deadline; this module decides
what comes next and keeps the counts.

A run goes: `CallModel`, then for a turn with tool calls one `RunTool` per call and an
`EndStep`, then `CallModel` again, until a `Finish`. A turn ends the run instead of running its
tools when the model refused, answered with text only, was cut off at `max_tokens` or at the
context window (`model_context_window_exceeded`; a tool input cut off there can still parse), or
the run's budget is spent. A cut-off ends the run as
an error whether the turn held tool calls or only text, since text cut off there is unfinished.
Tokens the run's tools spent on their own model requests arrive with each input (`spent`) and
count like the model's own.
"""

from dataclasses import dataclass, field, replace
from typing import Any, Literal

from app.tables import Json

# Tool results, which tests and the fake model still read back deeply.
JsonObject = dict[str, Any]
StopReason = Literal[
    "end_turn",
    "tool_use",
    "max_tokens",
    "stop_sequence",
    "refusal",
    "pause_turn",
    "compaction",
    "model_context_window_exceeded",
]
RunStatus = Literal["done", "error", "over_budget", "timeout", "max_steps", "refused"]
CUT_OFF = "The reply was cut off before it finished."
# The turn stopped at the output limit or at the model's context window: what it wrote is
# unfinished, so the run ends as an error, never as done.
CUT_OFF_REASONS: frozenset[StopReason] = frozenset({"max_tokens", "model_context_window_exceeded"})


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: Json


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


@dataclass(frozen=True)
class LLMTurn:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    stop_reason: StopReason = "end_turn"
    raw: list[JsonObject] | None = None


@dataclass(frozen=True)
class Limits:
    max_steps: int
    token_budget: int


@dataclass(frozen=True)
class State:
    history: tuple[Msg, ...]
    steps: int = 0
    # The full count, for the day's allowance.
    tokens: int = 0
    # What the budget counts (`Usage.weighted`).
    budget_used: int = 0
    turn: LLMTurn | None = None
    results: tuple[ToolResult, ...] = ()


def start(history: list[Msg]) -> State:
    return State(history=tuple(history))


@dataclass(frozen=True)
class Start:
    spent: int = 0


@dataclass(frozen=True)
class ModelReplied:
    turn: LLMTurn
    spent: int = 0


@dataclass(frozen=True)
class ToolRan:
    result: ToolResult
    spent: int = 0


@dataclass(frozen=True)
class StepEnded:
    spent: int = 0


@dataclass(frozen=True)
class TimedOut:
    spent: int = 0


@dataclass(frozen=True)
class Failed:
    error: str
    spent: int = 0


Input = Start | ModelReplied | ToolRan | StepEnded | TimedOut | Failed


@dataclass(frozen=True)
class CallModel:
    history: tuple[Msg, ...]


@dataclass(frozen=True)
class RunTool:
    call: ToolCall


@dataclass(frozen=True)
class EndStep:
    """A turn's tools have all run: the driver logs the step and keeps the ledger."""

    turn: LLMTurn
    results: tuple[ToolResult, ...]


@dataclass(frozen=True)
class Finish:
    status: RunStatus
    text: str = ""
    error: str | None = None
    # The turn that ended the run, logged as a step that ran no tools.
    turn: LLMTurn | None = None


Command = CallModel | RunTool | EndStep | Finish


def _next_call(state: State, limits: Limits) -> tuple[State, Command]:
    if state.steps >= limits.max_steps:
        return state, Finish("max_steps")
    return state, CallModel(state.history)


def _replied(state: State, turn: LLMTurn, limits: Limits) -> tuple[State, Command]:
    state = replace(
        state,
        steps=state.steps + 1,
        tokens=state.tokens + turn.usage.total,
        budget_used=state.budget_used + turn.usage.weighted,
    )
    if turn.stop_reason == "refusal":
        return state, Finish("refused", turn.text, turn=turn)
    if turn.stop_reason in CUT_OFF_REASONS:
        return state, Finish("error", turn.text, error=CUT_OFF, turn=turn)
    if not turn.tool_calls:
        return state, Finish("done", turn.text, turn=turn)
    if state.budget_used > limits.token_budget:
        return state, Finish("over_budget", turn=turn)
    state = replace(
        state,
        history=(*state.history, AssistantTurn(turn.text, turn.tool_calls, turn.raw)),
        turn=turn,
        results=(),
    )
    return state, RunTool(turn.tool_calls[0])


def _tool_ran(state: State, result: ToolResult) -> tuple[State, Command]:
    turn = state.turn
    assert turn is not None
    results = (*state.results, result)
    if len(results) < len(turn.tool_calls):
        return replace(state, results=results), RunTool(turn.tool_calls[len(results)])
    state = replace(
        state,
        history=(*state.history, ToolResults(list(results))),
        turn=None,
        results=(),
    )
    return state, EndStep(turn, results)


def step(state: State, event: Input, limits: Limits) -> tuple[State, Command]:
    """The next state, and what the driver does next."""
    state = replace(
        state, tokens=state.tokens + event.spent, budget_used=state.budget_used + event.spent
    )
    match event:
        case Start() | StepEnded():
            return _next_call(state, limits)
        case ModelReplied(turn=turn):
            return _replied(state, turn, limits)
        case ToolRan(result=result):
            return _tool_ran(state, result)
        case TimedOut():
            return state, Finish("timeout")
        case Failed(error=error):
            return state, Finish("error", error=error)
