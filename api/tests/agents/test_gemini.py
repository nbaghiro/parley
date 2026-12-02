"""The Gemini adapter against recorded responses: request shape, the tool-call round trip with
thought signatures, structured output, usage and error mapping. Nothing calls the API."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any, Literal

import httpx2
import pytest
from google.genai import errors, types
from pydantic import BaseModel, Field

from app.agents.gemini import (
    MODEL,
    RAW_KEY,
    GeminiLLM,
    build_config,
    build_structured_config,
    contents_param,
    usage_from,
)
from app.agents.runtime import (
    AssistantTurn,
    LLMError,
    LLMTurn,
    Msg,
    RunContext,
    StreamItem,
    SystemBlock,
    TextDelta,
    Tool,
    ToolCall,
    ToolResult,
    ToolResults,
    TurnDone,
    UserText,
)

SIGNATURE = b"\x01\x02signature\xff"


class Filter(BaseModel):
    stage: Literal["sourced", "contacted", "replied"]
    min_fit: int | None = None


class LookupInput(BaseModel):
    name: str = Field(description="Full name")
    filter: Filter | None = None


async def _unused(ctx: RunContext, data: Any) -> dict[str, Any]:
    raise AssertionError


LOOKUP = Tool("lookup", "Look a candidate up.", LookupInput, _unused)


def chunk(
    parts: list[types.Part],
    *,
    finish: types.FinishReason | None = None,
    usage: types.GenerateContentResponseUsageMetadata | None = None,
) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=parts), finish_reason=finish)
        ],
        usage_metadata=usage,
    )


USAGE = types.GenerateContentResponseUsageMetadata(
    prompt_token_count=1000,
    cached_content_token_count=600,
    candidates_token_count=50,
    thoughts_token_count=120,
    tool_use_prompt_token_count=10,
    total_token_count=1180,
)

# A recorded tool turn: a thought, text in two chunks, then a function call carrying the
# thought signature Gemini wants back.
TOOL_TURN = [
    chunk([types.Part(text="Checking the pipeline", thought=True)]),
    chunk([types.Part(text="Let me ")]),
    chunk([types.Part(text="look.")]),
    chunk(
        [
            types.Part(
                function_call=types.FunctionCall(name="lookup", args={"name": "Priya Raman"}),
                thought_signature=SIGNATURE,
            )
        ],
        finish=types.FinishReason.STOP,
        usage=USAGE,
    ),
]


def with_stream(llm: GeminiLLM, responses: list[Any], seen: list[dict[str, Any]]) -> None:
    """Script `generate_content_stream`: each call takes the next entry, a list of chunks or an
    exception to raise."""

    async def generate_content_stream(**kwargs: Any) -> AsyncIterator[Any]:
        seen.append(kwargs)
        entry = responses.pop(0)
        if isinstance(entry, Exception):
            raise entry

        async def gen() -> AsyncIterator[Any]:
            for c in entry:
                yield c

        return gen()

    models = SimpleNamespace(generate_content_stream=generate_content_stream)
    llm._client = SimpleNamespace(aio=SimpleNamespace(models=models))  # type: ignore[assignment]


def with_generate(llm: GeminiLLM, responses: list[Any], seen: list[dict[str, Any]]) -> None:
    async def generate_content(**kwargs: Any) -> Any:
        seen.append(kwargs)
        entry = responses.pop(0)
        if isinstance(entry, Exception):
            raise entry
        return entry

    models = SimpleNamespace(generate_content=generate_content)
    llm._client = SimpleNamespace(aio=SimpleNamespace(models=models))  # type: ignore[assignment]


async def collect(llm: GeminiLLM, history: list[Msg]) -> list[StreamItem]:
    return [
        i
        async for i in llm.stream(
            system=[SystemBlock("base", cache=True), SystemBlock("brief", cache=True)],
            history=history,
            tools=[LOOKUP],
            effort="low",
        )
    ]


def test_the_request_declares_tools_and_thinking_and_turns_off_sdk_calling() -> None:
    config = build_config(
        system=[SystemBlock("base", cache=True), SystemBlock("brief")],
        tools=[LOOKUP],
        effort="medium",
    )
    assert config.system_instruction == "base\n\nbrief"
    assert config.thinking_config == types.ThinkingConfig(thinking_level=types.ThinkingLevel.MEDIUM)
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True
    assert config.tool_config is not None and config.tool_config.function_calling_config
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO
    assert config.tools is not None
    tool = config.tools[0]
    assert isinstance(tool, types.Tool) and tool.function_declarations is not None
    [declared] = tool.function_declarations
    assert declared.name == "lookup" and declared.description == "Look a candidate up."
    assert declared.parameters_json_schema == LookupInput.model_json_schema()
    assert build_config(system=[], tools=[], effort="low").tools is None


def test_gemini_2_models_take_a_thinking_budget() -> None:
    config = build_config(system=[], tools=[], effort="high", model="gemini-2.5-flash")
    assert config.thinking_config == types.ThinkingConfig(thinking_budget=8192)


def test_the_prefix_is_stable_between_requests() -> None:
    def make() -> str:
        return build_config(
            system=[SystemBlock("base", cache=True)], tools=[LOOKUP], effort="low"
        ).model_dump_json()

    assert make() == make()


async def test_a_tool_call_round_trips_with_its_thought_signature() -> None:
    llm = GeminiLLM(api_key="test-key-never-used")
    seen: list[dict[str, Any]] = []
    final = [chunk([types.Part(text="Priya replied; fit 87.")], finish=types.FinishReason.STOP)]
    with_stream(llm, [TOOL_TURN, final], seen)

    history: list[Msg] = [UserText("Where is Priya?")]
    items = await collect(llm, history)
    # Thoughts never reach the recruiter; the text streams as it arrives.
    assert [i.text for i in items if isinstance(i, TextDelta)] == ["Let me ", "look."]
    done = items[-1]
    assert isinstance(done, TurnDone)
    turn = done.turn
    assert turn.text == "Let me look." and turn.stop_reason == "tool_use"
    [call] = turn.tool_calls
    assert call.name == "lookup" and call.input == {"name": "Priya Raman"}
    assert call.id.startswith("call_")
    assert turn.raw is not None and all(RAW_KEY in block for block in turn.raw)
    assert seen[0]["model"] == MODEL

    history += [
        AssistantTurn(turn.text, turn.tool_calls, turn.raw),
        ToolResults([ToolResult(call.id, {"stage": "replied", "fit": 87})]),
    ]
    items = await collect(llm, history)
    last = items[-1]
    assert isinstance(last, TurnDone) and last.turn.stop_reason == "end_turn"

    contents: list[types.Content] = seen[1]["contents"]
    assert [c.role for c in contents] == ["user", "model", "user"]
    model_parts = contents[1].parts or []
    # The raw parts go back unchanged: the thought, the joined text and the signed call.
    assert model_parts[0].thought is True
    assert model_parts[1].text == "Let me look."
    assert model_parts[2].function_call is not None
    assert model_parts[2].function_call.id == call.id
    assert model_parts[2].thought_signature == SIGNATURE
    [answer] = contents[2].parts or []
    assert answer.function_response is not None
    assert answer.function_response.name == "lookup"
    assert answer.function_response.id == call.id
    assert answer.function_response.response == {"stage": "replied", "fit": 87}


def test_earlier_turns_and_errors_are_rebuilt_from_the_neutral_history() -> None:
    history: list[Msg] = [
        UserText("one"),
        UserText("two"),
        # From the thread, or from another provider: no Gemini parts to replay.
        AssistantTurn(
            "Looking.",
            [ToolCall("c1", "lookup", {"name": "Daniel"})],
            raw=[{"type": "text", "text": "Looking."}],
        ),
        ToolResults([ToolResult("c1", {"message": "no such person"}, is_error=True)]),
    ]
    contents = contents_param(history)
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert [p.text for p in contents[0].parts or []] == ["one", "two"]
    model_parts = contents[1].parts or []
    assert model_parts[0].text == "Looking."
    assert model_parts[1].function_call == types.FunctionCall(
        id="c1", name="lookup", args={"name": "Daniel"}
    )
    response = (contents[2].parts or [])[0].function_response
    assert response is not None and response.name == "lookup"
    assert response.response == {"error": {"message": "no such person"}}


def test_usage_counts_cache_reads_and_thinking() -> None:
    usage = usage_from(USAGE)
    assert usage.input_tokens == 410
    assert usage.cache_read_input_tokens == 600
    assert usage.output_tokens == 170
    assert usage.total == 1180
    assert usage_from(None).total == 0


async def test_finish_reasons_map_to_the_runtime_stop_reasons() -> None:
    llm = GeminiLLM(api_key="test-key-never-used")
    seen: list[dict[str, Any]] = []
    with_stream(
        llm,
        [
            [chunk([types.Part(text="I can't help")], finish=types.FinishReason.SAFETY)],
            [chunk([types.Part(text="cut")], finish=types.FinishReason.MAX_TOKENS)],
            [chunk([], finish=types.FinishReason.MALFORMED_FUNCTION_CALL)],
        ],
        seen,
    )
    turns: list[LLMTurn] = []
    for _ in range(2):
        done = (await collect(llm, [UserText("x")]))[-1]
        assert isinstance(done, TurnDone)
        turns.append(done.turn)
    assert [t.stop_reason for t in turns] == ["refusal", "max_tokens"]
    with pytest.raises(LLMError):
        await collect(llm, [UserText("x")])


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.ServerError(503, {"error": {"message": "overloaded"}}), "status 503"),
        (errors.ClientError(429, {"error": {"message": "quota"}}), "rate limited"),
        (errors.ClientError(400, {"error": {"message": "bad schema"}}), "status 400"),
        (httpx2.ConnectError("refused"), "couldn't reach"),
    ],
)
async def test_errors_become_llm_errors(error: Exception, message: str) -> None:
    llm = GeminiLLM(api_key="test-key-never-used")
    seen: list[dict[str, Any]] = []
    with_stream(llm, [error], seen)
    with pytest.raises(LLMError, match=message):
        await collect(llm, [UserText("x")])
    with_generate(llm, [error], seen)
    with pytest.raises(LLMError, match=message):
        await llm.structured(name="x", system="s", user="u", schema=Filter, effort="low")


async def test_structured_reads_json_and_checks_the_finish_reason() -> None:
    llm = GeminiLLM(api_key="test-key-never-used")
    seen: list[dict[str, Any]] = []
    with_generate(
        llm,
        [
            chunk(
                [
                    types.Part(text="weighing it", thought=True),
                    types.Part(text='{"stage": "replied", "min_fit": 80}'),
                ],
                finish=types.FinishReason.STOP,
                usage=types.GenerateContentResponseUsageMetadata(
                    prompt_token_count=1200, candidates_token_count=300
                ),
            ),
            chunk([], finish=types.FinishReason.SAFETY),
            chunk([types.Part(text='{"stage": ')], finish=types.FinishReason.MAX_TOKENS),
            chunk([types.Part(text="not json")], finish=types.FinishReason.STOP),
            chunk([types.Part(text="[1, 2]")], finish=types.FinishReason.STOP),
        ],
        seen,
    )
    args: dict[str, Any] = dict(name="x", system="sys", user="u", schema=Filter, effort="low")
    answer = await llm.structured(**args)
    assert answer.data == {"stage": "replied", "min_fit": 80}
    assert answer.usage.total == 1500
    config: types.GenerateContentConfig = seen[0]["config"]
    assert seen[0]["contents"] == "u"
    assert config.system_instruction == "sys"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == Filter.model_json_schema()
    assert config.thinking_config == types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    for message in ("declined", "cut off", "valid JSON", "JSON object"):
        with pytest.raises(LLMError, match=message):
            await llm.structured(**args)


def test_the_structured_config_matches_the_schema() -> None:
    config = build_structured_config(system="s", schema=LookupInput, effort="high")
    assert config.response_json_schema == LookupInput.model_json_schema()
    assert config.thinking_config == types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)


async def test_a_blocked_prompt_is_a_refusal() -> None:
    llm = GeminiLLM(api_key="test-key-never-used")
    blocked = types.GenerateContentResponse(
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        )
    )
    seen: list[dict[str, Any]] = []
    with_stream(llm, [[blocked]], seen)
    done = (await collect(llm, [UserText("x")]))[-1]
    assert isinstance(done, TurnDone) and done.turn.stop_reason == "refusal"
    with_generate(llm, [blocked], seen)
    with pytest.raises(LLMError, match="declined"):
        await llm.structured(name="x", system="s", user="u", schema=Filter, effort="low")
