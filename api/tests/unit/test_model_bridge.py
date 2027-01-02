"""scripts/model_bridge.py, the local stand-in for the Messages API that runs on the Claude Code
or Codex CLI. It runs outside the app; pytest's pythonpath puts scripts/ on the import path.

The fixtures under tests/fixtures/bridge were recorded from Claude Code 2.1.358 and Codex
0.179.0 with the ids and signatures replaced. Each translated stream is read back by Parley's own
Claude adapter over the real SDK, so what's checked is what the app would see."""

import json
from pathlib import Path

import httpx2
import model_bridge as bridge
import pytest
from anthropic import AsyncAnthropic, transform_schema
from pydantic import JsonValue

from app.agents.brief import BriefDraft
from app.agents.claude import ClaudeLLM, build_request, build_structured_request
from app.agents.engine import (
    AssistantTurn,
    LLMTurn,
    Msg,
    ToolCall,
    ToolResult,
    ToolResults,
    UserText,
)
from app.agents.runtime import SystemBlock, TurnDone
from app.smoke_llm import LOOKUP, ReplyOut
from app.tables import Json
from tests.helpers import items, obj

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "api" / "tests" / "fixtures" / "bridge"

SYSTEM = [SystemBlock("You help a recruiter.", cache=True), SystemBlock("<brief>none</brief>")]


def fixture(name: str) -> list[bridge.JsonObject]:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [bridge.JSON_OBJECT.validate_json(line) for line in text.splitlines()]


def tool_request(history: list[Msg] | None = None) -> bridge.MessagesRequest:
    raw = build_request(
        system=SYSTEM,
        history=history or [UserText("What stage is Priya Raman at?")],
        tools=[LOOKUP],
        effort="low",
    )
    raw.pop("betas")
    return bridge.MessagesRequest.model_validate({**raw, "stream": True})


def bridge_call(call_id: str, name: str = "Priya Raman") -> ToolCall:
    return ToolCall(id=call_id, name="lookup_candidate", input={"name": name})


def sse_body(events: list[bridge.Sse]) -> bytes:
    return b"".join(bridge.sse(name, data) for name, data in events)


def claude_over(body: bytes) -> ClaudeLLM:
    """Parley's adapter with the SDK reading `body` as the API's answer."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        stream = b'"stream": true' in request.content or b'"stream":true' in request.content
        kind = "text/event-stream" if stream else "application/json"
        return httpx2.Response(200, content=body, headers={"content-type": kind})

    client = AsyncAnthropic(
        api_key="local-bridge",
        base_url="http://127.0.0.1:8787",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )
    return ClaudeLLM(api_key="local-bridge", client=client)


async def turn_from(body: bytes) -> LLMTurn:
    llm = claude_over(body)
    turn: LLMTurn | None = None
    history: list[Msg] = [UserText("What stage is Priya Raman at?")]
    async for item in llm.stream(system=SYSTEM, history=history, tools=[LOOKUP], effort="low"):
        if isinstance(item, TurnDone):
            turn = item.turn
    assert turn is not None
    return turn


def translate(
    name: str, model: str = "claude-opus-5-5"
) -> tuple[bridge.Translator, list[bridge.Sse]]:
    translator = bridge.Translator(model=model)
    events = [event for line in fixture(name) for event in translator.feed(line)]
    return translator, events


def test_a_lone_user_message_is_the_prompt_as_it_is() -> None:
    request = tool_request()
    assert bridge.render_prompt(request.messages) == "What stage is Priya Raman at?"
    assert request.system_text() == "You help a recruiter.\n\n<brief>none</brief>"
    assert request.effort == "low"


def test_a_history_with_tool_calls_is_flattened_into_a_transcript() -> None:
    history: list[Msg] = [
        UserText("What stage is Priya Raman at?"),
        AssistantTurn("Looking.", [bridge_call("toolu_1")], None),
        ToolResults([ToolResult("toolu_1", {"stage": "replied"}, is_error=True)]),
    ]
    prompt = bridge.render_prompt(tool_request(history).messages)
    assert prompt.startswith("<conversation>")
    assert "<user>\nWhat stage is Priya Raman at?\n</user>" in prompt
    assert "<assistant>\nLooking.\n</assistant>" in prompt
    assert '<tool_call id="toolu_1" name="lookup_candidate">{"name": "Priya Raman"}' in prompt
    assert '<tool_result id="toolu_1" is_error="true">\n{"stage": "replied"}' in prompt
    assert prompt.endswith("calling a tool if you need one.")


def test_claude_runs_with_the_system_prompt_replaced_and_its_own_tools_off(tmp_path: Path) -> None:
    system = tmp_path / "system.txt"
    url = "http://127.0.0.1:8787/mcp/abc"
    args = bridge.claude_args(tool_request(), binary="claude", system_file=system, mcp_url=url)
    assert args[:2] == ["claude", "-p"]
    assert args[args.index("--system-prompt-file") + 1] == str(system)
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    for flag in ("--strict-mcp-config", "--no-session-persistence", "--include-partial-messages"):
        assert flag in args
    assert args[args.index("--effort") + 1] == "low"
    assert args[args.index("--model") + 1] == "claude-opus-5-5"
    servers = json.loads(args[args.index("--mcp-config") + 1])
    assert servers == {"mcpServers": {"parley": {"type": "http", "url": url}}}
    assert args[args.index("--allowedTools") + 1] == "mcp__parley"


def test_a_structured_call_passes_its_schema_to_claude(tmp_path: Path) -> None:
    raw = build_structured_request(
        system="Name the intent.", user="<reply>Later.</reply>", schema=ReplyOut, effort="medium"
    )
    request = bridge.MessagesRequest.model_validate(raw)
    args = bridge.claude_args(request, binary="claude", system_file=tmp_path, mcp_url=None)
    assert args[args.index("--output-format") + 1] == "json"
    assert json.loads(args[args.index("--json-schema") + 1]) == request.output_schema
    assert request.output_schema == transform_schema(ReplyOut.model_json_schema())
    assert "--mcp-config" not in args


def test_claude_code_signs_in_with_the_subscription_not_the_bridge_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "local-bridge")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:8787")
    monkeypatch.setenv("CLAUDECODE", "1")
    env = bridge.claude_env()
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_BASE_URL" not in env
    assert "CLAUDECODE" not in env
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert env["ENABLE_TOOL_SEARCH"] == "false"


async def test_a_claude_tool_turn_reaches_parley_as_a_tool_call_without_the_mcp_prefix() -> None:
    translator, events = translate("claude_tool_turn.jsonl", model="claude-opus-5-5")
    assert [name for name, _ in events] == [
        "message_start",
        "content_block_start",
        *["content_block_delta"] * 5,
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    assert translator.stop_reason == "tool_use"
    assert [(t.id, t.name, t.input) for t in translator.tool_uses] == [
        ("toolu_fixture02", "lookup_candidate", {"name": "Priya Raman"})
    ]
    turn = await turn_from(sse_body(events))
    assert turn.stop_reason == "tool_use"
    assert [(c.id, c.name, c.input) for c in turn.tool_calls] == [
        ("toolu_fixture02", "lookup_candidate", {"name": "Priya Raman"})
    ]
    assert turn.usage.output_tokens == 63


async def test_thinking_is_left_out_and_the_text_streams_token_by_token() -> None:
    translator, events = translate("claude_text_turn.jsonl")
    starts = [obj(data["content_block"]) for name, data in events if name == "content_block_start"]
    assert starts == [{"type": "text", "text": ""}]
    deltas = [data for name, data in events if name == "content_block_delta"]
    assert len(deltas) == 4
    assert all(d["index"] == 0 for d in deltas)
    turn = await turn_from(sse_body(events))
    assert turn.text == 'Priya Raman is at the "replied" stage, and her fit score is 87.'
    assert turn.stop_reason == "end_turn"
    assert turn.tool_calls == []
    assert turn.raw == [{"type": "text", "text": turn.text}]
    assert translator.text == turn.text


def test_a_failed_claude_run_is_an_error() -> None:
    translator = bridge.Translator(model="claude-opus-5-5")
    with pytest.raises(bridge.BridgeError, match="Claude Code failed: usage limit"):
        translator.feed({"type": "result", "is_error": True, "result": "usage limit"})


def test_a_structured_claude_answer_is_read_from_its_result() -> None:
    data, usage = bridge.read_claude_result(fixture("claude_structured.json"))
    assert ReplyOut.model_validate(data).intent == "not_now"
    assert (usage.input_tokens, usage.output_tokens) == (4, 95)
    with pytest.raises(bridge.Malformed):
        bridge.read_claude_result([{"type": "result", "is_error": False, "result": "hi"}])


def parked(request: bridge.MessagesRequest) -> bridge.Session:
    session = bridge.Session(id="s", workdir=Path("/nonexistent"), files=Path("/nonexistent"))
    calls = [
        bridge.ToolUse("toolu_a", "lookup_candidate", {"name": "Priya Raman"}),
        bridge.ToolUse("toolu_b", "lookup_candidate", {"name": "Maya Chen"}),
    ]
    session.park(calls, bridge.conversation_key(request, request.messages))
    return session


def continuation(
    *, first: str = "What stage is Priya Raman at?", extra: bool = False
) -> bridge.MessagesRequest:
    history: list[Msg] = [
        UserText(first),
        AssistantTurn("", [bridge_call("toolu_a"), bridge_call("toolu_b", "Maya Chen")], None),
        ToolResults([ToolResult("toolu_a", {"stage": "replied"}), ToolResult("toolu_b", {})]),
    ]
    if extra:
        history.append(UserText("And her fit?"))
    return tool_request(history)


def test_a_parked_session_continues_only_with_its_own_tool_results() -> None:
    session = parked(tool_request())
    assert session.matches(continuation())
    assert not session.matches(continuation(first="What stage is Maya Chen at?"))
    assert not session.matches(continuation(extra=True))
    session.answer(continuation())
    assert not session.matches(continuation())


def test_each_mcp_call_takes_the_result_for_its_name_and_input() -> None:
    session = parked(tool_request())
    assert not session.ready("mcp__parley__lookup_candidate")
    session.answer(continuation())
    assert session.ready("mcp__parley__lookup_candidate")
    taken = session.take("mcp__parley__lookup_candidate", {"name": "Maya Chen"})
    assert taken is not None
    assert (taken[0].id, bridge.result_text(taken[1])) == ("toolu_b", "{}")
    taken = session.take("lookup_candidate", {"name": "someone else"})
    assert taken is not None
    assert (taken[0].id, bridge.result_text(taken[1])) == ("toolu_a", '{"stage": "replied"}')
    assert session.take("lookup_candidate", {}) is None
    assert not session.ready("lookup_candidate")


def test_the_mcp_server_offers_the_request_s_tools() -> None:
    tools = bridge.mcp_tools(tool_request())
    init = bridge.mcp_reply(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "x"}},
        tools,
    )
    assert init is not None
    assert obj(init["result"])["protocolVersion"] == "x"
    listed = bridge.mcp_reply({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, tools)
    assert listed is not None
    offered = [obj(t) for t in items(obj(listed["result"])["tools"])]
    assert [t["name"] for t in offered] == ["lookup_candidate"]
    assert obj(offered[0]["inputSchema"])["required"] == ["name"]
    assert bridge.mcp_reply({"jsonrpc": "2.0", "method": "notifications/initialized"}, []) is None
    other = bridge.mcp_reply({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}, tools)
    assert other is not None
    assert obj(other["error"])["code"] == -32601


def test_codex_runs_read_only_with_the_system_prompt_as_its_instructions(tmp_path: Path) -> None:
    request = tool_request()
    assert request.output_config is not None
    request.output_config.effort = "max"
    args = bridge.codex_args(
        request,
        binary="codex",
        workdir=tmp_path,
        system_file=tmp_path / "instructions.md",
        schema_file=tmp_path / "schema.json",
        model=None,
    )
    assert args[:2] == ["codex", "exec"]
    assert args[args.index("--sandbox") + 1] == "read-only"
    for flag in ("--json", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check"):
        assert flag in args
    settings = [args[i + 1] for i, a in enumerate(args) if a == "-c"]
    assert f'model_instructions_file="{tmp_path / "instructions.md"}"' in settings
    assert "features.shell_tool=false" in settings
    assert 'model_reasoning_effort="xhigh"' in settings
    assert args[args.index("--output-schema") + 1] == str(tmp_path / "schema.json")
    assert "-m" not in args
    assert args[-1] == "-"


def test_a_codex_prompt_lists_the_tools_and_the_answer_shape() -> None:
    request = tool_request()
    prompt = bridge.codex_prompt(request)
    assert prompt.startswith('<tools>\n<tool name="lookup_candidate">')
    assert "What stage is Priya Raman at?" in prompt
    schema = bridge.codex_answer_schema(request.tools)
    call = obj(obj(obj(schema["properties"])["tool_calls"])["items"])
    assert obj(obj(call["properties"])["name"])["enum"] == ["lookup_candidate"]


async def test_a_codex_tool_answer_reaches_parley_as_a_tool_call() -> None:
    request = tool_request()
    answer, usage = bridge.read_codex_events(fixture("codex_tool_turn.jsonl"))
    assert (usage.input_tokens, usage.output_tokens) == (4689, 34)
    content, stop = bridge.codex_content(answer, request.tools)
    assert stop == "tool_use"
    reply = bridge.message(request.model, content, stop, usage)
    turn = await turn_from(sse_body(bridge.message_events(reply, usage)))
    assert turn.stop_reason == "tool_use"
    assert [(c.name, c.input) for c in turn.tool_calls] == [
        ("lookup_candidate", {"name": "Priya Raman"})
    ]
    assert turn.tool_calls[0].id.startswith("toolu_bridge_")


async def test_a_codex_text_answer_reaches_parley_as_text() -> None:
    request = tool_request()
    answer, usage = bridge.read_codex_events(fixture("codex_text_turn.jsonl"))
    content, stop = bridge.codex_content(answer, request.tools)
    reply = bridge.message(request.model, content, stop, usage)
    turn = await turn_from(sse_body(bridge.message_events(reply, usage)))
    assert (turn.text, turn.stop_reason, turn.tool_calls) == (
        "Priya Raman is at the \u201creplied\u201d stage.",
        "end_turn",
        [],
    )


def test_a_codex_answer_off_its_schema_is_malformed() -> None:
    tools = tool_request().tools
    with pytest.raises(bridge.Malformed):
        bridge.codex_content("Priya is at replied.", tools)
    with pytest.raises(bridge.Malformed):
        bridge.codex_content(
            '{"text": "", "tool_calls": [{"name": "send", "arguments": "{}"}]}', tools
        )
    with pytest.raises(bridge.Malformed):
        bridge.codex_content(
            '{"text": "", "tool_calls": [{"name": "lookup_candidate", "arguments": "[1]"}]}', tools
        )
    with pytest.raises(bridge.Malformed, match="without an answer"):
        bridge.read_codex_events([{"type": "turn.completed", "usage": {}}])
    with pytest.raises(bridge.BridgeError, match="Codex failed: quota"):
        bridge.read_codex_events([{"type": "turn.failed", "error": {"message": "quota"}}])


def test_a_brief_schema_is_made_strict_for_codex_and_its_nulls_pruned() -> None:
    schema = transform_schema(BriefDraft.model_json_schema())
    strict = bridge.strict_schema(schema)

    def objects(node: JsonValue) -> list[Json]:
        found: list[Json] = []
        if isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                found.append(node)
            for value in node.values():
                found.extend(objects(value))
        elif isinstance(node, list):
            for value in node:
                found.extend(objects(value))
        return found

    for node in objects(strict):
        assert node["required"] == list(obj(node["properties"]))
        assert node["additionalProperties"] is False
    defs = obj(strict["$defs"])
    role: Json = dict.fromkeys(obj(obj(defs["Role"])["properties"]))
    answer: Json = {
        "title": "Senior Backend Engineer",
        "role": {**role, "title": "Senior Backend Engineer"},
        "objective": "Own the payments ledger.",
        "criteria": dict.fromkeys(obj(obj(defs["Criteria"])["properties"])),
        "rubric": [],
        "line": 70,
    }
    pruned = obj(bridge.prune_nulls(answer, schema, obj(schema["$defs"])))
    assert pruned["role"] == {"title": "Senior Backend Engineer"}
    assert pruned["criteria"] == {}
    draft = BriefDraft.model_validate(pruned)
    assert (draft.role.title, draft.role.salary, draft.criteria.must) == (
        "Senior Backend Engineer",
        "",
        [],
    )


async def test_a_structured_answer_reaches_parley_as_its_json() -> None:
    usage = bridge.Usage(input_tokens=4, output_tokens=95)
    data = {"intent": "not_now", "summary": "Busy until March."}
    reply = bridge.message(
        "claude-opus-5-5", [{"type": "text", "text": json.dumps(data)}], "end_turn", usage
    )
    llm = claude_over(json.dumps(reply).encode())
    answer = await llm.structured(
        name="classify",
        system="Name the intent.",
        user="<reply>Later.</reply>",
        schema=ReplyOut,
        effort="low",
    )
    assert answer.data == data
    assert answer.usage.total == 99


def test_a_bridge_error_reads_like_the_api_s() -> None:
    error = bridge.BridgeError("The CLI didn't answer in time.", status=504)
    assert bridge.error_body(error) == {
        "type": "error",
        "error": {"type": "api_error", "message": "The CLI didn't answer in time."},
    }
