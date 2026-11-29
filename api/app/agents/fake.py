"""FakeLLM: a scripted stand-in for the Claude Messages API (plan section 7.1).

Tests and the end-to-end stack (`LLM=fake`) use it; nothing in CI calls the live API.

Two ways to drive it:

- **A script.** `FakeLLM([tool_turn(...), text_turn(...)], structured={"brief": {...}})` returns
  the turns in order and records what it was shown (`seen_history`, `seen_tools`,
  `seen_system`), for agent tests that assert exactly what a run does.
- **The scripted Planner and Sourcer** (no script given). It reads the conversation and
  answers the way the role would for the cases the end-to-end specs drive. The Planner: a pasted
  or attached job description gets a brief and a plan card, "set the bar to 85" and similar
  requests change a section, "start" starts the search, a pasted LinkedIn profile, profile URLs,
  a profile PDF or a CSV export is imported and shown on a people card, "find more people" asks
  the source job to run, "show the shortlist" shows the people card, "make Daniel's intro
  shorter" (or "rewrite", "redraft") reads the candidates and hands the named person's message
  back to the Writer with `rewrite_draft`, "make the answer to Maya shorter" (a rewrite that
  mentions an answer or a reply) reads the open replies and hands the named person's answer
  back with `rewrite_answer`, "how's it going" or "how are my searches doing" (or "reply
  rate", "pipeline", "stats") reads the numbers and shows the stats card, "what needs me"
  shows the needs card, the morning summary (a `<morning>` block) shows the needs and stats
  cards and writes two sentences from the facts, and anything else gets a short answer. The Sourcer
  (chosen when the tools include `search_people`) scores anyone
  waiting, searches, scores what it found and shows the proposed people. The Writer (chosen
  when the tools include `draft_message`) finds and verifies a work email for an email step,
  falls back to a LinkedIn note when there's no usable address, drafts from a template and
  shows the draft card. With no address it can check and no LinkedIn profile it drafts nothing,
  so the run ends in a notice with Draft again; asked again after the address couldn't be
  checked, it drafts the email anyway. A rewrite whose instructions ask for something shorter
  gets a shorter intro. Given a candidate's reply (`<reply>`), it drafts an answer that fits
  the intent and shows the reply card; asked for a new version (`<asked>`), it writes a
  shorter answer when the instructions say "short" and a reworded one otherwise.
- **Structured answers.** Brief parsing reads the description with simple patterns, scoring
  (`score`) checks each rubric line against the profile's words, years, seniority and location,
  profile reading (`profile`) uses the parsers in `app.imports`, and reading a reply
  (`classify`) looks for plain phrases: "unsubscribe" or "stop emailing" is an opt-out, "not
  interested" a decline, "not right now" or "a few months" not now, a question mark a question,
  and "sounds good", "happy to" or "interested" interest. A hand-off rule matches when the reply
  touches what it's about: pay ("salary", "pay", "compensation", "range"), a person ("speak
  with", "talk to someone", "call me"), rescheduling ("reschedule"), another offer ("competing
  offer", "another offer"), or the rule's own words. A reply containing "simulate an error"
  fails to be read; one containing "simulate an error once" fails the first time and is read
  on the next try (Read again).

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
            names = {t.name for t in tools}
            if "draft_message" in names or "draft_answer" in names:
                turn = writer_turn(history, usage)
            elif "search_people" in names:
                turn = sourcer_turn(history, usage)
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
        if name == "score":
            return Structured(fake_score(user), usage)
        if name == "profile":
            return Structured(fake_profile(user), usage)
        if name == "classify":
            return Structured(fake_classify(user), usage)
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
_FIND = re.compile(
    r"\b(?:find|source|look for|search for)\b.{0,20}\b(?:people|candidates|more)\b", re.I
)
_SHOW_PEOPLE = re.compile(
    r"\b(shortlist|who(?:'s| is) proposed|show (?:me )?(?:the )?(?:proposed )?people|"
    r"proposed people)\b",
    re.I,
)


_REWRITE = re.compile(
    r"\b(rewrite|redraft|re-draft|shorter|another version|different version)\b", re.I
)
_ANSWER = re.compile(r"\b(answers?|repl(?:y|ies)|response)\b", re.I)


def _named(text: str, candidates: list[Any]) -> JsonObject | None:
    """The candidate the recruiter named: by full name first, then by first name."""
    lower = text.lower()
    rows = [c for c in candidates if isinstance(c, dict) and c.get("name")]
    for c in rows:
        if str(c["name"]).lower() in lower:
            return c
    for c in rows:
        first = str(c["name"]).split()[0].lower()
        if re.search(rf"\b{re.escape(first)}\b", lower):
            return c
    return None


def _wants_import(text: str) -> bool:
    lines = {line.strip().lower() for line in text.splitlines()}
    return (
        bool(re.search(r'Attached file "[^"]+\.csv"', text, re.I))
        or "linkedin.com/in/" in text.lower()
        or "top skills" in lines
        or ("experience" in lines and "about" in lines)
    )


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
        if call.name == "import_candidates":
            return _call("show_people", {"filter": "new"}, usage, step)
        if call.name == "find_people":
            if result.get("people_search_connected"):
                return _say(
                    "I've asked the Sourcer to look now. New people will appear here in a minute "
                    "or two.",
                    usage,
                )
            return _say(
                "I've asked the Sourcer to run, but no people search is connected, so it can "
                "only score people already added. You can add a People Data Labs or Apollo key "
                "in Settings.",
                usage,
            )
        if call.name == "show_people":
            return _say(_after_people(history, result), usage)
        if call.name == "read_replies":
            open_replies = list(result.get("open_replies", []))
            named = _named(latest, [{**r, "name": r.get("candidate")} for r in open_replies])
            if named is None:
                if not open_replies:
                    return _say("There's no reply in this search waiting for an answer.", usage)
                return _say("Whose answer should I rewrite? Tell me their name.", usage)
            return _call(
                "rewrite_answer",
                {"reply_id": str(named["reply_id"]), "instructions": latest.strip()},
                usage,
                step,
            )
        if call.name == "rewrite_answer":
            name = str(result.get("candidate", "")).split()
            first = name[0] if name else "them"
            if not result.get("rewritten"):
                return _say(
                    f"The Writer couldn't write a new answer for {first}. "
                    f"{result.get('writer_note', '')}".strip(),
                    usage,
                )
            return _say(f"I've rewritten the answer to {first}. It's on the card.", usage)
        if call.name == "read_candidates" and _REWRITE.search(latest):
            person = _named(latest, list(result.get("candidates", [])))
            if person is None:
                return _say("Whose message should I rewrite? Tell me their name.", usage)
            return _call(
                "rewrite_draft",
                {"candidate_id": str(person["id"]), "instructions": latest.strip()},
                usage,
                step,
            )
        if call.name == "show_needs" and _MORNING in latest:
            facts = _morning_facts(latest)
            if facts.get("searches"):
                return _call("show_stats", {}, usage, step)
            return _say(fake_morning(facts), usage)
        if call.name == "show_stats" and _MORNING in latest:
            return _say(fake_morning(_morning_facts(latest)), usage)
        if call.name == "read_stats":
            return _call("show_stats", {}, usage, step)
        if call.name == "show_stats":
            return _say(_after_stats(history), usage)
        if call.name == "show_needs":
            return _say(_after_needs(result), usage)
        if call.name == "rewrite_draft":
            name = str(result.get("candidate", "")).split()
            first = name[0] if name else "them"
            return _say(
                f"I've asked the Writer for a new version of the message to {first}. It will "
                "appear here in a minute.",
                usage,
            )
        return _say("Done.", usage)

    if _MORNING in latest:
        return _call("show_needs", {}, usage, step)
    if _wants_import(latest):
        return _call("import_candidates", {"notes": ""}, usage, step)
    if _REWRITE.search(latest) and _ANSWER.search(latest) and len(latest) < 200:
        return _call("read_replies", {"candidate_id": ""}, usage, step)
    if _REWRITE.search(latest) and len(latest) < 200:
        return _call("read_candidates", {"limit": 50}, usage, step)
    if _FIND.search(latest):
        return _call("find_people", {}, usage, step)
    if "Attached file" in latest or len(latest) >= 200:
        return _call("write_brief", {"notes": ""}, usage, step)
    if _NEEDS.search(latest) and len(latest) < 200:
        return _call("show_needs", {}, usage, step)
    if _STATS.search(latest) and len(latest) < 200:
        return _call("read_stats", {}, usage, step)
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
    if _SHOW_PEOPLE.search(latest):
        return _call("show_people", {"filter": "proposed"}, usage, step)
    return _say(
        "I can help you plan this search. Paste the job description or attach it, and I'll "
        "draft a plan you can change before we start.",
        usage,
    )


_MORNING = "<morning>"
_MORNING_BLOCK = re.compile(r"<morning>(.*?)</morning>", re.S)
_NEEDS = re.compile(
    r"\b(what needs me|needs (?:me|my attention)|waiting (?:on|for) me|what(?:'s| is) waiting)\b",
    re.I,
)
_STATS = re.compile(
    r"\b(how(?:'s| is| are)\b.{0,40}\b(?:going|doing)|reply rate|pipeline|funnel|stats|"
    r"numbers)\b",
    re.I,
)


def _morning_facts(text: str) -> JsonObject:
    found = _MORNING_BLOCK.search(text)
    if not found:
        return {}
    try:
        value = json.loads(found.group(1))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def fake_morning(facts: JsonObject) -> str:
    """The scripted Planner's two-sentence morning summary, from the `<morning>` facts."""
    yesterday = facts.get("yesterday") or {}
    sent = int(yesterday.get("messages_sent") or 0)
    got = int(yesterday.get("replies") or 0)
    if sent or got:
        first = (
            f"Yesterday {_plural(sent, 'message', 'messages')} went out and "
            f"{_plural(got, 'reply', 'replies')} came in."
        )
    else:
        first = "Your searches were quiet yesterday: nothing went out and no replies came in."
    waiting = [w for w in facts.get("waiting_on_the_recruiter") or [] if w.get("count")]
    if not waiting:
        return f"{first} Nothing needs you this morning."
    total = sum(int(w["count"]) for w in waiting)
    lead = waiting[0]
    return (
        f"{first} {_plural(total, 'thing needs', 'things need')} you, so start with "
        f"{str(lead.get('label', '')).lower()}."
    )


def _after_stats(history: list[Msg]) -> str:
    numbers: JsonObject | None = None
    for i, m in enumerate(history):
        if isinstance(m, AssistantTurn) and any(c.name == "read_stats" for c in m.tool_calls):
            nxt = history[i + 1] if i + 1 < len(history) else None
            if isinstance(nxt, ToolResults):
                numbers = nxt.results[-1].content
    if numbers is None:
        return "Here are the numbers."
    funnel = numbers.get("funnel") or {}
    contacted = int(funnel.get("contacted") or 0)
    rate = numbers.get("reply_rate")
    if not contacted:
        qualified = int(funnel.get("qualified") or 0)
        return (
            f"Nobody has been contacted yet. {_plural(qualified, 'person clears', 'people clear')} "
            "the bar so far."
        )
    return (
        f"{_plural(contacted, 'person has', 'people have')} been contacted and "
        f"{int(funnel.get('replied') or 0)} replied, a reply rate of {rate}%."
    )


def _after_needs(shown: JsonObject) -> str:
    total = int(shown.get("total") or 0)
    if not total:
        return "Nothing is waiting on you right now."
    groups = shown.get("groups") or []
    lead = str(groups[0].get("label", "")).lower() if groups else "the first item"
    return f"{_plural(total, 'thing is', 'things are')} waiting on you. Start with {lead}."


def _after_people(history: list[Msg], shown: JsonObject) -> str:
    imported = None
    for i, m in enumerate(history):
        if isinstance(m, AssistantTurn) and any(
            c.name == "import_candidates" for c in m.tool_calls
        ):
            nxt = history[i + 1] if i + 1 < len(history) else None
            if isinstance(nxt, ToolResults):
                imported = nxt.results[-1].content
    if imported is None:
        total = shown.get("total", 0)
        if not total:
            return "Nobody is waiting on you in this search right now."
        return (
            f"Here {'is the 1 person' if total == 1 else f'are the {total} people'} waiting on you."
        )
    added = int(imported.get("added", 0))
    already = int(imported.get("already_in_search", 0))
    scored = len(imported.get("scored", []))
    proposed = int(imported.get("proposed", 0))
    line = imported.get("line", 80)
    if not added:
        parts = ["Everyone there is already in this search, so I didn't add anyone."]
    else:
        parts = [f"I added {'1 person' if added == 1 else f'{added} people'}."]
        if scored:
            parts.append(
                f"{proposed} of {scored} scored clear your bar of {line}."
                if scored > 1
                else (
                    "They clear your bar." if proposed else f"They score below your bar of {line}."
                )
            )
        if already:
            parts.append(f"{already} {'was' if already == 1 else 'were'} already here.")
    if imported.get("not_scored_yet"):
        parts.append(f"{imported['not_scored_yet']} aren't scored yet; I'll score them next.")
    for problem in imported.get("problems", [])[:2]:
        parts.append(str(problem))
    return " ".join(parts)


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


# --- the scripted Sourcer --------------------------------------------------------------------

_BACKLOG = re.compile(r"^Not scored yet: (.+)$", re.M)


def _trigger(history: list[Msg]) -> str:
    for m in history:
        if isinstance(m, UserText):
            return m.text
    return ""


def _results(history: list[Msg], name: str) -> list[JsonObject]:
    out: list[JsonObject] = []
    for i, m in enumerate(history):
        if isinstance(m, AssistantTurn):
            nxt = history[i + 1] if i + 1 < len(history) else None
            if not isinstance(nxt, ToolResults):
                continue
            for call, result in zip(m.tool_calls, nxt.results, strict=False):
                if call.name == name and not result.is_error:
                    out.append(result.content)
    return out


def sourcer_turn(history: list[Msg], usage: Usage) -> LLMTurn:
    trigger = _trigger(history)
    step = sum(1 for m in history if isinstance(m, ToolResults))
    connected = "People search: connected" in trigger
    backlog = _BACKLOG.search(trigger)
    searched = bool(_results(history, "search_people")) or any(
        isinstance(m, AssistantTurn) and any(c.name == "search_people" for c in m.tool_calls)
        for m in history
    )

    last = _last_call(history)
    if last is None:
        if backlog:
            ids = [i.strip() for i in backlog.group(1).split(",") if i.strip()]
            return _call("score_candidate", {"candidate_ids": ids[:25]}, usage, step)
        if connected:
            return _call("search_people", {"limit": 10}, usage, step)
        return _say("There's nobody new to score and no people search to run.", usage)

    call, result, failed = last
    scored = [s for r in _results(history, "score_candidate") for s in r.get("scored", [])]
    if failed:
        if scored:
            return _call("show_people", {"filter": "proposed"}, usage, step)
        return _say(f"I couldn't look for people today. {result.get('error', '')}".strip(), usage)
    if call.name == "score_candidate":
        if connected and not searched:
            return _call("search_people", {"limit": 10}, usage, step)
        return _call("show_people", {"filter": "proposed"}, usage, step)
    if call.name == "search_people":
        added = [a["id"] for a in result.get("added", [])]
        if added:
            return _call("score_candidate", {"candidate_ids": added[:25]}, usage, step)
        if scored:
            return _call("show_people", {"filter": "proposed"}, usage, step)
        if result.get("errors"):
            return _say(f"I couldn't search today. {'; '.join(result['errors'])}.", usage)
        return _say("Nobody new matched the brief today.", usage)
    if call.name == "show_people":
        proposed = sum(1 for s in scored if s.get("proposed"))
        n = len(scored)
        who = "1 person" if n == 1 else f"{n} people"
        if not proposed:
            return _say(f"I scored {who}. Nobody new clears your bar yet.", usage)
        clear = "1 clears" if proposed == 1 else f"{proposed} clear"
        return _say(f"I scored {who}, and {clear} your bar.", usage)
    return _say("Done.", usage)


# --- scoring and profile reading, by pattern -------------------------------------------------

_STOP = {
    "and",
    "or",
    "the",
    "a",
    "an",
    "in",
    "of",
    "to",
    "at",
    "for",
    "with",
    "on",
    "as",
    "experience",
    "production",
    "years",
    "year",
    "plus",
    "strong",
    "solid",
    "good",
    "relevant",
    "background",
    "knowledge",
    "skills",
    "work",
    "working",
    "systems",
}
_SENIOR = re.compile(r"\b(senior|staff|principal|lead|head|manager|director|sr\.?)\b", re.I)


def _block(user: str, tag: str) -> Any:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", user, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def _verdict(line: JsonObject, role: JsonObject, person: JsonObject) -> JsonObject:
    text = f"{line.get('line', '')} {line.get('detail', '')}".lower()
    title = str(person.get("title", ""))
    company = str(person.get("company", ""))
    where = f"{title} at {company}" if company else title
    location = str(person.get("location", ""))
    years = person.get("years")
    skills = [str(s) for s in person.get("skills", [])]
    career = [c for c in person.get("career", []) if isinstance(c, dict)]
    summary = str(person.get("summary", ""))

    def verdict(result: str, evidence: str) -> JsonObject:
        return {"line": line.get("line", ""), "result": result, "evidence": evidence}

    if re.search(r"\byears?\b", text):
        need_match = re.search(r"(\d+)", text)
        need = int(need_match.group(1)) if need_match else 5
        if not isinstance(years, int | float):
            return verdict("missed", "The profile doesn't say how long they've worked.")
        result = "met" if years >= need else "partial" if years >= need - 2 else "missed"
        return verdict(result, f"About {years:g} years of experience.")
    if re.search(r"\b(senior|seniority|scope|level|leadership)\b", text):
        if _SENIOR.search(title):
            return verdict("met", f"{where}.")
        if title:
            return verdict("partial", f"{where}, below senior level.")
        return verdict("missed", "No current title in the profile.")
    if "location" in text:
        wanted = [str(x) for x in role.get("locations", [])] + [str(role.get("location", ""))]
        places = {w.strip().lower() for x in wanted for w in re.split(r",| or |/", x) if w.strip()}
        places.discard("")
        lowered = location.lower()
        if any(p in lowered for p in places if p not in ("canada", "remote", "remote in canada")):
            return verdict("met", f"Based in {location}.")
        if lowered and (
            ("canada" in lowered and any("canada" in p for p in places))
            or ("remote" in lowered and any("remote" in p for p in places))
        ):
            return verdict("partial", f"Based in {location}.")
        if not lowered:
            return verdict("missed", "No location in the profile.")
        return verdict("missed", f"Based in {location}.")

    words = [w for w in re.findall(r"[a-z][a-z0-9+#.]*", text) if w not in _STOP and len(w) > 1]
    if not words:
        return verdict("missed", "Nothing in the profile to check this against.")

    def find(word: str) -> str | None:
        pattern = re.compile(rf"\b{re.escape(word)}\b", re.I)
        if pattern.search(title):
            return f"{where}."
        for skill in skills:
            if pattern.search(skill):
                return f"Lists {skill} as a skill."
        for c in career:
            blob = f"{c.get('title', '')} {c.get('detail', '')}"
            if pattern.search(blob):
                detail = str(c.get("detail", ""))[:80]
                where_then = f"{c.get('title', '')} at {c.get('company', '')}"
                return f"{where_then}: {detail}" if detail else f"{where_then}."
        if pattern.search(summary):
            return summary.split(". ")[0][:120].rstrip(".") + "."
        return None

    hits = [(w, e) for w in words if (e := find(w))]
    either = " or " in text
    if hits and (either or len(hits) * 2 >= len(words)):
        return verdict("met", hits[0][1])
    if hits:
        return verdict("partial", hits[0][1])
    return verdict("missed", f"No sign of {line.get('line', '').lower()} in the profile.")


def fake_score(user: str) -> JsonObject:
    rubric = _block(user, "rubric") or []
    role = _block(user, "role") or {}
    person = _block(user, "profile") or {}
    return {"verdicts": [_verdict(line, role, person) for line in rubric if isinstance(line, dict)]}


_LABELLED = re.compile(
    r"^\s*(name|title|role|company|location|skills|linkedin|email)\s*:\s*(.+)$", re.I | re.M
)
NOT_A_PROFILE: JsonObject = {"name": "", "email": None, "linkedin": None, "profile": {}}


def _labelled_profile(text: str) -> JsonObject | None:
    """A profile written as "Name: ...", "Title: ...", one field per line (a note from an ATS
    or a recruiter's own format), which the LinkedIn parsers don't read but a model would."""
    fields = {k.lower(): v.strip() for k, v in _LABELLED.findall(text)}
    if not fields.get("name"):
        return None
    from app.imports import normalize_linkedin, work_email

    return {
        "name": fields["name"],
        "email": work_email(fields.get("email")),
        "linkedin": normalize_linkedin(fields.get("linkedin")),
        "profile": {
            "title": fields.get("title") or fields.get("role", ""),
            "company": fields.get("company", ""),
            "location": fields.get("location", ""),
            "skills": [x.strip() for x in fields.get("skills", "").split(",") if x.strip()],
        },
    }


def fake_profile(user: str) -> JsonObject:
    """Reads a profile the way the model would for the cases the specs drive: the LinkedIn
    parsers' answer when it has something to score, a labelled "Name: ..." profile, and an empty
    name (not a profile) for anything else, such as an instruction or a note."""
    from app.imports import parse_linkedin_pdf, parse_profile_text

    kind = re.search(r"<kind>(\w+)</kind>", user)
    text_match = re.search(r"<text>\s*(.*?)\s*</text>", user, re.S)
    text = text_match.group(1) if text_match else user
    labelled = _labelled_profile(text)
    if labelled is not None:
        return labelled
    if kind and kind.group(1) == "pdf":
        found = parse_linkedin_pdf(text)
        people = [found] if found else []
    else:
        people = parse_profile_text(text).people
    if not people:
        return NOT_A_PROFILE
    p = people[0]
    if not p.profile.title and not p.profile.career and not p.linkedin:
        return NOT_A_PROFILE
    return {
        "name": p.name,
        "email": p.email,
        "linkedin": p.linkedin,
        "profile": p.profile.model_dump(mode="json", by_alias=True),
    }


# --- the scripted Writer ---------------------------------------------------------------------


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def fake_message(
    role: JsonObject, person: JsonObject, step: JsonObject, channel: str, *, short: bool = False
) -> JsonObject:
    """A message the way the Writer would draft it, from a template. `short` is the version a
    recruiter gets after asking for a shorter one."""
    name = str(person.get("name", "")).strip()
    first = name.split()[0] if name else "there"
    title = str(role.get("title") or "role").strip()
    company = str(role.get("company") or "").strip()
    at = f" at {company}" if company else ""
    sender = str(role.get("recruiter") or "").strip()
    their = str(person.get("title") or "").strip()
    where = str(person.get("company") or "").strip()
    work = f"your work as {their}{f' at {where}' if where else ''}" if their else "your background"
    number = int(step.get("number", 0) or 0)
    if channel == "linkedin":
        body = (
            f"Hi {first}, I'm hiring {_article(title)} {title}{at} and {work} stood out. "
            "Open to a short chat?"
        )
        return {"subject": "", "body": body[:300]}
    if number == 0 and short:
        body = (
            f"Hi {first},\n\nI'm hiring {_article(title)} {title}{at}. Open to a short call?"
            f"\n\n{sender}"
        )
        return {"subject": f"{title}{at}", "body": body.strip()}
    if number == 0:
        body = (
            f"Hi {first},\n\nI'm hiring {_article(title)} {title}{at}. {work[0].upper()}"
            f"{work[1:]} stood out to me.\n\nWould you be open to a short call next week?"
            f"\n\n{sender}"
        )
        return {"subject": f"{title}{at}", "body": body.strip()}
    body = (
        f"Hi {first},\n\nI wanted to follow up on my note about the {title} role{at}. If now "
        f"isn't a good time, no problem. Would a short call next week work?\n\n{sender}"
    )
    return {"subject": "", "body": body.strip()}


_OPT_OUT = re.compile(
    r"\b(unsubscribe|stop (?:emailing|contacting|writing)|remove me|take me off|"
    r"do not (?:contact|email)|don't (?:contact|email) me)\b",
    re.I,
)
_DECLINE = re.compile(
    r"\b(not interested|no thanks|no, thanks|not for me|i'll pass|happy where i am)\b", re.I
)
_NOT_NOW = re.compile(
    r"\b(not right now|not now|a few months|next quarter|maybe later|later this year|"
    r"not looking right now|bad time|check back)\b",
    re.I,
)
_INTERESTED = re.compile(r"\b(sounds good|happy to|interested|let's talk|i'd love|keen)\b", re.I)
HANDOFF_WORDS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("pay", "salary", "compensation"), ("salary", "pay ", "pay?", "compensation", "range")),
    (
        ("person", "human", "someone"),
        ("speak with", "speak to", "talk to someone", "call me", "a person", "on the phone"),
    ),
    (("reschedul",), ("reschedule", "move our call", "push our call")),
    (("offer",), ("another offer", "competing offer", "other offer")),
]


_FAILED_ONCE: set[str] = set()


def fake_classify(user: str) -> JsonObject:
    """Reading a reply the way the classifier would, from plain phrases."""
    reply = str(_block(user, "reply") or "")
    rules = [str(r) for r in (_block(user, "rules") or [])]
    lower = reply.lower()
    if "simulate an error once" in lower:
        # Fails the first time this reply is read in this process, then reads it, so a spec can
        # drive Read again to a reading that works.
        if reply not in _FAILED_ONCE:
            _FAILED_ONCE.add(reply)
            raise LLMError("The fake model failed on purpose.")
    elif "simulate an error" in lower:
        raise LLMError("The fake model failed on purpose.")
    if _OPT_OUT.search(reply):
        intent = "opt_out"
    elif _DECLINE.search(reply):
        intent = "decline"
    elif _NOT_NOW.search(reply):
        intent = "not_now"
    elif "?" in reply:
        intent = "question"
    elif _INTERESTED.search(reply):
        intent = "interested"
    else:
        intent = "question"
    handoff = None
    if intent not in ("decline", "opt_out"):
        for rule in rules:
            low = rule.lower()
            if low in lower:
                handoff = rule
                break
            for topics, words in HANDOFF_WORDS:
                if any(t in low for t in topics) and any(w in lower + " " for w in words):
                    handoff = rule
                    break
            if handoff:
                break
    first = _first_sentence(reply.strip()) or "They replied."
    summary = {
        "opt_out": "Asks not to be contacted again.",
        "decline": "Says they're not interested.",
        "not_now": "Says now isn't a good time.",
        "interested": "Says they're interested and open to a call.",
    }.get(intent, f'Asks: "{first[:140]}"')
    return {"intent": intent, "summary": summary, "handoff": handoff}


def fake_answer(
    role: JsonObject, person: JsonObject, reply: JsonObject, *, asked: JsonObject | None = None
) -> str:
    first = str(person.get("name", "")).split()[0] if person.get("name") else "there"
    sender = str(role.get("recruiter") or "").strip()
    title = str(role.get("title") or "role").strip()
    intent = str(reply.get("intent", "question"))
    if asked is not None:
        if "short" in str(asked.get("instructions", "")).lower():
            body = {
                "interested": f"Thanks {first}. Does Tuesday afternoon work for a short call?",
                "not_now": f"Understood, {first}. May I check back in a few months?",
            }.get(intent, f"Good question, {first}. I'll find out and get back to you.")
        else:
            body = {
                "interested": f"Great to hear, {first}. Could we find 20 minutes this week?",
                "not_now": f"Thanks {first}, that makes sense. I'll check back later in the year.",
            }.get(
                intent,
                f"Thanks {first}. Let me confirm the details on the {title} role and come back "
                "to you this week.",
            )
        return f"{body}\n\n{sender}".strip()
    if intent == "interested":
        body = (
            f"Thanks {first}, glad to hear it. Would Tuesday or Wednesday afternoon work for a "
            "20 minute call?"
        )
    elif intent == "not_now":
        body = (
            f"Thanks for letting me know, {first}. Would it be all right if I checked back in a "
            "few months?"
        )
    else:
        body = (
            f"Thanks for the question, {first}. I'll find out the details on the {title} role "
            "and come back to you. Would a short call this week help in the meantime?"
        )
    return f"{body}\n\n{sender}".strip()


def reply_turn(history: list[Msg], usage: Usage) -> LLMTurn:
    trigger = _trigger(history)
    role = _block(trigger, "role") or {}
    person = _block(trigger, "candidate") or {}
    reply = _block(trigger, "reply") or {}
    reply_id = str(reply.get("id", ""))
    n = sum(1 for m in history if isinstance(m, ToolResults))
    first = str(person.get("name", "")).split()[0] if person.get("name") else "They"
    asked = _block(trigger, "asked")
    last = _last_call(history)
    if last is None:
        body = fake_answer(role, person, reply, asked=asked)
        args = {"reply_id": reply_id, "body": body, "subject": ""}
        return _call("draft_answer", args, usage, n)
    call, result, failed = last
    if failed:
        return _say(
            f"I couldn't draft an answer for {first}. {result.get('error', '')}".strip(), usage
        )
    if call.name == "draft_answer":
        return _call("show_reply", {"reply_id": reply_id}, usage, n)
    if asked is not None:
        short = "short" in str(asked.get("instructions", "")).lower()
        return _say(
            f"Here's a {'shorter' if short else 'new'} version of the answer to {first}.", usage
        )
    intent = str(reply.get("intent", "question"))
    lead = {
        "interested": f"{first} is interested. Here's an answer proposing a call.",
        "not_now": f"{first} says now isn't a good time. Here's a short answer.",
    }.get(intent, f"{first} asked a question. Here's an answer to check before it goes.")
    return _say(lead, usage)


def writer_turn(history: list[Msg], usage: Usage) -> LLMTurn:
    trigger = _trigger(history)
    if "<reply>" in trigger:
        return reply_turn(history, usage)
    role = _block(trigger, "role") or {}
    person = _block(trigger, "candidate") or {}
    step = _block(trigger, "step") or {}
    n = sum(1 for m in history if isinstance(m, ToolResults))
    cid = str(person.get("id", ""))
    name = str(person.get("name", "")).strip()
    first = name.split()[0] if name else "them"
    planned = str(step.get("channel", "email"))
    linkedin = person.get("linkedin")
    email = person.get("email")
    status = str(person.get("email_status", "missing"))
    asked = _block(trigger, "asked") or {}
    short = "short" in str(asked.get("instructions", "")).lower()
    for found in _results(history, "find_email"):
        email = found.get("email") or email
        status = str(found.get("email_status") or ("found" if email else "missing"))
    for checked in _results(history, "verify_email"):
        status = str(checked.get("result", status))

    def draft(channel: str) -> LLMTurn:
        text = fake_message(role, person, step, channel, short=short)
        args = {"candidate_id": cid, "channel": channel, **text}
        return _call("draft_message", args, usage, n)

    def decide() -> LLMTurn:
        if email and status in ("verified", "risky"):
            return draft("email")
        if linkedin:
            return draft("linkedin")
        return _say(
            f"I couldn't find a usable work email for {first}, and there's no LinkedIn profile "
            "to write to.",
            usage,
        )

    last = _last_call(history)
    if last is None:
        if planned == "linkedin":
            if linkedin:
                return draft("linkedin")
            if email and status in ("verified", "risky"):
                return draft("email")
            return _say(f"There's no LinkedIn profile for {first} to write to.", usage)
        if not email:
            return _call("find_email", {"candidate_id": cid}, usage, n)
        if status == "found":
            return _call("verify_email", {"candidate_id": cid}, usage, n)
        return decide()

    call, result, failed = last
    if failed:
        if call.name in ("find_email", "verify_email") and linkedin:
            return draft("linkedin")
        # Asked again after the address couldn't be checked: the send job checks it again
        # before the email goes, so the draft can use it.
        if call.name == "verify_email" and email and asked.get("after_failure"):
            return draft("email")
        return _say(f"I couldn't write to {first}. {result.get('error', '')}".strip(), usage)
    if call.name == "find_email":
        if result.get("found") and status == "found":
            return _call("verify_email", {"candidate_id": cid}, usage, n)
        return decide()
    if call.name == "verify_email":
        return decide()
    if call.name == "draft_message":
        return _call("show_draft", {"message_id": result.get("message_id", "")}, usage, n)
    if call.name == "show_draft":
        drafted = _drafted(history)
        channel = str(drafted.get("channel", planned))
        approved = drafted.get("status") == "approved"
        if int(step.get("number", 0) or 0) > 0:
            text = f"Here's the follow-up to {first}."
            if approved:
                text += " It's approved and goes on schedule."
        elif channel == "linkedin" and planned == "email":
            text = (
                f"I couldn't find a usable work email for {first}, so I wrote a LinkedIn note "
                "instead."
            )
        elif channel == "linkedin":
            text = f"Here's a LinkedIn note for {first}."
        elif asked.get("instructions"):
            text = f"Here's a new version of the intro for {first}."
        elif status == "risky":
            text = (
                f"Here's an intro for {first}. Their address is risky: the domain accepts any "
                "mail, so it may not reach them."
            )
        else:
            text = f"Here's an intro for {first}. Their work email is verified."
        return _say(text, usage)
    return _say("Done.", usage)


def _drafted(history: list[Msg]) -> JsonObject:
    """The last draft_message call's input and result, merged."""
    out: JsonObject = {}
    for i, m in enumerate(history):
        if isinstance(m, AssistantTurn):
            nxt = history[i + 1] if i + 1 < len(history) else None
            if not isinstance(nxt, ToolResults):
                continue
            for call, result in zip(m.tool_calls, nxt.results, strict=False):
                if call.name == "draft_message" and not result.is_error:
                    out = {**call.input, **result.content}
    return out
