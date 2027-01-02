"""The Claude Messages API behind the runtime's `AgentLLM` protocol (`.docs/agents.md` section 5).

Used only outside tests: `LLM=fake` (tests, `make e2e`) swaps in `app.agents.fake.FakeLLM`.

Every request:

- uses `claude-opus-5-5` with adaptive thinking and an `effort` chosen per task;
- streams, with `eager_input_streaming` on each tool, and `strict: true` tool schemas with
  `tool_choice: auto` (Opus 5.5 rejects forced tool choice). The API takes at most 20 strict
  tools and 24 optional parameters between them per request, so the tools that change
  something go strict first (`strict_names`). Streamed tool input isn't checked by the API,
  so the runtime validates every input against its model before the tool runs;
- caches the prefix: a breakpoint after the role prompt (which follows the tools), one after
  the brief and context block, and the top-level automatic breakpoint on the thread;
- opts into server-side refusal fallbacks (`fallbacks: "default"`), and reports `stop_reason`
  so the runtime checks it before using the content.

`build_request` is a pure function so the request shape is tested without calling the API.
"""

import json
import logging
from collections.abc import AsyncIterator, Sequence

from anthropic import APIConnectionError, APIStatusError, AsyncAnthropic, transform_schema
from anthropic.types.beta import BetaMessage, BetaUsage
from pydantic import BaseModel, TypeAdapter

from app.agents.engine import (
    AssistantTurn,
    JsonObject,
    LLMTurn,
    Msg,
    ToolCall,
    ToolResults,
    Usage,
    UserText,
)
from app.agents.runtime import (
    AgentLLM,
    AnyTool,
    Effort,
    LLMError,
    StreamItem,
    Structured,
    SystemBlock,
    TextDelta,
    TurnDone,
    retryable_status,
)
from app.settings import ANTHROPIC_MODEL
from app.tables import Json

log = logging.getLogger("parley.agents")


def _status_error(e: APIStatusError) -> LLMError:
    """An answer at 400 or above. One that fails the same way every time is logged with the
    API's own message, since the error the run keeps only gives the status."""
    retryable = retryable_status(e.status_code)
    if not retryable:
        log.error("The model API refused the request (%s): %s", e.status_code, e.message)
    return LLMError(f"The model answered with status {e.status_code}.", retryable=retryable)


STREAM_MAX_TOKENS = 64_000
STRUCTURED_MAX_TOKENS = 16_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EPHEMERAL = {"type": "ephemeral"}
TOOL_INPUT: TypeAdapter[Json] = TypeAdapter(Json)


# The Messages API compiles strict tools into a grammar and caps a request at this many strict
# tools, with this many optional parameters between them.
MAX_STRICT_TOOLS = 20
MAX_STRICT_OPTIONAL = 24


def optional_params(schema: JsonObject) -> int:
    """Optional properties in a schema, nested objects and `$defs` included."""
    count = 0
    if isinstance(schema.get("properties"), dict):
        required = set(schema.get("required") or [])
        count += sum(1 for name in schema["properties"] if name not in required)
        for value in schema["properties"].values():
            if isinstance(value, dict):
                count += optional_params(value)
    for key in ("$defs", "items"):
        value = schema.get(key)
        if isinstance(value, dict):
            nested = value.values() if key == "$defs" else [value]
            count += sum(optional_params(v) for v in nested if isinstance(v, dict))
    for key in ("anyOf", "allOf", "oneOf"):
        for value in schema.get(key) or []:
            if isinstance(value, dict):
                count += optional_params(value)
    return count


def strict_names(tools: Sequence[AnyTool]) -> set[str]:
    """Which tools go strict within the API's limits: tools that change something first, then
    the rest by name. The runtime validates every tool's input either way."""
    acting = ("write", "signal", "spend")
    ranked = sorted(tools, key=lambda t: (not (t.effects & set(acting)), t.name))
    chosen: set[str] = set()
    optional = 0
    for tool in ranked:
        cost = optional_params(transform_schema(tool.schema()))
        if len(chosen) < MAX_STRICT_TOOLS and optional + cost <= MAX_STRICT_OPTIONAL:
            chosen.add(tool.name)
            optional += cost
    return chosen


def tool_param(tool: AnyTool, *, strict: bool = True) -> JsonObject:
    return {
        "name": tool.name,
        "description": tool.description,
        "input_schema": transform_schema(tool.schema()),
        "strict": strict,
        "eager_input_streaming": True,
    }


def system_param(blocks: list[SystemBlock]) -> list[JsonObject]:
    out: list[JsonObject] = []
    for block in blocks:
        entry: JsonObject = {"type": "text", "text": block.text}
        if block.cache:
            entry["cache_control"] = dict(EPHEMERAL)
        out.append(entry)
    return out


def messages_param(history: list[Msg]) -> list[JsonObject]:
    """The neutral history as Messages API turns. Consecutive turns from the same side are
    merged, since the thread can hold two recruiter messages in a row."""
    out: list[JsonObject] = []

    def add(role: str, blocks: list[JsonObject]) -> None:
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for m in history:
        if isinstance(m, UserText):
            add("user", [{"type": "text", "text": m.text}])
        elif isinstance(m, AssistantTurn):
            if m.raw is not None:
                add("assistant", [dict(b) for b in m.raw])
                continue
            blocks: list[JsonObject] = [{"type": "text", "text": m.text}] if m.text else []
            blocks.extend(
                {"type": "tool_use", "id": call.id, "name": call.name, "input": call.input}
                for call in m.tool_calls
            )
            if blocks:
                add("assistant", blocks)
        elif isinstance(m, ToolResults):
            add(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": json.dumps(r.content, default=str),
                        **({"is_error": True} if r.is_error else {}),
                    }
                    for r in m.results
                ],
            )
    return out


def build_request(
    *,
    system: list[SystemBlock],
    history: list[Msg],
    tools: Sequence[AnyTool],
    effort: Effort,
    model: str = ANTHROPIC_MODEL,
    max_tokens: int = STREAM_MAX_TOKENS,
) -> JsonObject:
    request: JsonObject = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_param(system),
        "messages": messages_param(history),
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": effort},
        "cache_control": dict(EPHEMERAL),
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }
    if tools:
        strict = strict_names(tools)
        request["tools"] = [tool_param(t, strict=t.name in strict) for t in tools]
        request["tool_choice"] = {"type": "auto"}
    return request


def build_structured_request(
    *, system: str, user: str, schema: type[BaseModel], effort: Effort, model: str = ANTHROPIC_MODEL
) -> JsonObject:
    return {
        "model": model,
        "max_tokens": STRUCTURED_MAX_TOKENS,
        "system": [{"type": "text", "text": system, "cache_control": dict(EPHEMERAL)}],
        "messages": [{"role": "user", "content": [{"type": "text", "text": user}]}],
        "thinking": {"type": "adaptive"},
        "output_config": {
            "effort": effort,
            "format": {
                "type": "json_schema",
                "schema": transform_schema(schema.model_json_schema()),
            },
        },
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }


def _usage(raw: BetaUsage) -> Usage:
    return Usage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_read_input_tokens=raw.cache_read_input_tokens or 0,
        cache_creation_input_tokens=raw.cache_creation_input_tokens or 0,
    )


def turn_from_message(message: BetaMessage) -> LLMTurn:
    """Read a final message: its text, tool calls, usage, stop reason and raw blocks."""
    text = ""
    calls: list[ToolCall] = []
    raw: list[JsonObject] = []
    for block in message.content:
        raw.append(block.model_dump(mode="json", exclude_none=True))
        if block.type == "text":
            text += block.text
        elif block.type == "tool_use":
            data = TOOL_INPUT.validate_python(block.input) if isinstance(block.input, dict) else {}
            calls.append(ToolCall(id=block.id, name=block.name, input=data))
    return LLMTurn(
        text=text,
        tool_calls=calls,
        usage=_usage(message.usage),
        stop_reason=message.stop_reason or "end_turn",
        raw=raw,
    )


class ClaudeLLM(AgentLLM):
    def __init__(
        self, *, api_key: str, model: str = ANTHROPIC_MODEL, client: AsyncAnthropic | None = None
    ) -> None:
        self._client = client or AsyncAnthropic(api_key=api_key or None)
        self._model = model

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        request = build_request(
            system=system, history=history, tools=tools, effort=effort, model=self._model
        )
        try:
            async with self._client.beta.messages.stream(**request) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield TextDelta(event.text)
                final = await stream.get_final_message()
        except ValueError as e:
            # The SDK's tolerant parser couldn't read a streamed tool input at all.
            raise LLMError("The model's tool input couldn't be read.") from e
        except APIConnectionError as e:
            raise LLMError("Parley couldn't reach the model.") from e
        except APIStatusError as e:
            raise _status_error(e) from e
        yield TurnDone(turn_from_message(final))

    async def structured(
        self,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        effort: Effort,
    ) -> Structured:
        request = build_structured_request(
            system=system, user=user, schema=schema, effort=effort, model=self._model
        )
        try:
            message = await self._client.beta.messages.create(**request)
        except APIConnectionError as e:
            raise LLMError("Parley couldn't reach the model.") from e
        except APIStatusError as e:
            raise _status_error(e) from e
        if message.stop_reason == "refusal":
            raise LLMError("The model declined this request.")
        if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise LLMError("The model's answer was cut off.")
        text = "".join(b.text for b in message.content if b.type == "text")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError("The model's answer wasn't valid JSON.") from e
        if not isinstance(data, dict):
            raise LLMError("The model's answer wasn't a JSON object.")
        return Structured(data, _usage(message.usage))
