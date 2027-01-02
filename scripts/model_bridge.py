"""A local stand-in for the Anthropic Messages API, served by the Claude Code or Codex CLI on the
developer's own signed-in subscription (`.docs/testing.md`, Local subscriptions bridge).

Parley's unchanged Claude adapter talks to it through `ANTHROPIC_BASE_URL`. It is development
tooling only: it listens on 127.0.0.1, isn't in any image or deploy, and isn't for serving users.

    BRIDGE=claude make bridge            # or BRIDGE=codex
    ANTHROPIC_BASE_URL=http://127.0.0.1:8787 ANTHROPIC_API_KEY=local-bridge LLM=anthropic ...

Each call runs the CLI in a throwaway empty directory with its built-in tools off, no saved
session and no user settings, MCP servers or CLAUDE.md, so the model can only answer.

- `claude`: the system prompt replaces Claude Code's own, text streams token by token, and the
  request's tools are served to Claude Code by this process over MCP (`/mcp/<session>`). When
  the model calls one, the turn ends with `tool_use` while the CLI waits on the MCP call; the
  next request carrying the matching `tool_result` answers it and streams on from the same
  process. With no live session to continue, the whole history is flattened into one prompt.
- `codex`: Codex streams whole items, not tokens, and has no client tools, so each request is a
  fresh run whose answer follows an output schema of `{text, tool_calls}`.

Environment: BRIDGE (claude or codex), BRIDGE_PORT (8787), BRIDGE_CONCURRENCY (2),
BRIDGE_TIMEOUT (seconds per call, 300), BRIDGE_TOOL_WAIT (seconds a session waits for a tool
result, 600), BRIDGE_CLAUDE_BIN, BRIDGE_CODEX_BIN, BRIDGE_CODEX_MODEL and BRIDGE_CODEX_HOME.
"""

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

log = logging.getLogger("parley.bridge")

HOST = "127.0.0.1"
MCP_SERVER = "parley"
MCP_PREFIX = f"mcp__{MCP_SERVER}__"
Backend = Literal["claude", "codex"]
JsonObject = dict[str, JsonValue]
JSON_OBJECT: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)
Sse = tuple[str, JsonObject]

# Claude Code switches that keep its own context and tools out of the conversation. They aren't
# in `claude --help`; they were found in 2.1.358, and the context ones checked by asking the model
# what it had been given.
CLAUDE_ENV = {
    "CLAUDE_CODE_DISABLE_ENVIRONMENT_INFO": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CURRENT_DATE": "1",
    "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
    "CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "ENABLE_TOOL_SEARCH": "false",
    "DISABLE_AUTO_COMPACT": "1",
    "MAX_MCP_OUTPUT_TOKENS": "200000",
}
CODEX_FEATURES_OFF = (
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "image_generation",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "multi_agent",
    "goals",
    "hooks",
    "sleep_tool",
    "view_image",
    "in_app_browser",
    "tool_suggest",
    "code_mode_host",
    "workspace_dependencies",
)
CODEX_CONTEXT_OFF = (
    "include_environment_context",
    "include_permissions_instructions",
    "include_apps_instructions",
    "include_collaboration_mode_instructions",
)
CODEX_EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh"}


class Block(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: JsonObject = Field(default_factory=dict)
    tool_use_id: str = ""
    content: str | list["Block"] = ""
    is_error: bool = False


class Message(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: Literal["user", "assistant"]
    content: str | list[Block]

    def blocks(self) -> list[Block]:
        if isinstance(self.content, str):
            return [Block(type="text", text=self.content)]
        return self.content


class ToolParam(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    description: str = ""
    input_schema: JsonObject


class OutputFormat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str
    json_schema: JsonObject | None = Field(default=None, alias="schema")


class OutputConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    effort: str | None = None
    format: OutputFormat | None = None


class MessagesRequest(BaseModel):
    """The part of a Messages API request the bridge reads. Caching, thinking, betas and
    fallbacks are accepted and have no effect."""

    model_config = ConfigDict(extra="ignore")

    model: str
    system: str | list[Block] = ""
    messages: list[Message]
    tools: list[ToolParam] = Field(default_factory=list)
    stream: bool = False
    output_config: OutputConfig | None = None

    @property
    def effort(self) -> str | None:
        return self.output_config.effort if self.output_config else None

    @property
    def output_schema(self) -> JsonObject | None:
        fmt = self.output_config.format if self.output_config else None
        return fmt.json_schema if fmt and fmt.type == "json_schema" else None

    def system_text(self) -> str:
        if isinstance(self.system, str):
            return self.system
        return "\n\n".join(b.text for b in self.system if b.type == "text")


class BridgeError(Exception):
    """A call the bridge couldn't complete, answered as an Anthropic-style error."""

    def __init__(self, message: str, *, status: int = 500, kind: str = "api_error") -> None:
        super().__init__(message)
        self.status = status
        self.kind = kind


class Malformed(BridgeError):
    """The CLI answered, but not in the shape asked for; worth one retry."""


def error_body(e: BridgeError) -> JsonObject:
    return {"type": "error", "error": {"type": e.kind, "message": str(e)}}


def result_text(block: Block) -> str:
    if isinstance(block.content, str):
        return block.content
    return "\n".join(b.text for b in block.content if b.type == "text")


def render_prompt(messages: list[Message]) -> str:
    """The prompt for a fresh CLI run: a lone user message as it is, or else the whole history
    as a tagged transcript the model continues from."""
    if len(messages) == 1 and messages[0].role == "user":
        blocks = messages[0].blocks()
        if all(b.type == "text" for b in blocks):
            return "\n\n".join(b.text for b in blocks)
    parts = ["<conversation>"]
    for message in messages:
        for block in message.blocks():
            if block.type == "text" and block.text:
                parts.append(f"<{message.role}>\n{block.text}\n</{message.role}>")
            elif block.type == "tool_use":
                arguments = json.dumps(block.input, sort_keys=True)
                parts.append(
                    f'<tool_call id="{block.id}" name="{block.name}">{arguments}</tool_call>'
                )
            elif block.type == "tool_result":
                flag = ' is_error="true"' if block.is_error else ""
                parts.append(
                    f'<tool_result id="{block.tool_use_id}"{flag}>\n'
                    f"{result_text(block)}\n</tool_result>"
                )
    parts.append("</conversation>")
    parts.append(
        "Above is the conversation so far, with your earlier tool calls and their results. "
        "Continue it as the assistant: answer the last user message, calling a tool if you "
        "need one."
    )
    return "\n\n".join(parts)


def conversation_key(request: MessagesRequest, messages: list[Message]) -> str:
    """A digest of what a session has seen: the system prompt, the tool names and the turns."""
    seen = {
        "system": request.system_text(),
        "tools": [t.name for t in request.tools],
        "messages": [m.model_dump(mode="json") for m in messages],
    }
    return hashlib.sha256(json.dumps(seen, sort_keys=True).encode()).hexdigest()


def tool_results(request: MessagesRequest) -> dict[str, Block] | None:
    """The tool results the last message carries when it is nothing else, keyed by call id."""
    if len(request.messages) < 2 or request.messages[-1].role != "user":
        return None
    blocks = request.messages[-1].blocks()
    if not blocks or any(b.type != "tool_result" for b in blocks):
        return None
    return {b.tool_use_id: b for b in blocks}


def sse(event: str, data: JsonObject) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


@dataclass
class ToolUse:
    id: str
    name: str
    input: JsonObject


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def as_json(self) -> JsonObject:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
        }

    def read(self, raw: JsonValue) -> None:
        """Takes the counts a CLI or an API message reports, keeping any it leaves out."""
        counts = _obj(raw)
        for name in self.as_json():
            value = counts.get(name)
            if isinstance(value, int):
                setattr(self, name, value)


def _int(value: JsonValue) -> int:
    return value if isinstance(value, int) else 0


def _obj(value: JsonValue) -> JsonObject:
    return value if isinstance(value, dict) else {}


@dataclass
class Translator:
    """Claude Code's `stream-json` lines for one model call, as Messages API stream events.

    Thinking blocks are dropped and the remaining blocks renumbered, tool names lose the MCP
    prefix, and the message carries the model name the request asked for."""

    model: str
    usage: Usage = field(default_factory=Usage)
    stop_reason: str | None = None
    tool_uses: list[ToolUse] = field(default_factory=list)
    text: str = ""
    done: bool = False
    _index: dict[int, int] = field(default_factory=dict)
    _inputs: dict[int, list[str]] = field(default_factory=dict)
    _tools: dict[int, ToolUse] = field(default_factory=dict)

    def feed(self, line: JsonObject) -> list[Sse]:
        if line.get("type") == "result" and line.get("is_error") is True:
            raise BridgeError(f"Claude Code failed: {str(line.get('result'))[:200]}")
        if line.get("type") != "stream_event":
            return []
        event = _obj(line.get("event"))
        kind = event.get("type")
        if kind == "message_start":
            message = _obj(event.get("message"))
            self.usage.read(message.get("usage"))
            return [("message_start", {"type": "message_start", "message": self._start(message)})]
        if kind == "content_block_start":
            return self._block_start(event)
        if kind == "content_block_delta":
            return self._block_delta(event)
        if kind == "content_block_stop":
            return self._block_stop(event)
        if kind == "message_delta":
            delta = _obj(event.get("delta"))
            reason = delta.get("stop_reason")
            self.stop_reason = reason if isinstance(reason, str) else None
            self.usage.read(event.get("usage"))
            return [
                (
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": self.stop_reason, "stop_sequence": None},
                        "usage": self.usage.as_json(),
                    },
                )
            ]
        if kind == "message_stop":
            self.done = True
            return [("message_stop", {"type": "message_stop"})]
        return []

    def _start(self, message: JsonObject) -> JsonObject:
        return {
            "id": message.get("id") or f"msg_bridge_{uuid.uuid4().hex}",
            "type": "message",
            "role": "assistant",
            "model": self.model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": self.usage.as_json(),
        }

    def _block_start(self, event: JsonObject) -> list[Sse]:
        source = _int(event.get("index"))
        block = _obj(event.get("content_block"))
        kind = block.get("type")
        out: JsonObject
        if kind == "text":
            out = {"type": "text", "text": ""}
        elif kind == "tool_use":
            name = str(block.get("name", "")).removeprefix(MCP_PREFIX)
            tool = ToolUse(id=str(block.get("id", "")), name=name, input={})
            self._tools[source] = tool
            self._inputs[source] = []
            out = {"type": "tool_use", "id": tool.id, "name": name, "input": {}}
        else:
            return []
        index = len(self._index)
        self._index[source] = index
        start: JsonObject = {"type": "content_block_start", "index": index, "content_block": out}
        return [("content_block_start", start)]

    def _block_delta(self, event: JsonObject) -> list[Sse]:
        source = _int(event.get("index"))
        if source not in self._index:
            return []
        delta = _obj(event.get("delta"))
        kind = delta.get("type")
        if kind == "text_delta":
            text = str(delta.get("text", ""))
            self.text += text
            out: JsonObject = {"type": "text_delta", "text": text}
        elif kind == "input_json_delta":
            partial = str(delta.get("partial_json", ""))
            self._inputs[source].append(partial)
            out = {"type": "input_json_delta", "partial_json": partial}
        else:
            return []
        body: JsonObject = {
            "type": "content_block_delta",
            "index": self._index[source],
            "delta": out,
        }
        return [("content_block_delta", body)]

    def _block_stop(self, event: JsonObject) -> list[Sse]:
        source = _int(event.get("index"))
        if source not in self._index:
            return []
        if source in self._tools:
            tool = self._tools[source]
            raw = "".join(self._inputs[source]) or "{}"
            try:
                tool.input = JSON_OBJECT.validate_json(raw)
            except ValidationError as e:
                raise Malformed("The model's tool input wasn't a JSON object.") from e
            self.tool_uses.append(tool)
        return [
            ("content_block_stop", {"type": "content_block_stop", "index": self._index[source]})
        ]


def message_events(message: JsonObject, usage: Usage) -> list[Sse]:
    """A complete message as the stream of events the API would have sent for it: how Codex
    answers reach a streaming caller, one whole block at a time."""
    start = dict(message)
    start["content"] = []
    start["stop_reason"] = None
    events: list[Sse] = [("message_start", {"type": "message_start", "message": start})]
    content = message.get("content")
    for index, block in enumerate(content if isinstance(content, list) else []):
        item = _obj(block)
        if item.get("type") == "text":
            opening: JsonObject = {"type": "text", "text": ""}
            delta: JsonObject = {"type": "text_delta", "text": item.get("text", "")}
        else:
            opening = {**item, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(item.get("input"))}
        events.append(
            (
                "content_block_start",
                {"type": "content_block_start", "index": index, "content_block": opening},
            )
        )
        events.append(
            ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta})
        )
        events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    events.append(
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": message.get("stop_reason"), "stop_sequence": None},
                "usage": usage.as_json(),
            },
        )
    )
    events.append(("message_stop", {"type": "message_stop"}))
    return events


def message(model: str, content: list[JsonValue], stop_reason: str, usage: Usage) -> JsonObject:
    return {
        "id": f"msg_bridge_{uuid.uuid4().hex}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": usage.as_json(),
    }


def claude_env() -> dict[str, str]:
    """The environment for Claude Code: this shell's, without anything that would point it at
    an API key or back at the bridge, so it signs in with the subscription."""
    inherited = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDE_AGENT_SDK_"))
        and k != "CLAUDECODE"
    }
    return {**inherited, **CLAUDE_ENV}


def claude_args(
    request: MessagesRequest, *, binary: str, system_file: Path, mcp_url: str | None
) -> list[str]:
    args = [
        binary,
        "-p",
        "--system-prompt-file",
        str(system_file),
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--permission-mode",
        "dontAsk",
        "--model",
        request.model,
    ]
    if request.effort:
        args += ["--effort", request.effort]
    if request.output_schema is not None:
        args += ["--output-format", "json", "--json-schema", json.dumps(request.output_schema)]
    else:
        args += ["--output-format", "stream-json", "--include-partial-messages", "--verbose"]
    if mcp_url is not None:
        servers = {"mcpServers": {MCP_SERVER: {"type": "http", "url": mcp_url}}}
        args += ["--mcp-config", json.dumps(servers), "--allowedTools", f"mcp__{MCP_SERVER}"]
    return args


def read_claude_result(lines: list[JsonObject]) -> tuple[JsonObject, Usage]:
    """The schema-shaped answer and usage of a `claude -p --json-schema` run."""
    final = next((line for line in reversed(lines) if line.get("type") == "result"), None)
    if final is None:
        raise Malformed("Claude Code finished without a result.")
    if final.get("is_error") is True:
        raise BridgeError(f"Claude Code failed: {str(final.get('result'))[:200]}")
    usage = Usage()
    usage.read(final.get("usage"))
    data = final.get("structured_output")
    if not isinstance(data, dict):
        raise Malformed("Claude Code's answer didn't follow the schema.")
    return data, usage


def mcp_tools(request: MessagesRequest) -> list[JsonValue]:
    return [
        {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
        for t in request.tools
    ]


def mcp_reply(rpc: JsonObject, tools: list[JsonValue]) -> JsonObject | None:
    """The answer to every MCP request but `tools/call`; None for a notification."""
    method = rpc.get("method")
    if "id" not in rpc:
        return None
    result: JsonObject
    if method == "initialize":
        params = _obj(rpc.get("params"))
        result = {
            "protocolVersion": params.get("protocolVersion") or "2025-06-18",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": MCP_SERVER, "version": "1"},
        }
    elif method == "tools/list":
        result = {"tools": tools}
    elif method == "ping":
        result = {}
    else:
        return {
            "jsonrpc": "2.0",
            "id": rpc["id"],
            "error": {"code": -32601, "message": f"{method} isn't served here"},
        }
    return {"jsonrpc": "2.0", "id": rpc["id"], "result": result}


def codex_answer_schema(tools: list[ToolParam]) -> JsonObject:
    """What a Codex turn must answer with when the request has tools. OpenAI's strict schemas
    can't hold an open object, so each call's arguments travel as a JSON string."""
    call: JsonObject = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "arguments"],
        "properties": {
            "name": {"type": "string", "enum": [t.name for t in tools]},
            "arguments": {"type": "string", "description": "The tool's input as a JSON object"},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["text", "tool_calls"],
        "properties": {
            "text": {"type": "string"},
            "tool_calls": {"type": "array", "items": call},
        },
    }


def strict_schema(schema: JsonObject) -> JsonObject:
    """A schema in the form OpenAI's strict structured outputs take: every property required,
    and one that was optional made nullable. `prune_nulls` takes those nulls back out."""
    out = dict(schema)
    properties = schema.get("properties")
    if isinstance(properties, dict):
        listed = schema.get("required")
        required = set(listed) if isinstance(listed, list) else set()
        converted: JsonObject = {}
        for name, sub in properties.items():
            inner = strict_schema(_obj(sub))
            converted[name] = inner if name in required else {"anyOf": [inner, {"type": "null"}]}
        out["properties"] = converted
        out["required"] = list(properties)
        out["additionalProperties"] = False
    defs = schema.get("$defs")
    if isinstance(defs, dict):
        out["$defs"] = {name: strict_schema(_obj(sub)) for name, sub in defs.items()}
    items = schema.get("items")
    if isinstance(items, dict):
        out["items"] = strict_schema(items)
    for key in ("anyOf", "oneOf", "allOf"):
        branches = schema.get(key)
        if isinstance(branches, list):
            out[key] = [strict_schema(_obj(b)) for b in branches]
    return out


def _branch(value: JsonValue, schema: JsonObject) -> JsonObject:
    """The `anyOf` branch of a schema that a value's shape belongs to."""
    branches = schema.get("anyOf") or schema.get("oneOf")
    if not isinstance(branches, list):
        return schema
    wanted = "object" if isinstance(value, dict) else "array" if isinstance(value, list) else ""
    for branch in map(_obj, branches):
        kind = branch.get("type")
        if wanted and (kind == wanted or (wanted == "object" and "$ref" in branch)):
            return branch
    return schema


def prune_nulls(value: JsonValue, schema: JsonObject, defs: JsonObject) -> JsonValue:
    """An answer to a `strict_schema` with the nulls it added removed: a null stays only where
    the original schema requires the property."""
    schema = _branch(value, schema)
    ref = schema.get("$ref")
    if isinstance(ref, str):
        schema = _branch(value, _obj(defs.get(ref.rsplit("/", 1)[-1])))
    if isinstance(value, dict):
        properties = _obj(schema.get("properties"))
        listed = schema.get("required")
        required = set(listed) if isinstance(listed, list) else set()
        return {
            k: prune_nulls(v, _obj(properties.get(k)), defs)
            for k, v in value.items()
            if v is not None or k in required
        }
    if isinstance(value, list):
        items = _obj(schema.get("items"))
        return [prune_nulls(v, items, defs) for v in value]
    return value


def codex_prompt(request: MessagesRequest) -> str:
    prompt = render_prompt(request.messages)
    if not request.tools:
        return prompt
    listed = "\n\n".join(
        f'<tool name="{t.name}">\n{t.description}\n'
        f"Input schema: {json.dumps(t.input_schema, sort_keys=True)}\n</tool>"
        for t in request.tools
    )
    return (
        f"<tools>\n{listed}\n</tools>\n\n{prompt}\n\n"
        "Answer with `text` (what you say to the user, or an empty string) and `tool_calls` "
        "(the tools above to call now, each with its input as a JSON object in a string, or an "
        "empty list). Calling a tool ends your turn; its result comes back in the next message."
    )


def codex_args(
    request: MessagesRequest,
    *,
    binary: str,
    workdir: Path,
    system_file: Path,
    schema_file: Path | None,
    model: str | None,
) -> list[str]:
    args = [
        binary,
        "exec",
        "--json",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--ignore-user-config",
        "--ignore-rules",
        "-C",
        str(workdir),
        "-c",
        f"model_instructions_file={json.dumps(str(system_file))}",
        "-c",
        "project_doc_max_bytes=0",
        "-c",
        'web_search="disabled"',
        "-c",
        'approval_policy="never"',
    ]
    for key in CODEX_CONTEXT_OFF:
        args += ["-c", f"{key}=false"]
    for feature in CODEX_FEATURES_OFF:
        args += ["-c", f"features.{feature}=false"]
    if request.effort in CODEX_EFFORT:
        args += ["-c", f'model_reasoning_effort="{CODEX_EFFORT[request.effort]}"']
    if schema_file is not None:
        args += ["--output-schema", str(schema_file)]
    if model:
        args += ["-m", model]
    args.append("-")
    return args


def read_codex_events(lines: list[JsonObject]) -> tuple[str, Usage]:
    """The final answer and usage of a `codex exec --json` run."""
    answer: str | None = None
    usage = Usage()
    for line in lines:
        kind = line.get("type")
        item = _obj(line.get("item"))
        if kind == "item.completed" and item.get("type") == "agent_message":
            answer = str(item.get("text", ""))
        elif kind == "turn.completed":
            raw = _obj(line.get("usage"))
            usage.input_tokens = _int(raw.get("input_tokens"))
            usage.cache_read_input_tokens = _int(raw.get("cached_input_tokens"))
            usage.output_tokens = _int(raw.get("output_tokens"))
        elif kind in ("turn.failed", "error"):
            detail = _obj(line.get("error")).get("message") or line.get("message")
            raise BridgeError(f"Codex failed: {str(detail)[:200]}")
    if answer is None:
        raise Malformed("Codex finished without an answer.")
    return answer, usage


def codex_content(answer: str, tools: list[ToolParam]) -> tuple[list[JsonValue], str]:
    """A Codex answer to a request with tools, as Messages API content and a stop reason."""
    try:
        data = JSON_OBJECT.validate_json(answer)
    except ValidationError as e:
        raise Malformed("Codex's answer wasn't the JSON it was asked for.") from e
    text = data.get("text")
    calls = data.get("tool_calls")
    if not isinstance(text, str) or not isinstance(calls, list):
        raise Malformed("Codex's answer didn't have text and tool_calls.")
    names = {t.name for t in tools}
    content: list[JsonValue] = [{"type": "text", "text": text}] if text else []
    for call in calls:
        entry = _obj(call)
        name = entry.get("name")
        if name not in names:
            raise Malformed(f"Codex called a tool the request doesn't have: {name}")
        try:
            arguments = JSON_OBJECT.validate_json(str(entry.get("arguments", "")))
        except ValidationError as e:
            raise Malformed("Codex's tool arguments weren't a JSON object.") from e
        call_id = f"toolu_bridge_{uuid.uuid4().hex[:24]}"
        content.append({"type": "tool_use", "id": call_id, "name": name, "input": arguments})
    return content, "tool_use" if len(content) > (1 if text else 0) else "end_turn"


@dataclass
class Config:
    backend: Backend
    port: int
    concurrency: int
    timeout: float
    tool_wait: float
    claude_bin: str
    codex_bin: str
    codex_model: str | None
    codex_home: str | None

    @classmethod
    def from_env(cls) -> "Config":
        backend = os.environ.get("BRIDGE", "claude")
        if backend not in ("claude", "codex"):
            raise SystemExit("BRIDGE must be claude or codex")
        return cls(
            backend="claude" if backend == "claude" else "codex",
            port=int(os.environ.get("BRIDGE_PORT", "8787")),
            concurrency=int(os.environ.get("BRIDGE_CONCURRENCY", "2")),
            timeout=float(os.environ.get("BRIDGE_TIMEOUT", "300")),
            tool_wait=float(os.environ.get("BRIDGE_TOOL_WAIT", "600")),
            claude_bin=os.environ.get("BRIDGE_CLAUDE_BIN") or shutil.which("claude") or "claude",
            codex_bin=os.environ.get("BRIDGE_CODEX_BIN") or shutil.which("codex") or "codex",
            codex_model=os.environ.get("BRIDGE_CODEX_MODEL") or None,
            codex_home=os.environ.get("BRIDGE_CODEX_HOME") or None,
        )


@dataclass
class Session:
    """One Claude Code process serving one conversation, across its tool calls.

    Parked on a turn that ended in tool calls, it waits for the request that carries their
    results (`matches`). Claude Code's MCP calls for them may arrive before or after that
    request, so each one waits until its result is in (`ready`) and then takes it."""

    id: str
    workdir: Path
    files: Path
    process: asyncio.subprocess.Process | None = None
    pump: asyncio.Task[None] | None = None
    lines: asyncio.Queue[JsonObject | None] = field(default_factory=asyncio.Queue)
    tools: list[JsonValue] = field(default_factory=list)
    prefix: str = ""
    called: list[str] = field(default_factory=list)
    pending: list[ToolUse] = field(default_factory=list)
    results: dict[str, Block] = field(default_factory=dict)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    parked_at: float = 0.0

    def park(self, calls: list[ToolUse], prefix: str) -> None:
        self.called = [t.id for t in calls]
        self.pending = list(calls)
        self.results = {}
        self.prefix = prefix
        self.parked_at = time.monotonic()

    def matches(self, request: MessagesRequest) -> bool:
        results = tool_results(request)
        if results is None or not self.called:
            return False
        assistant = request.messages[-2]
        called = [b.id for b in assistant.blocks() if b.type == "tool_use"]
        return (
            assistant.role == "assistant"
            and called == self.called
            and set(results) == set(self.called)
            and conversation_key(request, request.messages[:-2]) == self.prefix
        )

    def answer(self, request: MessagesRequest) -> None:
        self.results = tool_results(request) or {}
        self.called = []

    def ready(self, name: str) -> bool:
        name = name.removeprefix(MCP_PREFIX)
        return any(t.name == name and t.id in self.results for t in self.pending)

    def take(self, name: str, arguments: JsonObject) -> tuple[ToolUse, Block] | None:
        """The answered call an MCP `tools/call` stands for, and its result: the first with
        its name and input, else the first with its name."""
        name = name.removeprefix(MCP_PREFIX)
        same = [t for t in self.pending if t.name == name and t.id in self.results]
        exact = [t for t in same if t.input == arguments]
        if not same:
            return None
        chosen = (exact or same)[0]
        self.pending.remove(chosen)
        return chosen, self.results[chosen.id]


class Bridge:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.slots = asyncio.Semaphore(config.concurrency)
        self.sessions: dict[str, Session] = {}

    def mcp_url(self, session: Session) -> str:
        return f"http://{HOST}:{self.config.port}/mcp/{session.id}"

    def log_call(self, kind: str, started: float, usage: Usage) -> None:
        """One line per call. The tokens are the CLI's own count, which includes the context the
        CLI adds, so they're an estimate of what the API would bill."""
        log.info(
            "%s %s %.1fs in=%d out=%d tokens (CLI estimate)",
            self.config.backend,
            kind,
            time.monotonic() - started,
            usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens,
            usage.output_tokens,
        )

    async def close(self, session: Session) -> None:
        self.sessions.pop(session.id, None)
        if session.process is not None and session.process.returncode is None:
            session.process.kill()
            await session.process.wait()
        shutil.rmtree(session.workdir, ignore_errors=True)
        shutil.rmtree(session.files, ignore_errors=True)

    async def close_all(self) -> None:
        for session in list(self.sessions.values()):
            await self.close(session)

    async def reap(self) -> None:
        """Ends sessions that waited too long for their tool results."""
        while True:
            await asyncio.sleep(10)
            now = time.monotonic()
            for session in list(self.sessions.values()):
                if session.called and now - session.parked_at > self.config.tool_wait:
                    await self.close(session)

    async def spawn(
        self, args: list[str], env: dict[str, str], stdin: str, cwd: Path, *, stderr: int
    ) -> asyncio.subprocess.Process:
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=stderr,
            limit=64 * 1024 * 1024,
        )
        assert process.stdin is not None
        process.stdin.write(stdin.encode())
        await process.stdin.drain()
        process.stdin.close()
        return process

    async def run_to_end(
        self, args: list[str], env: dict[str, str], stdin: str, cwd: Path
    ) -> list[JsonObject]:
        """Runs a CLI to completion within the timeout and returns its JSON output lines."""
        process = await self.spawn(args, env, stdin, cwd, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout=self.config.timeout)
        except TimeoutError as e:
            process.kill()
            await process.wait()
            raise BridgeError("The CLI didn't answer in time.", status=504) from e
        lines: list[JsonObject] = []
        for raw in out.decode().splitlines():
            with contextlib.suppress(ValidationError):
                lines.append(JSON_OBJECT.validate_json(raw))
        if process.returncode != 0 and not lines:
            detail = err.decode().strip().splitlines()[-1:] or ["no output"]
            raise BridgeError(f"The CLI exited with {process.returncode}: {detail[0][:200]}")
        return lines

    async def with_retry(self, kind: str, call: Callable[[], Awaitable[JsonObject]]) -> JsonObject:
        try:
            return await call()
        except Malformed as first:
            log.warning("%s %s: %s; retrying once", self.config.backend, kind, first)
        return await call()

    async def structured(self, request: MessagesRequest) -> JsonObject:
        async def once() -> JsonObject:
            started = time.monotonic()
            async with self.slots:
                if self.config.backend == "claude":
                    data, usage = await self.claude_structured(request)
                    text = json.dumps(data)
                else:
                    schema = request.output_schema or {}
                    answer, usage = await self.codex_run(request, strict_schema(schema))
                    try:
                        data = JSON_OBJECT.validate_json(answer)
                    except ValidationError as e:
                        raise Malformed("Codex's answer wasn't a JSON object.") from e
                    text = json.dumps(prune_nulls(data, schema, _obj(schema.get("$defs"))))
            self.log_call("structured", started, usage)
            return message(request.model, [{"type": "text", "text": text}], "end_turn", usage)

        return await self.with_retry("structured", once)

    async def claude_structured(self, request: MessagesRequest) -> tuple[JsonObject, Usage]:
        workdir = Path(tempfile.mkdtemp(prefix="parley-bridge-"))
        side = Path(tempfile.mkdtemp(prefix="parley-bridge-files-"))
        try:
            system_file = side / "system.txt"
            system_file.write_text(request.system_text(), encoding="utf-8")
            args = claude_args(
                request, binary=self.config.claude_bin, system_file=system_file, mcp_url=None
            )
            lines = await self.run_to_end(
                args, claude_env(), render_prompt(request.messages), workdir
            )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            shutil.rmtree(side, ignore_errors=True)
        return read_claude_result(lines)

    async def codex_run(
        self, request: MessagesRequest, schema: JsonObject | None
    ) -> tuple[str, Usage]:
        workdir = Path(tempfile.mkdtemp(prefix="parley-bridge-"))
        side = Path(tempfile.mkdtemp(prefix="parley-bridge-files-"))
        try:
            system_file = side / "instructions.md"
            system_file.write_text(request.system_text(), encoding="utf-8")
            schema_file: Path | None = None
            if schema is not None:
                schema_file = side / "schema.json"
                schema_file.write_text(json.dumps(schema), encoding="utf-8")
            args = codex_args(
                request,
                binary=self.config.codex_bin,
                workdir=workdir,
                system_file=system_file,
                schema_file=schema_file,
                model=self.config.codex_model,
            )
            env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
            if self.config.codex_home:
                env["CODEX_HOME"] = self.config.codex_home
            lines = await self.run_to_end(args, env, codex_prompt(request), workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            shutil.rmtree(side, ignore_errors=True)
        return read_codex_events(lines)

    async def codex_message(self, request: MessagesRequest) -> JsonObject:
        async def once() -> JsonObject:
            started = time.monotonic()
            async with self.slots:
                schema = codex_answer_schema(request.tools) if request.tools else None
                answer, usage = await self.codex_run(request, schema)
            if request.tools:
                content, stop = codex_content(answer, request.tools)
            else:
                content, stop = [{"type": "text", "text": answer}], "end_turn"
            self.log_call("turn", started, usage)
            return message(request.model, content, stop, usage)

        return await self.with_retry("turn", once)

    async def claude_start(self, request: MessagesRequest) -> Session:
        session = Session(
            id=uuid.uuid4().hex,
            workdir=Path(tempfile.mkdtemp(prefix="parley-bridge-")),
            files=Path(tempfile.mkdtemp(prefix="parley-bridge-files-")),
        )
        session.tools = mcp_tools(request)
        self.sessions[session.id] = session
        system_file = session.files / "system.txt"
        system_file.write_text(request.system_text(), encoding="utf-8")
        mcp_url = self.mcp_url(session) if request.tools else None
        args = claude_args(
            request, binary=self.config.claude_bin, system_file=system_file, mcp_url=mcp_url
        )
        env = claude_env()
        env["MCP_TOOL_TIMEOUT"] = str(int(self.config.tool_wait * 1000))
        session.process = await self.spawn(
            args,
            env,
            render_prompt(request.messages),
            session.workdir,
            stderr=asyncio.subprocess.DEVNULL,
        )
        session.pump = asyncio.get_running_loop().create_task(self.pump_lines(session))
        return session

    async def pump_lines(self, session: Session) -> None:
        """Moves the CLI's output lines onto the session's queue until it exits."""
        process = session.process
        assert process is not None
        assert process.stdout is not None
        try:
            async for raw in process.stdout:
                with contextlib.suppress(ValidationError):
                    await session.lines.put(JSON_OBJECT.validate_json(raw))
        finally:
            await session.lines.put(None)
            await process.wait()

    async def claude_turn(
        self, session: Session, request: MessagesRequest, kind: str
    ) -> AsyncIterator[Sse]:
        """Streams one model call from a session, then parks it on a tool call or closes it."""
        started = time.monotonic()
        translator = Translator(model=request.model)
        parked = False
        try:
            async with self.slots:
                deadline = time.monotonic() + self.config.timeout
                while True:
                    remaining = deadline - time.monotonic()
                    try:
                        line = await asyncio.wait_for(
                            session.lines.get(), timeout=max(remaining, 0.1)
                        )
                    except TimeoutError as e:
                        raise BridgeError("Claude Code didn't answer in time.", status=504) from e
                    if line is None:
                        raise BridgeError("Claude Code stopped before the answer finished.")
                    events = translator.feed(line)
                    done = translator.done
                    if done:
                        self.log_call(kind, started, translator.usage)
                        parks = translator.stop_reason == "tool_use" and translator.tool_uses
                        if parks:
                            async with session.changed:
                                session.park(
                                    translator.tool_uses,
                                    conversation_key(request, request.messages),
                                )
                                session.changed.notify_all()
                    for event in events:
                        yield event
                    if done:
                        break
            parked = bool(session.called)
        finally:
            if not parked:
                await self.close(session)

    async def claude_stream(self, request: MessagesRequest) -> AsyncIterator[Sse]:
        live = next(
            (
                s
                for s in self.sessions.values()
                if s.matches(request) and s.process is not None and s.process.returncode is None
            ),
            None,
        )
        if live is not None:
            async with live.changed:
                live.answer(request)
                live.changed.notify_all()
            return self.claude_turn(live, request, "continue")
        session = await self.claude_start(request)
        kind = "fresh" if len(request.messages) > 1 else "stream"
        return self.claude_turn(session, request, kind)

    async def mcp_call(self, session: Session, rpc: JsonObject) -> JsonObject:
        params = _obj(rpc.get("params"))
        name = str(params.get("name", ""))
        try:
            async with session.changed:
                await asyncio.wait_for(
                    session.changed.wait_for(lambda: session.ready(name)),
                    timeout=self.config.tool_wait,
                )
                taken = session.take(name, _obj(params.get("arguments")))
        except TimeoutError:
            taken = None
        if taken is None:
            return {
                "jsonrpc": "2.0",
                "id": rpc["id"],
                "error": {"code": -32000, "message": f"No result came back for {name}."},
            }
        block = taken[1]
        result: JsonObject = {
            "content": [{"type": "text", "text": result_text(block)}],
            "isError": block.is_error,
        }
        return {"jsonrpc": "2.0", "id": rpc["id"], "result": result}


async def iterate(events: list[Sse]) -> AsyncIterator[Sse]:
    for event in events:
        yield event


def build_app(bridge: Bridge) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        reaper = asyncio.get_running_loop().create_task(bridge.reap())
        try:
            yield
        finally:
            reaper.cancel()
            await bridge.close_all()

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.post("/v1/messages")
    async def messages(raw: Request) -> Response:
        try:
            request = MessagesRequest.model_validate_json(await raw.body())
        except ValidationError as e:
            problem = f"The bridge couldn't read the request ({e.error_count()} errors)."
            return JSONResponse(
                error_body(BridgeError(problem, kind="invalid_request_error")), status_code=400
            )
        try:
            if not request.stream:
                if bridge.config.backend == "codex" and request.output_schema is None:
                    return JSONResponse(await bridge.codex_message(request))
                if request.output_schema is None:
                    raise BridgeError(
                        "The bridge answers a call that doesn't stream only when it has an "
                        "output schema.",
                        status=400,
                        kind="invalid_request_error",
                    )
                return JSONResponse(await bridge.structured(request))
            if bridge.config.backend == "codex":
                reply = await bridge.codex_message(request)
                usage = Usage()
                usage.read(reply.get("usage"))
                stream = iterate(message_events(reply, usage))
            else:
                stream = await bridge.claude_stream(request)
            first = await anext(stream)
        except BridgeError as e:
            log.warning("%s call failed: %s", bridge.config.backend, e)
            return JSONResponse(error_body(e), status_code=e.status)

        async def body() -> AsyncIterator[bytes]:
            yield sse(*first)
            try:
                async for event in stream:
                    yield sse(*event)
            except BridgeError as e:
                log.warning("%s stream failed: %s", bridge.config.backend, e)
                yield sse("error", error_body(e))

        return StreamingResponse(body(), media_type="text/event-stream")

    @app.post("/mcp/{session_id}")
    async def mcp(session_id: str, raw: Request) -> Response:
        session = bridge.sessions.get(session_id)
        if session is None:
            return Response(status_code=404)
        rpc = JSON_OBJECT.validate_json(await raw.body())
        log.debug("mcp %s", rpc.get("method"))
        if rpc.get("method") == "tools/call":
            return JSONResponse(await bridge.mcp_call(session, rpc))
        reply = mcp_reply(rpc, session.tools)
        return Response(status_code=202) if reply is None else JSONResponse(reply)

    @app.get("/mcp/{session_id}")
    async def mcp_events(session_id: str) -> Response:
        return Response(status_code=405)

    @app.delete("/mcp/{session_id}")
    async def mcp_end(session_id: str) -> Response:
        return Response(status_code=200)

    return app


def main() -> None:
    level = logging.DEBUG if os.environ.get("BRIDGE_DEBUG") else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    config = Config.from_env()
    binary = config.claude_bin if config.backend == "claude" else config.codex_bin
    if shutil.which(binary) is None:
        raise SystemExit(f"{binary} isn't on PATH: install the {config.backend} CLI and sign in")
    if config.backend == "codex" and not config.codex_home:
        log.warning(
            "Codex reads the global AGENTS.md in its home; set BRIDGE_CODEX_HOME to a home "
            "signed in for the bridge alone to keep it out"
        )
    log.info(
        "bridge on http://%s:%d, backend %s, %d at a time",
        HOST,
        config.port,
        config.backend,
        config.concurrency,
    )
    bridge = Bridge(config)
    server = uvicorn.Config(
        build_app(bridge),
        host=HOST,
        port=config.port,
        log_level="warning",
        timeout_graceful_shutdown=3,
    )
    try:
        uvicorn.Server(server).run()
    finally:
        # A CLI waiting on a held MCP call would outlive the bridge otherwise.
        for session in bridge.sessions.values():
            if session.process is not None and session.process.returncode is None:
                session.process.kill()


if __name__ == "__main__":
    main()
