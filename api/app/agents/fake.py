"""FakeLLM: a scripted stand-in for the Claude Messages API (plan section 7.1).

Tests and the end-to-end stack (`LLM=fake`) use it; nothing in CI calls the live API.

Two ways to drive it:

- **A script.** `FakeLLM([tool_turn(...), text_turn(...)], structured={"brief": {...}})` returns
  the turns in order and records what it was shown (`seen_history`, `seen_tools`,
  `seen_system`), for agent tests that assert exactly what a run does.
- **The scripted Planner** (no script given). It reads the conversation and answers the way the
  Planner would for the cases the end-to-end specs drive: a pasted or attached job description
  gets a brief and a plan card, "set the bar to 85" and similar requests change a section,
  "start" starts the search, and anything else gets a short answer. Brief parsing reads the
  description with simple patterns.

It also behaves like the API's prompt cache: a request whose tools and cached system blocks
match an earlier one reports `cache_read_input_tokens`, so a change that breaks the cached
prefix shows up in tests.

Phrases the specs use to reach the error and limit states (in the recruiter's message):

- "simulate an error": the model fails, and the reply becomes a notice with Try again.
- "simulate a long run": one turn uses more than a run's token budget.
- "simulate the daily limit": one turn uses more than the search's daily allowance.
- "simulate a slow reply": the reply starts after `SLOW_SECONDS`, to show the loading state.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator
from typing import Any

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
from app.settings import get_settings

SLOW_SECONDS = 2.0
LONG_RUN_TOKENS = 60_000
# Output tokens the fake reports for a structured answer.
STRUCTURED_OUT = 400


def text_turn(text: str, *, usage: Usage | None = None, stop_reason: str = "end_turn") -> LLMTurn:
    return LLMTurn(
        text=text,
        tool_calls=[],
        usage=usage or Usage(input_tokens=10, output_tokens=20),
        stop_reason=stop_reason,
    )


def tool_turn(
    name: str,
    tool_input: JsonObject,
    *,
    call_id: str | None = None,
    text: str = "",
    usage: Usage | None = None,
    stop_reason: str = "tool_use",
) -> LLMTurn:
    return LLMTurn(
        text=text,
        tool_calls=[ToolCall(id=call_id or f"call_{name}", name=name, input=tool_input)],
        usage=usage or Usage(input_tokens=10, output_tokens=20),
        stop_reason=stop_reason,
    )


def _chunks(text: str, words: int = 3) -> list[str]:
    parts = re.findall(r"\S+\s*", text)
    return ["".join(parts[i : i + words]) for i in range(0, len(parts), words)]


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


class FakeLLM(AgentLLM):
    def __init__(
        self,
        script: list[LLMTurn] | None = None,
        *,
        structured: dict[str, JsonObject] | None = None,
        fail_structured: bool = False,
    ) -> None:
        self._script = script
        self._structured = structured or {}
        self._fail_structured = fail_structured
        self.calls = 0
        self.seen_history: list[list[Msg]] = []
        self.seen_tools: list[list[str]] = []
        self.seen_system: list[list[SystemBlock]] = []
        self.seen_effort: list[str] = []
        self.structured_calls: list[tuple[str, str]] = []
        self._prefixes: set[str] = set()

    # --- the prompt cache --------------------------------------------------------------

    def _usage(self, system: list[SystemBlock], history: list[Msg], tools: list[Tool]) -> Usage:
        cached = [json.dumps([t.name, t.schema()], sort_keys=True) for t in tools]
        rest = 0
        for block in system:
            if block.cache:
                cached.append(block.text)
            else:
                rest += _tokens(block.text)
        rest += sum(_tokens(m.text) for m in history if isinstance(m, UserText | AssistantTurn))
        prefix = hashlib.sha256("\x00".join(cached).encode()).hexdigest()
        size = sum(_tokens(c) for c in cached)
        hit = prefix in self._prefixes
        self._prefixes.add(prefix)
        return Usage(
            input_tokens=rest,
            output_tokens=40,
            cache_read_input_tokens=size if hit else 0,
            cache_creation_input_tokens=0 if hit else size,
        )

    # --- AgentLLM ------------------------------------------------------------------------

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: list[Tool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        self.seen_history.append(list(history))
        self.seen_tools.append([t.name for t in tools])
        self.seen_system.append(list(system))
        self.seen_effort.append(effort)
        usage = self._usage(system, history, tools)
        if self._script is not None:
            if self.calls >= len(self._script):
                raise LLMError("The script has no more turns.")
            turn = self._script[self.calls]
        else:
            turn = planner_turn(history, usage)
        self.calls += 1

        latest = _latest_user(history).lower()
        if self._script is None and "simulate a slow reply" in latest:
            await asyncio.sleep(SLOW_SECONDS)
        for chunk in _chunks(turn.text):
            yield TextDelta(chunk)
            await asyncio.sleep(0)
        yield TurnDone(turn)

    async def structured(
        self,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        effort: Effort,
    ) -> Structured:
        self.structured_calls.append((name, effort))
        if self._fail_structured:
            raise LLMError("The fake model failed on purpose.")
        usage = Usage(input_tokens=_tokens(system) + _tokens(user), output_tokens=STRUCTURED_OUT)
        if name in self._structured:
            return Structured(self._structured[name], usage)
        if name == "brief":
            return Structured(fake_brief(user), usage)
        raise LLMError(f"FakeLLM has no structured answer for {name!r}.")


# --- the scripted Planner ------------------------------------------------------------------


def _latest_user(history: list[Msg]) -> str:
    for m in reversed(history):
        if isinstance(m, UserText):
            return m.text
    return ""


def _last_call(history: list[Msg]) -> tuple[ToolCall, JsonObject, bool] | None:
    """The previous turn's last tool call and its result, when the history ends with results."""
    if len(history) < 2 or not isinstance(history[-1], ToolResults):
        return None
    turn = history[-2]
    if not isinstance(turn, AssistantTurn) or not turn.tool_calls:
        return None
    result = history[-1].results[-1]
    return turn.tool_calls[-1], result.content, result.is_error


SECTION_WORDS = {"title": "title", "location": "location", "salary": "salary", "level": "level"}
_ROLE_CHANGE = re.compile(
    r"\b(title|location|salary|level)\b\s+(?:to|is|should be)\s+(.+?)\s*[.!]?$", re.I
)
_MUST = re.compile(r"\badd\s+(.+?)\s+(?:as|to)\s+(?:a\s+)?must[- ]haves?\b", re.I)
_LINE = re.compile(r"\b(?:bar|line|threshold)\b\D{0,24}?(\d{1,3})\b", re.I)
_START = re.compile(r"\b(start|launch|go ahead|kick (?:it|this) off)\b", re.I)


def _say(text: str, usage: Usage) -> LLMTurn:
    return text_turn(text, usage=usage)


def _call(name: str, args: JsonObject, usage: Usage, n: int) -> LLMTurn:
    return tool_turn(name, args, call_id=f"fake_{n}_{name}", usage=usage)


def planner_turn(history: list[Msg], usage: Usage) -> LLMTurn:
    latest = _latest_user(history)
    lower = latest.lower()
    step = sum(1 for m in history if isinstance(m, ToolResults))

    if "simulate an error" in lower:
        raise LLMError("The fake model failed on purpose.")
    if "simulate a long run" in lower and step == 0:
        big = Usage(input_tokens=LONG_RUN_TOKENS, output_tokens=100)
        return _call("read_brief", {}, big, step)
    if "simulate the daily limit" in lower:
        big = Usage(input_tokens=get_settings().search_daily_tokens, output_tokens=100)
        return _say("That used up today's allowance for this search.", big)

    last = _last_call(history)
    if last is not None:
        call, result, failed = last
        if failed:
            return _say(f"I couldn't do that. {result.get('error', '')}".strip(), usage)
        if call.name == "write_brief":
            return _call("show_plan", {}, usage, step)
        if call.name == "read_brief":
            change = _change_from(latest, result)
            if change is None:
                return _say(_brief_summary(result), usage)
            section, value = change
            return _call(
                "set_brief_section",
                {"section": section, "value_json": json.dumps(value), "confirmed": True},
                usage,
                step,
            )
        if call.name == "set_brief_section":
            return _call("show_plan", {}, usage, step)
        if call.name == "start_search":
            return _say(
                "Started. I'll look for people and show you who clears the bar.",
                usage,
            )
        if call.name == "show_plan":
            return _say(_after_plan(history), usage)
        return _say("Done.", usage)

    if "Attached file" in latest or len(latest) >= 200:
        return _call("write_brief", {"notes": ""}, usage, step)
    if _START.search(latest):
        return _call("start_search", {}, usage, step)
    line = _LINE.search(latest)
    if line:
        return _call(
            "set_brief_section",
            {"section": "line", "value_json": line.group(1), "confirmed": True},
            usage,
            step,
        )
    if _ROLE_CHANGE.search(latest) or _MUST.search(latest):
        return _call("read_brief", {}, usage, step)
    if re.search(r"\b(plan|brief)\b", lower):
        return _call("show_plan", {}, usage, step)
    return _say(
        "I can help you plan this search. Paste the job description or attach it, and I'll "
        "draft a plan you can change before we start.",
        usage,
    )


def _change_from(text: str, view: JsonObject) -> tuple[str, Any] | None:
    brief = view.get("brief", {})
    role = _ROLE_CHANGE.search(text)
    if role:
        value = dict(brief.get("role", {}).get("value", {}))
        value[SECTION_WORDS[role.group(1).lower()]] = role.group(2).strip()
        return "role", value
    must = _MUST.search(text)
    if must:
        value = dict(brief.get("criteria", {}).get("value", {}))
        value["must"] = [*value.get("must", []), must.group(1).strip()]
        return "criteria", value
    return None


def _brief_summary(view: JsonObject) -> str:
    title = view.get("title", "this search")
    return f"The plan for {title} is below. Tell me what to change."


def _after_plan(history: list[Msg]) -> str:
    for m in history:
        if isinstance(m, AssistantTurn):
            for call in m.tool_calls:
                if call.name == "set_brief_section":
                    section = call.input.get("section", "plan")
                    return f"Done. I updated the {section} section."
    written = None
    for i, m in enumerate(history):
        if isinstance(m, AssistantTurn) and any(c.name == "write_brief" for c in m.tool_calls):
            nxt = history[i + 1] if i + 1 < len(history) else None
            if isinstance(nxt, ToolResults):
                written = nxt.results[-1].content
    if written is None:
        return "Here's the plan."
    title = written.get("title", "this role")
    kept = written.get("kept_because_the_recruiter_set_them") or []
    salary = written.get("brief", {}).get("role", {}).get("value", {}).get("salary", "")
    parts = [f"Here's a plan for {title}."]
    if kept:
        parts.append(f"I kept your {', '.join(kept)} as you set it.")
    if not salary:
        parts.append("The description doesn't give a salary range, so you may want to add one.")
    parts.append("Change anything here or on the card, then start the search when it's right.")
    return " ".join(parts)


# --- brief parsing, by pattern ---------------------------------------------------------------

CITIES = [
    "Toronto",
    "Vancouver",
    "Montreal",
    "Ottawa",
    "Calgary",
    "Edmonton",
    "Waterloo",
    "New York",
    "San Francisco",
    "Seattle",
    "Austin",
    "Boston",
    "Chicago",
    "Denver",
]
SKILLS = [
    "Go",
    "Java",
    "Python",
    "TypeScript",
    "React",
    "Kotlin",
    "Rust",
    "Ruby",
    "Postgres",
    "Kafka",
    "Kubernetes",
    "AWS",
    "GCP",
    "SQL",
    "dbt",
    "Airflow",
    "Snowflake",
    "Figma",
    "payments",
    "ledger",
    "machine learning",
]
LEVELS = ["Principal", "Staff", "Senior", "Lead", "Junior", "Intermediate"]
_SALARY = re.compile(
    r"\$\s?\d[\d,.]*\s?[kK]?(?:\s*(?:to|-|\u2013)\s*\$?\s?\d[\d,.]*\s?[kK]?)?(?:\s*(?:CAD|USD))?"
)
_YEARS_WORD = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "ten": 10,
}


def _description(user: str) -> str:
    match = re.search(r"<job_description>\s*(.*?)\s*</job_description>", user, re.S)
    return match.group(1) if match else user


def _first_sentence(text: str) -> str:
    body = re.sub(r"^Attached file[^\n]*\n", "", text.strip())
    first_line = body.splitlines()[0].strip() if body else ""
    first_line = re.sub(r"^(job title|title|role)\s*:\s*", "", first_line, flags=re.I)
    if 0 < len(first_line) <= 80 and not first_line.endswith(":"):
        return first_line.rstrip(". ")
    sentence = re.split(r"(?<=[a-z])\.\s", first_line)[0]
    return sentence[:80].rstrip(". ")


def fake_brief(user: str) -> JsonObject:
    text = _description(user)
    # With a file attached, the description is the file; the message around it is a note.
    attached = re.search(r'^Attached file "[^"]*"[^\n]*:\n', text, re.M)
    if attached:
        text = text[attached.end() :]
    body = "\n".join(ln for ln in text.splitlines() if ln.strip())
    title = _first_sentence(body) or "New search"
    title = re.split(r"(?<=[a-z])\.\s", title)[0]

    company = ""
    hiring = re.search(r"\b([A-Z][\w&]*(?: [A-Z][\w&]*)?) is (?:hiring|looking)", body)
    if hiring:
        company = hiring.group(1)
    else:
        at = re.search(r"\b(?:at|join)\s+([A-Z][\w&]+)", body)
        company = at.group(1) if at else ""

    cities = [c for c in CITIES if re.search(rf"\b{re.escape(c)}\b", body)]
    remote = re.search(r"remote(?:\s+in\s+(Canada|the US|the United States))?", body, re.I)
    location = " or ".join(cities[:2])
    if remote:
        where = f"remote in {remote.group(1)}" if remote.group(1) else "remote"
        location = f"{location} or {where}" if location else where.capitalize()

    level = next((lv for lv in LEVELS if re.search(rf"\b{lv}\b", title)), "")
    salary_match = _SALARY.search(body)
    salary = salary_match.group(0).strip() if salary_match else ""

    found = [s for s in SKILLS if re.search(rf"\b{re.escape(s)}\b", body, re.I)]
    years = None
    ym = re.search(r"\b(\d{1,2})\+?\s*(?:or more\s+)?years", body, re.I) or re.search(
        r"\b(two|three|four|five|six|seven|eight|ten)\s+or\s+more\s+years", body, re.I
    )
    if ym:
        raw = ym.group(1).lower()
        years = int(raw) if raw.isdigit() else _YEARS_WORD.get(raw)

    must = [f"{s} experience" if s.islower() else s for s in found[:3]]
    if years:
        must.append(f"{years}+ years of experience")
    nice = found[3:6]

    rubric_lines = [m for m in must[:3]] or ["Relevant experience"]
    rubric_lines += ["Seniority and scope", "Location fit"]
    weight = 100 // len(rubric_lines)
    rubric = [
        {
            "line": line,
            "detail": "",
            "weight": weight + (100 - weight * len(rubric_lines) if i == 0 else 0),
        }
        for i, line in enumerate(rubric_lines)
    ]

    return {
        "title": title,
        "role": {
            "title": title,
            "company": company,
            "location": location,
            "level": level,
            "salary": salary,
        },
        "objective": f"Hire one {title}{' at ' + company if company else ''}.",
        "criteria": {
            "must": must,
            "nice": nice,
            "titles": [title],
            "companies": [],
            "locations": cities[:3],
            "exclude": [],
        },
        "rubric": rubric,
        "line": 80,
        "sequence": [
            {"day": 0, "channel": "email", "label": "Intro"},
            {"day": 4, "channel": "email", "label": "Follow-up"},
        ],
        "handoff": [],
    }
