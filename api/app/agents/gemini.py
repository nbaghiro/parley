"""Gemini behind the runtime's `AgentLLM` protocol, on the `google-genai` SDK.

Used when `LLM=gemini`, or for one role through `LLM_CHAT`, `LLM_SOURCE`, `LLM_WRITE` or
`LLM_CALLS` (see `app.agents.llm`).

Every request:

- uses `settings.gemini_model` (a Flash model) with a thinking level chosen from the role's
  effort (`THINKING_LEVEL`; Gemini 2.x models take a token budget instead);
- declares tools as function declarations with their JSON schema, in automatic mode, with the
  SDK's own automatic calling off: the runtime runs every tool and validates its input first;
- sends the system blocks as one system instruction. Gemini caches a repeated prefix on its
  own (implicit caching), so the cache flags on `SystemBlock` have no effect here and the
  prefix only has to stay byte-stable;
- streams turns, and returns the model's raw parts (thought signatures included) so they go
  back unchanged within a run, which Gemini requires for function calls;
- makes structured calls with `response_json_schema` and reads the JSON text back.

`build_config` and `contents_param` are pure functions, so the request shape is tested without
calling the API.
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import httpx2
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.agents.runtime import (
    AgentLLM,
    AssistantTurn,
    Effort,
    JsonObject,
    LLMError,
    LLMTurn,
    Msg,
    StreamItem,
    Structured,
    SystemBlock,
    TextDelta,
    Tool,
    ToolCall,
    ToolResults,
    TurnDone,
    Usage,
    UserText,
)

# The fastest Flash model that passed `make smoke-llm` (tool turn, scoring, classification).
MODEL = "gemini-3.5-flash-lite"
STREAM_MAX_TOKENS = 32_000
STRUCTURED_MAX_TOKENS = 16_000
# Few SDK retries with short waits: activities are retried by Temporal, and a chat turn has 90
# seconds in all.
HTTP_OPTIONS = types.HttpOptions(
    timeout=60_000,
    retry_options=types.HttpRetryOptions(attempts=3, initial_delay=1.0, max_delay=8.0),
)
# Marks parts in `AssistantTurn.raw` as Gemini's, so another provider's blocks are never sent.
RAW_KEY = "gemini_part"

THINKING_LEVEL: dict[Effort, types.ThinkingLevel] = {
    "low": types.ThinkingLevel.LOW,
    "medium": types.ThinkingLevel.MEDIUM,
    "high": types.ThinkingLevel.HIGH,
    "xhigh": types.ThinkingLevel.HIGH,
    "max": types.ThinkingLevel.HIGH,
}
THINKING_BUDGET: dict[Effort, int] = {
    "low": 1024,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16_384,
    "max": 24_576,
}

REFUSALS = {
    types.FinishReason.SAFETY,
    types.FinishReason.RECITATION,
    types.FinishReason.BLOCKLIST,
    types.FinishReason.PROHIBITED_CONTENT,
    types.FinishReason.SPII,
}
BROKEN = {
    types.FinishReason.MALFORMED_FUNCTION_CALL,
    types.FinishReason.UNEXPECTED_TOOL_CALL,
    types.FinishReason.MISSING_THOUGHT_SIGNATURE,
    types.FinishReason.MALFORMED_RESPONSE,
}


def thinking_config(model: str, effort: Effort) -> types.ThinkingConfig:
    if model.startswith("gemini-2"):
        return types.ThinkingConfig(thinking_budget=THINKING_BUDGET[effort])
    return types.ThinkingConfig(thinking_level=THINKING_LEVEL[effort])


def function_declaration(tool: Tool) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name=tool.name,
        description=tool.description,
        parameters_json_schema=tool.schema(),
    )


def system_instruction(blocks: list[SystemBlock]) -> str:
    return "\n\n".join(block.text for block in blocks)


def _call_names(history: list[Msg]) -> dict[str, str]:
    names: dict[str, str] = {}
    for m in history:
        if isinstance(m, AssistantTurn):
            for call in m.tool_calls:
                names[call.id] = call.name
    return names


def _gemini_raw(raw: list[JsonObject] | None) -> list[JsonObject] | None:
    if not raw or not all(RAW_KEY in block for block in raw):
        return None
    return [cast(JsonObject, block[RAW_KEY]) for block in raw]


def contents_param(history: list[Msg]) -> list[types.Content]:
    """The neutral history as Gemini contents. Consecutive turns from the same side are merged,
    and tool results go back as function responses named after the call they answer."""
    names = _call_names(history)
    out: list[types.Content] = []

    def add(role: str, parts: list[types.Part]) -> None:
        if not parts:
            return
        if out and out[-1].role == role:
            out[-1].parts = [*(out[-1].parts or []), *parts]
        else:
            out.append(types.Content(role=role, parts=list(parts)))

    for m in history:
        if isinstance(m, UserText):
            add("user", [types.Part(text=m.text)])
        elif isinstance(m, AssistantTurn):
            raw = _gemini_raw(m.raw)
            if raw is not None:
                add("model", [types.Part.model_validate(block) for block in raw])
                continue
            parts: list[types.Part] = []
            if m.text:
                parts.append(types.Part(text=m.text))
            for call in m.tool_calls:
                parts.append(
                    types.Part(
                        function_call=types.FunctionCall(
                            id=call.id, name=call.name, args=call.input
                        )
                    )
                )
            add("model", parts)
        elif isinstance(m, ToolResults):
            add(
                "user",
                [
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=r.call_id,
                            name=names.get(r.call_id, "tool"),
                            response=(
                                r.content
                                if not r.is_error or "error" in r.content
                                else {"error": r.content}
                            ),
                        )
                    )
                    for r in m.results
                ],
            )
    return out


def build_config(
    *,
    system: list[SystemBlock],
    tools: list[Tool],
    effort: Effort,
    model: str = MODEL,
    max_tokens: int = STREAM_MAX_TOKENS,
) -> types.GenerateContentConfig:
    config = types.GenerateContentConfig(
        system_instruction=system_instruction(system) or None,
        max_output_tokens=max_tokens,
        thinking_config=thinking_config(model, effort),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    if tools:
        config.tools = [types.Tool(function_declarations=[function_declaration(t) for t in tools])]
        config.tool_config = types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.AUTO
            )
        )
    return config


def build_structured_config(
    *, system: str, schema: type[BaseModel], effort: Effort, model: str = MODEL
) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=system,
        max_output_tokens=STRUCTURED_MAX_TOKENS,
        thinking_config=thinking_config(model, effort),
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
    )


def usage_from(meta: types.GenerateContentResponseUsageMetadata | None) -> Usage:
    """Gemini's usage in the runtime's terms. Cached prompt tokens count as cache reads and
    are taken out of the input; thinking tokens are billed as output, so they count there."""
    if meta is None:
        return Usage()
    cached = meta.cached_content_token_count or 0
    prompt = (meta.prompt_token_count or 0) + (meta.tool_use_prompt_token_count or 0)
    return Usage(
        input_tokens=max(0, prompt - cached),
        output_tokens=(meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0),
        cache_read_input_tokens=cached,
    )


def stop_reason(finish: types.FinishReason | None, has_calls: bool) -> str:
    if finish in REFUSALS:
        return "refusal"
    if finish == types.FinishReason.MAX_TOKENS:
        return "max_tokens"
    return "tool_use" if has_calls else "end_turn"


def turn_from_parts(
    parts: list[types.Part], finish: types.FinishReason | None, usage: Usage
) -> LLMTurn:
    """Read a whole turn's parts: the visible text, the function calls and the raw parts."""
    if finish in BROKEN:
        raise LLMError(f"The model's reply couldn't be used ({finish.value.lower()}).")
    text = ""
    calls: list[ToolCall] = []
    raw: list[JsonObject] = []
    for part in parts:
        if part.function_call is not None:
            # The Gemini API leaves the id empty; the runtime needs one to pair the result.
            if not part.function_call.id:
                part.function_call.id = f"call_{uuid.uuid4().hex[:12]}"
            calls.append(
                ToolCall(
                    id=part.function_call.id,
                    name=part.function_call.name or "",
                    input=dict(part.function_call.args or {}),
                )
            )
        elif part.text and not part.thought:
            text += part.text
        raw.append({RAW_KEY: part.model_dump(mode="json", exclude_none=True)})
    return LLMTurn(
        text=text,
        tool_calls=calls,
        usage=usage,
        stop_reason=stop_reason(finish, bool(calls)),
        raw=raw,
    )


def _merge_text(parts: list[types.Part]) -> list[types.Part]:
    """Join streamed text chunks into one part per run of plain text, keeping signatures."""
    out: list[types.Part] = []
    for part in parts:
        prev = out[-1] if out else None
        plain = part.text is not None and part.function_call is None and not part.thought
        if (
            plain
            and prev is not None
            and prev.text is not None
            and prev.function_call is None
            and not prev.thought
            and part.thought_signature is None
        ):
            prev.text += part.text or ""
        else:
            out.append(part.model_copy())
    return out


def _error(e: Exception) -> LLMError:
    if isinstance(e, errors.APIError):
        if e.code == 429:
            return LLMError("The model is rate limited; try again shortly.")
        return LLMError(f"The model answered with status {e.code}.")
    return LLMError("Parley couldn't reach the model.")


# The SDK uses httpx2 when it's installed (the Anthropic SDK brings it), httpx otherwise.
REACH_ERRORS = (
    errors.APIError,
    httpx.HTTPError,
    httpx2.HTTPError,
    TimeoutError,
    ConnectionError,
)


class GeminiLLM(AgentLLM):
    def __init__(self, *, api_key: str, model: str = MODEL) -> None:
        self._client = genai.Client(api_key=api_key or "unset", http_options=HTTP_OPTIONS)
        self._model = model

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: list[Tool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        config = build_config(system=system, tools=tools, effort=effort, model=self._model)
        contents = contents_param(history)
        parts: list[types.Part] = []
        finish: types.FinishReason | None = None
        meta: types.GenerateContentResponseUsageMetadata | None = None
        blocked = False
        try:
            chunks = await self._client.aio.models.generate_content_stream(
                model=self._model, contents=cast(Any, contents), config=config
            )
            async for chunk in chunks:
                if chunk.usage_metadata is not None:
                    meta = chunk.usage_metadata
                if chunk.prompt_feedback is not None and chunk.prompt_feedback.block_reason:
                    blocked = True
                for candidate in chunk.candidates or []:
                    if candidate.finish_reason is not None:
                        finish = candidate.finish_reason
                    for part in (candidate.content.parts if candidate.content else None) or []:
                        parts.append(part)
                        if part.text and not part.thought and part.function_call is None:
                            yield TextDelta(part.text)
        except REACH_ERRORS as e:
            raise _error(e) from e
        if blocked:
            finish = types.FinishReason.SAFETY
        yield TurnDone(turn_from_parts(_merge_text(parts), finish, usage_from(meta)))

    async def structured(
        self,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        effort: Effort,
    ) -> Structured:
        config = build_structured_config(
            system=system, schema=schema, effort=effort, model=self._model
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model, contents=user, config=config
            )
        except REACH_ERRORS as e:
            raise _error(e) from e
        if response.prompt_feedback is not None and response.prompt_feedback.block_reason:
            raise LLMError("The model declined this request.")
        candidate = response.candidates[0] if response.candidates else None
        finish = candidate.finish_reason if candidate is not None else None
        if finish in REFUSALS:
            raise LLMError("The model declined this request.")
        if finish == types.FinishReason.MAX_TOKENS:
            raise LLMError("The model's answer was cut off.")
        text = ""
        if candidate is not None and candidate.content is not None:
            text = "".join(
                p.text for p in candidate.content.parts or [] if p.text and not p.thought
            )
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError("The model's answer wasn't valid JSON.") from e
        if not isinstance(data, dict):
            raise LLMError("The model's answer wasn't a JSON object.")
        return Structured(cast(JsonObject, data), usage_from(response.usage_metadata))
