"""The Claude adapter: the request shape, reading the answer, a tool round trip and the error
mapping, through the real SDK against scripted Messages API answers (an `httpx` mock transport).
Nothing calls the API."""

import json
from collections.abc import Sequence
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

from app.agents.brief import BriefDraft
from app.agents.claude import (
    MAX_STRICT_OPTIONAL,
    MAX_STRICT_TOOLS,
    ClaudeLLM,
    build_request,
    build_structured_request,
    messages_param,
    optional_params,
    turn_from_message,
)
from app.agents.engine import (
    AssistantTurn,
    JsonObject,
    Msg,
    ToolCall,
    ToolResult,
    ToolResults,
    UserText,
)
from app.agents.roles import PLANNER
from app.agents.runtime import AnyTool, LLMError, Structured, SystemBlock, TextDelta, TurnDone
from app.settings import ANTHROPIC_MODEL
from tests.helpers import items, obj, string


def test_streamed_requests_follow_plan_7_2() -> None:
    request = build_request(
        system=[SystemBlock("role", cache=True), SystemBlock("brief", cache=True)],
        history=[UserText("Hello")],
        tools=list(PLANNER.tools),
        effort="medium",
    )
    assert request["model"] == ANTHROPIC_MODEL == "claude-opus-5-5"
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["tool_choice"] == {"type": "auto"}
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    # Breakpoints after the role prompt (tools render before it), after the brief, and on the
    # thread through the top-level automatic breakpoint.
    system = [obj(b) for b in items(request["system"])]
    assert [b.get("cache_control") for b in system] == [{"type": "ephemeral"}] * 2
    assert request["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in request
    assert "budget_tokens" not in str(request)
    tools = [obj(t) for t in items(request["tools"])]
    for tool in tools:
        assert tool["eager_input_streaming"] is True
        assert obj(tool["input_schema"])["type"] == "object"
        assert obj(tool["input_schema"])["additionalProperties"] is False
    # Within the API's limits for strict tools, the ones that change something go strict first.
    strict = [t for t in tools if t["strict"]]
    assert len(strict) <= MAX_STRICT_TOOLS
    assert sum(optional_params(obj(t["input_schema"])) for t in strict) <= MAX_STRICT_OPTIONAL
    acting = [t.name for t in PLANNER.tools if t.effects & {"write", "signal", "spend"}]
    assert set(acting) <= {string(t["name"]) for t in strict}
    names = [string(t["name"]) for t in tools]
    # The Planner's allow-list, sorted, so the cached prefix is the same on every request.
    assert names == sorted(PLANNER.allowed)
    assert "read_search" in names
    assert "decide" in names
    assert [n for n in names if "send" in n] == ["send_now"]


def test_the_prefix_is_byte_stable_between_requests() -> None:
    def make() -> JsonObject:
        return build_request(
            system=[SystemBlock(PLANNER.system, cache=True)],
            history=[UserText("x")],
            tools=list(PLANNER.tools),
            effort="medium",
        )

    first, second = make(), make()
    assert first["tools"] == second["tools"]
    assert first["system"] == second["system"]


def test_structured_requests_use_output_config_format() -> None:
    request = build_structured_request(system="s", user="u", schema=BriefDraft, effort="high")
    config = obj(request["output_config"])
    fmt = obj(config["format"])
    assert fmt["type"] == "json_schema"
    assert obj(fmt["schema"])["additionalProperties"] is False
    assert config["effort"] == "high"
    assert "tools" not in request


def test_history_becomes_messages_with_merged_turns() -> None:
    history: list[Msg] = [
        UserText("one"),
        UserText("two"),
        AssistantTurn("Looking.", [ToolCall("c1", "read_brief", {})]),
        ToolResults([ToolResult("c1", {"ok": True}), ToolResult("c2", {"error": "x"}, True)]),
        AssistantTurn("", raw=[{"type": "thinking", "thinking": "", "signature": "s"}]),
    ]
    out = messages_param(history)
    assert [m["role"] for m in out] == ["user", "assistant", "user", "assistant"]
    assert [obj(b)["text"] for b in items(out[0]["content"])] == ["one", "two"]
    assert items(out[1]["content"])[1] == {
        "type": "tool_use",
        "id": "c1",
        "name": "read_brief",
        "input": {},
    }
    assert items(out[2]["content"])[0] == {
        "type": "tool_result",
        "tool_use_id": "c1",
        "content": '{"ok": true}',
    }
    assert obj(items(out[2]["content"])[1])["is_error"] is True
    # Raw blocks (thinking included) go back unchanged.
    assert out[3]["content"] == [{"type": "thinking", "thinking": "", "signature": "s"}]


Answer = httpx2.Response | httpx2.HTTPError
Block = dict[str, Any]


def message(blocks: list[Block], stop: str, **usage: int) -> Block:
    """A Messages API answer, as the API writes it."""
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": ANTHROPIC_MODEL,
        "content": blocks,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5, **usage},
    }


def streamed(answer: Block, *, tool_input: str | None = None) -> httpx2.Response:
    """The same answer as the server-sent events of a streamed request. `tool_input` replaces
    what a tool call's input streams as."""
    events: list[Block] = [
        {"type": "message_start", "message": {**answer, "content": [], "stop_reason": None}}
    ]
    for i, block in enumerate(answer["content"]):
        if block["type"] == "text":
            start: Block = {"type": "text", "text": ""}
            delta: Block = {"type": "text_delta", "text": block["text"]}
        elif block["type"] == "tool_use":
            start = {**block, "input": {}}
            partial = json.dumps(block["input"]) if tool_input is None else tool_input
            delta = {"type": "input_json_delta", "partial_json": partial}
        else:
            start = {**block, "signature": ""}
            delta = {"type": "signature_delta", "signature": block["signature"]}
        events += [
            {"type": "content_block_start", "index": i, "content_block": start},
            {"type": "content_block_delta", "index": i, "delta": delta},
            {"type": "content_block_stop", "index": i},
        ]
    events += [
        {
            "type": "message_delta",
            "delta": {"stop_reason": answer["stop_reason"], "stop_sequence": None},
            "usage": answer["usage"],
        },
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def status(code: int) -> httpx2.Response:
    return httpx2.Response(code, json={"type": "error", "error": {"type": "api_error"}})


class Anthropic:
    """The Messages API: each request takes the next scripted answer (a response, or a
    transport error to raise), and is kept in `requests` as the JSON body sent."""

    def __init__(self, answers: list[Answer]) -> None:
        self.answers = answers
        self.requests: list[Block] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        answer = self.answers.pop(0)
        if isinstance(answer, httpx2.HTTPError):
            raise answer
        return answer

    def llm(self) -> ClaudeLLM:
        transport = httpx2.MockTransport(self)
        client = AsyncAnthropic(
            api_key="test-key-never-used",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=transport),
        )
        return ClaudeLLM(api_key="test-key-never-used", client=client)


FINAL = message(
    [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "text", "text": "Let me look."},
        {"type": "tool_use", "id": "t1", "name": "read_brief", "input": {}},
    ],
    "tool_use",
    input_tokens=100,
    output_tokens=20,
    cache_read_input_tokens=900,
)


def test_a_final_message_becomes_a_turn() -> None:
    turn = turn_from_message(BetaMessage.model_validate(FINAL))
    assert turn.text == "Let me look."
    assert turn.tool_calls == [ToolCall("t1", "read_brief", {})]
    assert turn.stop_reason == "tool_use"
    assert turn.usage.cache_read_input_tokens == 900
    assert turn.usage.total == 1020
    assert turn.raw is not None
    assert turn.raw[0] == {
        "type": "thinking",
        "thinking": "",
        "signature": "sig",
    }


async def turn(
    llm: ClaudeLLM, history: list[Msg], tools: Sequence[AnyTool] | None = None
) -> TurnDone:
    items = [
        i
        async for i in llm.stream(
            system=[SystemBlock("s", cache=True)], history=history, tools=tools or [], effort="low"
        )
    ]
    assert all(isinstance(i, TextDelta) for i in items[:-1])
    done = items[-1]
    assert isinstance(done, TurnDone)
    return done


async def test_the_stream_yields_deltas_then_the_turn() -> None:
    api = Anthropic([streamed(FINAL)])
    llm = api.llm()
    items = [
        i
        async for i in llm.stream(
            system=[SystemBlock("s", cache=True)],
            history=[UserText("hi")],
            tools=list(PLANNER.tools),
            effort="low",
        )
    ]
    assert [type(i) for i in items] == [TextDelta, TurnDone]
    [sent] = api.requests
    assert sent["stream"] is True
    assert sent["output_config"] == {"effort": "low"}
    assert sent["model"] == ANTHROPIC_MODEL
    done = items[-1]
    assert isinstance(done, TurnDone)
    assert done.turn.tool_calls[0].name == "read_brief"


async def test_a_tool_call_round_trips_through_stream() -> None:
    first = message(
        [
            {"type": "text", "text": "Looking."},
            {"type": "tool_use", "id": "t1", "name": "lookup", "input": {"name": "Priya"}},
        ],
        "tool_use",
    )
    second = message([{"type": "text", "text": "Priya replied."}], "end_turn")
    api = Anthropic([streamed(first), streamed(second)])
    llm = api.llm()

    history: list[Msg] = [UserText("Where is Priya?")]
    done = await turn(llm, history)
    assert done.turn.tool_calls[0].input == {"name": "Priya"}
    assert done.turn.usage.total == 15
    history += [
        AssistantTurn(done.turn.text, done.turn.tool_calls, done.turn.raw),
        ToolResults([ToolResult("t1", {"stage": "replied"})]),
    ]
    done = await turn(llm, history)
    assert done.turn.text == "Priya replied."
    assert done.turn.stop_reason == "end_turn"
    sent = api.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[1]["content"][1]["type"] == "tool_use"
    assert sent[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": '{"stage": "replied"}',
    }


TOOL_CALL = message([{"type": "tool_use", "id": "t1", "name": "lookup", "input": {}}], "tool_use")


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (status(529), "status 529"),
        (status(429), "status 429"),
        (httpx2.ConnectError("refused"), "couldn't reach"),
        (streamed(TOOL_CALL, tool_input='{"name": bad'), "tool input"),
    ],
)
async def test_stream_errors_become_llm_errors(answer: Answer, text: str) -> None:
    with pytest.raises(LLMError, match=text):
        await turn(Anthropic([answer]).llm(), [UserText("x")])


@pytest.mark.parametrize(
    ("code", "retryable"), [(400, False), (413, False), (429, True), (529, True)]
)
async def test_a_request_the_api_refuses_is_not_worth_retrying(
    code: int, retryable: bool, caplog: pytest.LogCaptureFixture
) -> None:
    # A 400 (a schema the grammar can't compile, a changed thinking prefix) fails the same way
    # every time, so it isn't retried as an outage, and the API's message is logged.
    answer = httpx2.Response(
        code,
        json={
            "type": "error",
            "error": {"type": "invalid_request_error", "message": "tools.0: schema too complex"},
        },
    )
    with caplog.at_level("ERROR", logger="parley.agents"), pytest.raises(LLMError) as e:
        await turn(Anthropic([answer]).llm(), [UserText("x")])
    assert e.value.retryable is retryable
    logged = [r.getMessage() for r in caplog.records]
    assert any("schema too complex" in m for m in logged) is not retryable


class Schema(BaseModel):
    a: int


async def structured(llm: ClaudeLLM) -> Structured:
    return await llm.structured(name="x", system="s", user="u", schema=Schema, effort="low")


async def test_structured_reads_json_and_checks_the_stop_reason() -> None:
    answer = message(
        [{"type": "text", "text": '{"a": 1}'}], "end_turn", input_tokens=1200, output_tokens=300
    )
    api = Anthropic([httpx2.Response(200, json=answer)])
    found = await structured(api.llm())
    assert found.data == {"a": 1}
    # The usage comes back so brief parsing counts against the run and the day.
    assert found.usage.total == 1500
    [sent] = api.requests
    assert sent["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (status(500), "status 500"),
        (httpx2.ConnectError("refused"), "couldn't reach"),
        (httpx2.Response(200, json=message([], "refusal")), "declined"),
        (
            httpx2.Response(200, json=message([{"type": "text", "text": '{"a"'}], "max_tokens")),
            "cut off",
        ),
        (
            httpx2.Response(200, json=message([{"type": "text", "text": "not json"}], "end_turn")),
            "valid JSON",
        ),
        (
            httpx2.Response(200, json=message([{"type": "text", "text": "[1]"}], "end_turn")),
            "JSON object",
        ),
    ],
)
async def test_structured_errors_become_llm_errors(answer: Answer, text: str) -> None:
    with pytest.raises(LLMError, match=text):
        await structured(Anthropic([answer]).llm())
