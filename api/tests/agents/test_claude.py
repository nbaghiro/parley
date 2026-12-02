"""The Claude adapter's request shape and response reading, without calling the API."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel

from app.agents.brief import BriefDraft
from app.agents.claude import (
    MAX_STRICT_OPTIONAL,
    MAX_STRICT_TOOLS,
    MODEL,
    ClaudeLLM,
    build_request,
    build_structured_request,
    messages_param,
    optional_params,
    turn_from_message,
)
from app.agents.roles import PLANNER
from app.agents.runtime import (
    AssistantTurn,
    Msg,
    SystemBlock,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolResults,
    TurnDone,
    UserText,
)


def test_streamed_requests_follow_plan_7_2() -> None:
    request = build_request(
        system=[SystemBlock("role", cache=True), SystemBlock("brief", cache=True)],
        history=[UserText("Hello")],
        tools=list(PLANNER.tools),
        effort="medium",
    )
    assert request["model"] == MODEL == "claude-opus-5-5"
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["tool_choice"] == {"type": "auto"}
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    # Breakpoints after the role prompt (tools render before it), after the brief, and on the
    # thread through the top-level automatic breakpoint.
    assert [b.get("cache_control") for b in request["system"]] == [{"type": "ephemeral"}] * 2
    assert request["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in request and "budget_tokens" not in str(request)
    for tool in request["tools"]:
        assert tool["eager_input_streaming"] is True
        assert tool["input_schema"]["type"] == "object"
        assert tool["input_schema"]["additionalProperties"] is False
    # Within the API's limits for strict tools, the ones that change something go strict first.
    strict = [t for t in request["tools"] if t["strict"]]
    assert len(strict) <= MAX_STRICT_TOOLS
    assert sum(optional_params(t["input_schema"]) for t in strict) <= MAX_STRICT_OPTIONAL
    acting = [t.name for t in PLANNER.tools if t.effects & {"write", "signal", "spend"}]
    assert set(acting) <= {t["name"] for t in strict}
    names = [t["name"] for t in request["tools"]]
    # The Planner's allow-list, sorted, so the cached prefix is the same on every request.
    assert names == sorted(PLANNER.allowed)
    assert "read_search" in names and "decide" in names and "send" not in " ".join(names)


def test_the_prefix_is_byte_stable_between_requests() -> None:
    def make() -> dict[str, Any]:
        return build_request(
            system=[SystemBlock(PLANNER.system, cache=True)],
            history=[UserText("x")],
            tools=list(PLANNER.tools),
            effort="medium",
        )

    first, second = make(), make()
    assert first["tools"] == second["tools"] and first["system"] == second["system"]


def test_structured_requests_use_output_config_format() -> None:
    request = build_structured_request(system="s", user="u", schema=BriefDraft, effort="high")
    fmt = request["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert request["output_config"]["effort"] == "high"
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
    assert [b["text"] for b in out[0]["content"]] == ["one", "two"]
    assert out[1]["content"][1] == {
        "type": "tool_use",
        "id": "c1",
        "name": "read_brief",
        "input": {},
    }
    assert out[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "c1",
        "content": '{"ok": true}',
    }
    assert out[2]["content"][1]["is_error"] is True
    # Raw blocks (thinking included) go back unchanged.
    assert out[3]["content"] == [{"type": "thinking", "thinking": "", "signature": "s"}]


class Block(BaseModel):
    type: str
    text: str | None = None
    id: str | None = None
    name: str | None = None
    input: dict[str, Any] | None = None
    thinking: str | None = None
    signature: str | None = None


def final_message() -> Any:
    return SimpleNamespace(
        content=[
            Block(type="thinking", thinking="", signature="sig"),
            Block(type="text", text="Let me look."),
            Block(type="tool_use", id="t1", name="read_brief", input={}),
        ],
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=20,
            cache_read_input_tokens=900,
            cache_creation_input_tokens=None,
        ),
        stop_reason="tool_use",
    )


def test_a_final_message_becomes_a_turn() -> None:
    turn = turn_from_message(final_message())
    assert turn.text == "Let me look."
    assert turn.tool_calls == [ToolCall("t1", "read_brief", {})]
    assert turn.stop_reason == "tool_use"
    assert turn.usage.cache_read_input_tokens == 900 and turn.usage.total == 1020
    assert turn.raw is not None and turn.raw[0] == {
        "type": "thinking",
        "thinking": "",
        "signature": "sig",
    }


class FakeStream:
    def __init__(self) -> None:
        self.events = [
            SimpleNamespace(type="text", text="Let "),
            SimpleNamespace(type="text", text="me look."),
        ]

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def __aiter__(self) -> AsyncIterator[Any]:
        async def gen() -> AsyncIterator[Any]:
            for e in self.events:
                yield e
            yield SimpleNamespace(type="content_block_stop")

        return gen()

    async def get_final_message(self) -> Any:
        return final_message()


async def test_the_stream_yields_deltas_then_the_turn() -> None:
    llm = ClaudeLLM(api_key="test-key-never-used")
    seen: dict[str, Any] = {}

    def stream(**kwargs: Any) -> FakeStream:
        seen.update(kwargs)
        return FakeStream()

    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))  # type: ignore[assignment]
    items = [
        i
        async for i in llm.stream(
            system=[SystemBlock("s", cache=True)],
            history=[UserText("hi")],
            tools=list(PLANNER.tools),
            effort="low",
        )
    ]
    assert [type(i) for i in items] == [TextDelta, TextDelta, TurnDone]
    assert seen["output_config"] == {"effort": "low"} and seen["model"] == MODEL
    done = items[-1]
    assert isinstance(done, TurnDone) and done.turn.tool_calls[0].name == "read_brief"


async def test_structured_reads_json_and_checks_the_stop_reason() -> None:
    llm = ClaudeLLM(api_key="test-key-never-used")
    replies = [
        SimpleNamespace(
            stop_reason="end_turn",
            content=[Block(type="text", text='{"a": 1}')],
            usage=SimpleNamespace(input_tokens=1200, output_tokens=300),
        ),
        SimpleNamespace(stop_reason="refusal", content=[]),
        SimpleNamespace(stop_reason="end_turn", content=[Block(type="text", text="not json")]),
    ]

    async def create(**kwargs: Any) -> Any:
        return replies.pop(0)

    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))  # type: ignore[assignment]

    class Schema(BaseModel):
        a: int

    args: dict[str, Any] = dict(name="x", system="s", user="u", schema=Schema, effort="low")
    answer = await llm.structured(**args)
    assert answer.data == {"a": 1}
    # The usage comes back so brief parsing counts against the run and the day.
    assert answer.usage.total == 1500
    for _ in range(2):
        try:
            await llm.structured(**args)
        except Exception as e:
            assert type(e).__name__ == "LLMError"
        else:  # pragma: no cover
            raise AssertionError("expected LLMError")
