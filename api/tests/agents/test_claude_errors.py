"""The Claude adapter's error mapping, and a full tool round trip through `stream`, against
scripted SDK responses. Nothing calls the API."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from anthropic import APIConnectionError, APIStatusError
from pydantic import BaseModel

from app.agents.claude import ClaudeLLM
from app.agents.runtime import (
    AssistantTurn,
    LLMError,
    Msg,
    SystemBlock,
    ToolResult,
    ToolResults,
    TurnDone,
    UserText,
)

REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(code: int) -> APIStatusError:
    return APIStatusError(
        f"status {code}", response=httpx2.Response(code, request=REQUEST), body=None
    )


class Block(BaseModel):
    type: str
    text: str | None = None
    id: str | None = None
    name: str | None = None
    input: dict[str, Any] | None = None


def message(blocks: list[Block], stop: str) -> Any:
    return SimpleNamespace(
        content=blocks,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        stop_reason=stop,
    )


class Stream:
    def __init__(self, final: Any = None, error: Exception | None = None) -> None:
        self.final, self.error = final, error

    async def __aenter__(self) -> "Stream":
        if self.error is not None:
            raise self.error
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def __aiter__(self) -> AsyncIterator[Any]:
        async def gen() -> AsyncIterator[Any]:
            for b in self.final.content:
                if b.type == "text":
                    yield SimpleNamespace(type="text", text=b.text)

        return gen()

    async def get_final_message(self) -> Any:
        return self.final


def scripted(llm: ClaudeLLM, streams: list[Stream], seen: list[dict[str, Any]]) -> None:
    def stream(**kwargs: Any) -> Stream:
        seen.append(kwargs)
        return streams.pop(0)

    messages = SimpleNamespace(stream=stream)
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=messages))  # type: ignore[assignment]


async def turn(llm: ClaudeLLM, history: list[Msg]) -> TurnDone:
    items = [
        i
        async for i in llm.stream(
            system=[SystemBlock("s")], history=history, tools=[], effort="low"
        )
    ]
    done = items[-1]
    assert isinstance(done, TurnDone)
    return done


async def test_a_tool_call_round_trips_through_stream() -> None:
    llm = ClaudeLLM(api_key="test-key-never-used")
    seen: list[dict[str, Any]] = []
    first = message(
        [
            Block(type="text", text="Looking."),
            Block(type="tool_use", id="t1", name="lookup", input={"name": "Priya"}),
        ],
        "tool_use",
    )
    second = message([Block(type="text", text="Priya replied.")], "end_turn")
    scripted(llm, [Stream(first), Stream(second)], seen)

    history: list[Msg] = [UserText("Where is Priya?")]
    done = await turn(llm, history)
    assert done.turn.tool_calls[0].input == {"name": "Priya"}
    assert done.turn.usage.total == 15
    history += [
        AssistantTurn(done.turn.text, done.turn.tool_calls, done.turn.raw),
        ToolResults([ToolResult("t1", {"stage": "replied"})]),
    ]
    done = await turn(llm, history)
    assert done.turn.text == "Priya replied." and done.turn.stop_reason == "end_turn"
    sent = seen[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[1]["content"][1]["type"] == "tool_use"
    assert sent[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": '{"stage": "replied"}',
    }


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (status_error(529), "status 529"),
        (status_error(429), "status 429"),
        (APIConnectionError(request=REQUEST), "couldn't reach"),
        (ValueError("bad partial json"), "tool input"),
    ],
)
async def test_stream_errors_become_llm_errors(error: Exception, text: str) -> None:
    llm = ClaudeLLM(api_key="test-key-never-used")
    scripted(llm, [Stream(error=error)], [])
    with pytest.raises(LLMError, match=text):
        await turn(llm, [UserText("x")])


@pytest.mark.parametrize(
    ("outcome", "text"),
    [
        (status_error(500), "status 500"),
        (APIConnectionError(request=REQUEST), "couldn't reach"),
        (message([Block(type="text", text='{"a"')], "max_tokens"), "cut off"),
        (message([Block(type="text", text="[1]")], "end_turn"), "JSON object"),
    ],
)
async def test_structured_errors_become_llm_errors(outcome: Any, text: str) -> None:
    llm = ClaudeLLM(api_key="test-key-never-used")

    async def create(**kwargs: Any) -> Any:
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    messages = SimpleNamespace(create=create)
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=messages))  # type: ignore[assignment]

    class Schema(BaseModel):
        a: int

    with pytest.raises(LLMError, match=text):
        await llm.structured(name="x", system="s", user="u", schema=Schema, effort="low")
