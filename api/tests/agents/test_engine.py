"""The agent loop's rules, on the pure state machine (`app.agents.engine`): no model, no tools,
no database. What the driver does with each command is covered in test_runtime."""

from app.agents import engine
from app.agents.engine import (
    AssistantTurn,
    CallModel,
    EndStep,
    Failed,
    Finish,
    Limits,
    LLMTurn,
    ModelReplied,
    RunTool,
    StepEnded,
    StopReason,
    TimedOut,
    ToolCall,
    ToolRan,
    ToolResult,
    ToolResults,
    Usage,
    UserText,
)

LIMITS = Limits(max_steps=3, token_budget=1_000)
SMALL = Usage(input_tokens=10, output_tokens=20)


def turn(
    *names: str, text: str = "", usage: Usage = SMALL, stop_reason: StopReason = "tool_use"
) -> LLMTurn:
    calls = [ToolCall(id=f"call_{n}", name=n, input={"n": n}) for n in names]
    return LLMTurn(text=text, tool_calls=calls, usage=usage, stop_reason=stop_reason)


def started() -> tuple[engine.State, engine.Command]:
    return engine.step(engine.start([UserText("Go")]), engine.Start(), LIMITS)


def test_a_run_starts_by_calling_the_model_with_the_history() -> None:
    state, command = started()
    assert command == CallModel((UserText("Go"),))
    assert state.steps == 0


def test_a_text_answer_finishes_the_run() -> None:
    state, _ = started()
    answer = turn(text="Done.", stop_reason="end_turn")
    state, command = engine.step(state, ModelReplied(answer), LIMITS)
    assert command == Finish("done", "Done.", turn=answer)
    assert (state.steps, state.tokens, state.budget_used) == (1, 30, 30)


def test_each_tool_call_runs_in_order_and_the_results_go_back_in_one_message() -> None:
    state, _ = started()
    asked = turn("read", "write", text="Let me look.")
    state, command = engine.step(state, ModelReplied(asked), LIMITS)
    assert command == RunTool(asked.tool_calls[0])
    first = ToolResult("call_read", {"ok": True})
    state, command = engine.step(state, ToolRan(first), LIMITS)
    assert command == RunTool(asked.tool_calls[1])
    second = ToolResult("call_write", {"error": "No."}, is_error=True)
    state, command = engine.step(state, ToolRan(second), LIMITS)
    assert command == EndStep(asked, (first, second))
    state, command = engine.step(state, StepEnded(), LIMITS)
    assert command == CallModel(
        (
            UserText("Go"),
            AssistantTurn("Let me look.", asked.tool_calls),
            ToolResults([first, second]),
        )
    )
    assert state.steps == 1


def test_tokens_spent_outside_the_turns_count_toward_the_run_and_the_budget() -> None:
    # A summary folded before the run, then a tool's own model request.
    state, _ = engine.step(engine.start([UserText("Go")]), engine.Start(spent=100), LIMITS)
    state, _ = engine.step(state, ModelReplied(turn("parse")), LIMITS)
    state, _ = engine.step(state, ToolRan(ToolResult("call_parse", {}), spent=500), LIMITS)
    assert (state.tokens, state.budget_used) == (630, 630)
    # Counted even when the run then ends without running anything else.
    state, command = engine.step(state, TimedOut(spent=7), LIMITS)
    assert command == Finish("timeout")
    assert state.tokens == 637


def test_cache_reads_count_a_tenth_toward_the_budget_and_fully_toward_the_day() -> None:
    state, _ = started()
    cached = Usage(input_tokens=100, cache_read_input_tokens=5_000)
    state, command = engine.step(state, ModelReplied(turn("read", usage=cached)), LIMITS)
    assert isinstance(command, RunTool)
    assert (state.tokens, state.budget_used) == (5_100, 600)


def test_a_turn_over_the_budget_runs_no_tools() -> None:
    state, _ = started()
    big = turn("write", usage=Usage(input_tokens=2_000))
    _, command = engine.step(state, ModelReplied(big), LIMITS)
    assert command == Finish("over_budget", turn=big)


def test_refused_and_cut_off_turns_run_no_tools() -> None:
    state, _ = started()
    refused = turn("write", text="I can't.", stop_reason="refusal")
    _, command = engine.step(state, ModelReplied(refused), LIMITS)
    assert command == Finish("refused", "I can't.", turn=refused)
    cut = turn("write", stop_reason="max_tokens")
    _, command = engine.step(state, ModelReplied(cut), LIMITS)
    assert command == Finish("error", error=engine.CUT_OFF, turn=cut)
    # A text-only answer cut off mid-sentence is a cut-off too, not a finished reply.
    said = turn(text="Maya replied and", stop_reason="max_tokens")
    _, command = engine.step(state, ModelReplied(said), LIMITS)
    assert command == Finish("error", "Maya replied and", error=engine.CUT_OFF, turn=said)
    # So is a turn that stopped at the context window.
    full = turn(text="Maya replied and", stop_reason="model_context_window_exceeded")
    _, command = engine.step(state, ModelReplied(full), LIMITS)
    assert command == Finish("error", "Maya replied and", error=engine.CUT_OFF, turn=full)


def test_the_run_stops_after_its_last_step() -> None:
    state, _ = started()
    for _ in range(LIMITS.max_steps):
        state, command = engine.step(state, ModelReplied(turn("read")), LIMITS)
        state, command = engine.step(state, ToolRan(ToolResult("call_read", {})), LIMITS)
        state, command = engine.step(state, StepEnded(), LIMITS)
    assert command == Finish("max_steps")
    assert state.steps == LIMITS.max_steps


def test_a_failure_ends_the_run_with_its_error() -> None:
    state, _ = started()
    _, command = engine.step(state, Failed("LLMError: unreachable"), LIMITS)
    assert command == Finish("error", error="LLMError: unreachable")
