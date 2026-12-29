"""The Gemini adapter through the real SDK against recorded answers (an `httpx` mock
transport): request shape, the tool-call round trip with thought signatures, structured output,
usage and error mapping, and a chat running on Gemini end to end. Nothing calls the API."""

import json
from typing import Any, Literal

import httpx2
import pytest
from fastapi import FastAPI
from google import genai
from google.genai import types
from httpx import AsyncClient
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.engine import (
    AssistantTurn,
    JsonObject,
    LLMTurn,
    Msg,
    ToolCall,
    ToolResult,
    ToolResults,
    UserText,
)
from app.agents.gemini import (
    RAW_KEY,
    GeminiLLM,
    build_config,
    build_structured_config,
    contents_param,
    usage_from,
)
from app.agents.llm import get_llm, llm_for
from app.agents.runtime import (
    LLMError,
    RunContext,
    StreamItem,
    SystemBlock,
    TextDelta,
    Tool,
    TurnDone,
)
from app.settings import GEMINI_MODEL, get_settings
from app.tables import Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in, text_of

SIGNATURE = b"\x01\x02signature\xff"


class Filter(BaseModel):
    stage: Literal["sourced", "contacted", "replied"]
    min_fit: int | None = None


class LookupInput(BaseModel):
    name: str = Field(description="Full name")
    filter: Filter | None = None


async def _unused(ctx: RunContext, data: LookupInput) -> JsonObject:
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


Answer = list[types.GenerateContentResponse] | types.GenerateContentResponse | httpx2.Response
Body = dict[str, Any]


class Gemini:
    """The Gemini API: each request takes the next scripted answer (chunks to stream, one
    response, an HTTP response such as an error, or a transport error to raise), and is kept in
    `requests` with the path it went to."""

    def __init__(self, answers: list[Answer | httpx2.HTTPError]) -> None:
        self.answers = answers
        self.requests: list[tuple[str, Body]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append((request.url.path, json.loads(request.content)))
        answer = self.answers.pop(0)
        if isinstance(answer, httpx2.HTTPError):
            raise answer
        if isinstance(answer, httpx2.Response):
            return answer
        if isinstance(answer, types.GenerateContentResponse):
            return httpx2.Response(200, json=wire(answer))
        events = "".join(f"data: {json.dumps(wire(c))}\r\n\r\n" for c in answer)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=events)

    def llm(self) -> GeminiLLM:
        transport = httpx2.MockTransport(self)
        options = types.HttpOptions(httpx_async_client=httpx2.AsyncClient(transport=transport))
        client = genai.Client(api_key="test-key-never-used", http_options=options)
        return GeminiLLM(api_key="test-key-never-used", client=client)

    def contents(self, n: int) -> list[types.Content]:
        """The `contents` of the n-th request, read back as the SDK's types."""
        return [
            types.Content.model_validate_json(json.dumps(c))
            for c in self.requests[n][1]["contents"]
        ]


def wire(response: types.GenerateContentResponse) -> Body:
    """A response as the API writes it."""
    return response.model_dump(mode="json", by_alias=True, exclude_none=True)


def error(code: int, message: str) -> httpx2.Response:
    return httpx2.Response(code, json={"error": {"code": code, "message": message}})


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
    assert config.tool_config is not None
    assert config.tool_config.function_calling_config
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO
    assert config.tools is not None
    tool = config.tools[0]
    assert isinstance(tool, types.Tool)
    assert tool.function_declarations is not None
    [declared] = tool.function_declarations
    assert declared.name == "lookup"
    assert declared.description == "Look a candidate up."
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
    final = [chunk([types.Part(text="Priya replied; fit 87.")], finish=types.FinishReason.STOP)]
    api = Gemini([TOOL_TURN, final])
    llm = api.llm()

    history: list[Msg] = [UserText("Where is Priya?")]
    items = await collect(llm, history)
    # Thoughts never reach the recruiter; the text streams as it arrives.
    assert [i.text for i in items if isinstance(i, TextDelta)] == ["Let me ", "look."]
    done = items[-1]
    assert isinstance(done, TurnDone)
    turn = done.turn
    assert turn.text == "Let me look."
    assert turn.stop_reason == "tool_use"
    [call] = turn.tool_calls
    assert call.name == "lookup"
    assert call.input == {"name": "Priya Raman"}
    assert call.id.startswith("call_")
    assert turn.raw is not None
    assert all(RAW_KEY in block for block in turn.raw)
    assert api.requests[0][0].endswith(f"/models/{GEMINI_MODEL}:streamGenerateContent")

    history += [
        AssistantTurn(turn.text, turn.tool_calls, turn.raw),
        ToolResults([ToolResult(call.id, {"stage": "replied", "fit": 87})]),
    ]
    items = await collect(llm, history)
    last = items[-1]
    assert isinstance(last, TurnDone)
    assert last.turn.stop_reason == "end_turn"

    contents = api.contents(1)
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
    assert response is not None
    assert response.name == "lookup"
    assert response.response == {"error": {"message": "no such person"}}


def test_usage_counts_cache_reads_and_thinking() -> None:
    usage = usage_from(USAGE)
    assert usage.input_tokens == 410
    assert usage.cache_read_input_tokens == 600
    assert usage.output_tokens == 170
    assert usage.total == 1180
    assert usage_from(None).total == 0


async def test_finish_reasons_map_to_the_runtime_stop_reasons() -> None:
    llm = Gemini(
        [
            [chunk([types.Part(text="I can't help")], finish=types.FinishReason.SAFETY)],
            [chunk([types.Part(text="cut")], finish=types.FinishReason.MAX_TOKENS)],
            [chunk([], finish=types.FinishReason.MALFORMED_FUNCTION_CALL)],
        ]
    ).llm()
    turns: list[LLMTurn] = []
    for _ in range(2):
        done = (await collect(llm, [UserText("x")]))[-1]
        assert isinstance(done, TurnDone)
        turns.append(done.turn)
    assert [t.stop_reason for t in turns] == ["refusal", "max_tokens"]
    with pytest.raises(LLMError):
        await collect(llm, [UserText("x")])


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (error(503, "overloaded"), "status 503"),
        (error(429, "quota"), "rate limited"),
        (error(400, "bad schema"), "status 400"),
        (httpx2.ConnectError("refused"), "couldn't reach"),
    ],
)
async def test_errors_become_llm_errors(
    answer: httpx2.Response | httpx2.HTTPError, message: str
) -> None:
    llm = Gemini([answer, answer]).llm()
    with pytest.raises(LLMError, match=message):
        await collect(llm, [UserText("x")])
    with pytest.raises(LLMError, match=message):
        await llm.structured(name="x", system="s", user="u", schema=Filter, effort="low")


async def test_structured_reads_json_and_checks_the_finish_reason() -> None:
    api = Gemini(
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
        ]
    )
    llm = api.llm()
    answer = await llm.structured(name="x", system="sys", user="u", schema=Filter, effort="low")
    assert answer.data == {"stage": "replied", "min_fit": 80}
    assert answer.usage.total == 1500
    path, sent = api.requests[0]
    assert path.endswith(f"/models/{GEMINI_MODEL}:generateContent")
    assert [p.text for p in api.contents(0)[0].parts or []] == ["u"]
    assert sent["systemInstruction"]["parts"] == [{"text": "sys"}]
    config = sent["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"] == Filter.model_json_schema()
    assert config["thinkingConfig"] == {"thinking_level": "LOW"}
    for message in ("declined", "cut off", "valid JSON", "JSON object"):
        with pytest.raises(LLMError, match=message):
            await llm.structured(name="x", system="sys", user="u", schema=Filter, effort="low")


def test_the_structured_config_matches_the_schema() -> None:
    config = build_structured_config(system="s", schema=LookupInput, effort="high")
    assert config.response_json_schema == LookupInput.model_json_schema()
    assert config.thinking_config == types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)


async def test_a_blocked_prompt_is_a_refusal() -> None:
    blocked = types.GenerateContentResponse(
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        )
    )
    llm = Gemini([[blocked], blocked]).llm()
    done = (await collect(llm, [UserText("x")]))[-1]
    assert isinstance(done, TurnDone)
    assert done.turn.stop_reason == "refusal"
    with pytest.raises(LLMError, match="declined"):
        await llm.structured(name="x", system="s", user="u", schema=Filter, effort="low")


CHAT_USAGE = types.GenerateContentResponseUsageMetadata(
    prompt_token_count=900, candidates_token_count=40, total_token_count=940
)


async def test_chat_runs_on_gemini_when_llm_chat_says_so(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm", "anthropic")
    monkeypatch.setattr(settings, "llm_chat", "gemini")
    monkeypatch.setattr(settings, "llm_calls", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    assert isinstance(llm_for("chat"), GeminiLLM)
    api = Gemini(
        [
            [
                chunk([types.Part(text="Let me look. ")]),
                chunk(
                    [
                        types.Part(
                            function_call=types.FunctionCall(id="c1", name="show_plan", args={})
                        )
                    ],
                    finish=types.FinishReason.STOP,
                    usage=CHAT_USAGE,
                ),
            ],
            [
                chunk(
                    [types.Part(text="Here's the plan.")],
                    finish=types.FinishReason.STOP,
                    usage=CHAT_USAGE,
                )
            ],
        ]
    )
    app.dependency_overrides[get_llm] = api.llm

    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    _, events = await send(client, "Show me the plan", search_id=str(setup.search.id))
    assert text_of(events) == "Let me look. Here's the plan."
    assert [e.data["type"] for e in events if e.event == "card"] == ["plan"]

    # The same context, in the same order, as one system instruction; the same tools.
    sent = api.requests[0][1]
    [instruction] = [p["text"] for p in sent["systemInstruction"]["parts"]]
    assert instruction.startswith("# Who you are")
    assert instruction.index("# The recruiter") < instruction.index("# This thread")
    declared = [f["name"] for t in sent["tools"] for f in t["functionDeclarations"]]
    assert declared == sorted(declared)
    assert "decide" in declared
    # The tool result went back as a function response named after the call.
    [answer] = api.contents(1)[-1].parts or []
    response = answer.function_response
    assert response is not None
    assert response.name == "show_plan"
    assert response.id == "c1"
    search = await session.get(Search, setup.search.id)
    assert search is not None
