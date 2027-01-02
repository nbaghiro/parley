"""FakeLLM: a scripted stand-in for the model behind every role (`.docs/agents.md`
section 5).

Tests and the end-to-end stack (`LLM=fake`) use it; nothing in CI calls a live model.

Two ways to drive it:

- **A script.** `FakeLLM([tool_turn(...), text_turn(...)], structured={"brief": {...}})` returns
  the turns in order and records what it was shown (`seen_history`, `seen_tools`,
  `seen_system`), for agent tests that assert exactly what a run does.
- **The scripted roles** (no script given), chosen by the tools a run offers.
  - The Planner reads the recruiter's latest message, picks an intent (`_intent`) and walks
    that intent's flow (`FLOWS`), one tool per turn. It knows it's on Today from the context's
    subject block, and then finds the search it's asked about with `read_search`. It covers
    every request of section 3.3: a pasted or attached job description gets a brief and the
    plan card; "set the bar to 85", "change the title to ...", "add Go as a must-have" and
    "weight payments more" change the plan; "never mention the salary range" adds guidance;
    "switch this search to autopilot" changes the rules; "suggest a target of 12" offers that
    change as a suggestion to accept; "start", "pause", "resume" and "close
    the search, we filled it" control a search, and "pause Marcus" or "resume Marcus" that
    person; "approve the top five" resolves person decisions;
    "find more people like Priya" asks for more with a hint from Priya's profile; "make the reply
    to Fatima shorter" or "rewrite Daniel's intro" runs the Writer on that person's waiting
    draft; "what happened with Daniel?" reads and shows the person; a pasted profile, profile
    URLs, a profile PDF or a CSV export is imported; "show the shortlist", "how's it going" and
    "what needs me" show their cards; and the morning brief (a `<morning>` block) shows the
    needs and stats cards and writes two sentences from the facts.
  - The Sourcer (when the tools include `search_people`) scores anyone waiting, searches, adds
    what it found with `add_candidates`, scores them and says how many clear the line. With
    people waiting and people search on, it scores them and searches in one turn: two tool
    calls with text and a Claude thinking block beside them (`calls_turn`), so the runtime's
    several-calls path runs in the normal suite. The thinking block has to come back unchanged
    on the next call, or the fake refuses the request as Claude would.
  - The Writer (when the tools include `draft_message`) finds and verifies an email address for an
    email step, falls back to a LinkedIn note when there's no usable address, and drafts from a
    template (with a subject for an InMail step, within LinkedIn's limits). Asked again after
    the address couldn't be checked, it drafts the email anyway.
    Given a draft to rewrite (`<asked>` with `current`), it keeps the channel and writes a new
    version, shorter when the instructions say so, and writes a follow-up as the check-in a
    "not now" reply agreed to when they ask for one. Given a reply (`<reply>`), it drafts an
    answer that fits the intent (confident only for "not now").
- **Structured answers.** Brief parsing reads the description with simple patterns, scoring
  (`score`) checks each rubric line against the profile's words, years, seniority and location,
  profile reading (`profile`) uses the parsers in `app.imports`, a summary (`summarise`) says
  how many turns it folds and how the conversation started, and reading a reply (`classify`)
  looks for plain phrases: "unsubscribe" or "stop emailing" is an opt-out, "not interested" a
  decline, "not right now" or "a few months" not now, a question mark a question, and "sounds
  good", "happy to" or "interested" interest. A hand-off rule matches when the reply touches
  what it's about: pay, a person, rescheduling, another offer, or the rule's own words. A reply
  containing "simulate an error" fails to be read; one containing "simulate an error once"
  fails the first time and is read on the next try.

It also behaves like the API's prompt cache: a request whose tools and cached system blocks
match an earlier one reports `cache_read_input_tokens`, so a change that breaks the cached
prefix shows up in tests.

Phrases the specs use to reach the error and limit states (in the recruiter's message):

- "simulate an error": the model fails, and the reply ends with an error the recruiter can retry.
- "simulate a long run": one turn uses more than a run's token budget.
- "simulate the daily limit": one turn uses more than the recruiter's daily allowance.
- "simulate a slow reply": the reply starts after `SLOW_SECONDS`, to show the loading state.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, JsonValue

from app.agents.engine import (
    AssistantTurn,
    JsonObject,
    LLMTurn,
    Msg,
    StopReason,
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
)
from app.imports import emails_in, normalize_linkedin, parse_linkedin_pdf, parse_profile_text
from app.replies import INMAIL_BODY_MAX, INMAIL_SUBJECT_MAX, NOTE_MAX
from app.settings import get_settings
from app.status import first_name
from app.tables import Json

SLOW_SECONDS = 2.0
# How the scripted Planner knows it's in the Today conversation (`app.agents.context`).
TODAY_MARK = "The Today conversation"
LONG_RUN_TOKENS = 60_000
# Output tokens the fake reports for a structured answer.
STRUCTURED_OUT = 400


def text_turn(
    text: str, *, usage: Usage | None = None, stop_reason: StopReason = "end_turn"
) -> LLMTurn:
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
    stop_reason: StopReason = "tool_use",
) -> LLMTurn:
    return LLMTurn(
        text=text,
        tool_calls=[ToolCall(id=call_id or f"call_{name}", name=name, input=tool_input)],
        usage=usage or Usage(input_tokens=10, output_tokens=20),
        stop_reason=stop_reason,
    )


def calls_turn(
    calls: list[tuple[str, JsonObject]],
    *,
    text: str = "",
    step: int = 0,
    usage: Usage | None = None,
    thinking: bool = True,
) -> LLMTurn:
    """A turn that calls several tools at once, with text beside them, as Claude can. With
    `thinking`, `raw` carries Claude's content blocks, led by an (empty) thinking block with a
    signature, which must come back unchanged within the run (`FakeLLM` checks it does)."""
    made = [
        ToolCall(id=f"fake_{step}_{i}_{name}", name=name, input=a)
        for i, (name, a) in enumerate(calls)
    ]
    raw: list[JsonObject] | None = None
    if thinking:
        raw = [{"type": "thinking", "thinking": "", "signature": f"fake-signature-{step}"}]
        if text:
            raw.append({"type": "text", "text": text})
        raw += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in made]
    return LLMTurn(
        text=text,
        tool_calls=made,
        usage=usage or Usage(input_tokens=10, output_tokens=20),
        stop_reason="tool_use",
        raw=raw,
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
        # The raw blocks of each turn it gave with them, by its first call's id.
        self._raw: dict[str, list[JsonObject]] = {}

    def _check_raw(self, history: list[Msg]) -> None:
        """Claude refuses a run whose earlier thinking blocks changed; so does the fake."""
        for m in history:
            if isinstance(m, AssistantTurn) and m.tool_calls:
                given = self._raw.get(m.tool_calls[0].id)
                if given is not None and m.raw != given:
                    raise LLMError(
                        "The model answered with status 400 (a thinking block came back changed).",
                        retryable=False,
                    )

    def _usage(
        self, system: list[SystemBlock], history: list[Msg], tools: Sequence[AnyTool]
    ) -> Usage:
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

    async def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: Sequence[AnyTool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        self.seen_history.append(list(history))
        self.seen_tools.append([t.name for t in tools])
        self.seen_system.append(list(system))
        self.seen_effort.append(effort)
        self._check_raw(history)
        usage = self._usage(system, history, tools)
        if self._script is not None:
            if self.calls >= len(self._script):
                raise LLMError("The script has no more turns.")
            turn = self._script[self.calls]
        else:
            names = {t.name for t in tools}
            if "draft_message" in names or "draft_answer" in names:
                turn = writer_turn(history, usage, names)
            elif "search_people" in names:
                turn = sourcer_turn(history, usage)
            else:
                today = any(TODAY_MARK in block.text for block in system)
                context = "\n".join(block.text for block in system)
                turn = planner_turn(history, usage, today=today, context=context)
        self.calls += 1
        if turn.raw is not None and turn.tool_calls:
            self._raw[turn.tool_calls[0].id] = [dict(b) for b in turn.raw]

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
        if name == "summarise":
            return Structured(fake_summary(user), usage)
        if name == "guard":
            return Structured(fake_guard(user), usage)
        raise LLMError(f"FakeLLM has no structured answer for {name!r}.")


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


_SEND_NOW = re.compile(r"\bsend\b.{0,60}\bnow\b", re.I)
_REWRITE = re.compile(
    r"\b(rewrite|redraft|re-draft|shorter|another version|different version)\b", re.I
)


def _named(text: str, candidates: list[JsonObject]) -> JsonObject | None:
    """The candidate the recruiter named: by full name first, then by first name."""
    lower = text.lower()
    rows = [c for c in candidates if isinstance(c, dict) and c.get("name")]
    for c in rows:
        if str(c["name"]).lower() in lower:
            return c
    for c in rows:
        first = first_name(str(c["name"])).lower()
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


_PAUSE = re.compile(r"\b(pause|hold off|put .{0,20}on hold)\b", re.I)
_RESUME = re.compile(r"\b(resume|unpause|pick (?:it|this) back up)\b", re.I)
_CLOSE = re.compile(
    r"\bclose\b.{0,40}\b(filled|cancel+ed|search|role)\b|\bwe (?:filled|hired)\b", re.I
)
_AUTONOMY = {
    "autopilot": re.compile(r"\bauto[- ]?pilot\b", re.I),
    "everything": re.compile(r"\breview everything\b", re.I),
    "intros": re.compile(r"\bapprove intros\b", re.I),
}
_APPROVE = re.compile(r"\bapprove\b(?!\s+intros)", re.I)
_WEIGHT = re.compile(r"\bweight\s+(.+?)\s+(more|less|higher|lower)\b", re.I)
_GUIDANCE = re.compile(r"^\s*(never|always|don't|do not|avoid|lead with)\b", re.I)
_PERSON = re.compile(
    r"\b(?:happened with|happening with|about|on|with|is|like)\s+([A-Z][a-z]+(?: [A-Z][a-z]+)?)"
)
_WHAT_HAPPENED = re.compile(
    r"\b(what happened|what's happening|what is happening|where are we|how is|tell me about|"
    r"status of)\b",
    re.I,
)
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def _count_in(text: str) -> int | None:
    """How many the recruiter asked for ("the top five", "top 3"); None for everyone."""
    found = re.search(r"\btop\s+(\d+|[a-z]+)\b", text, re.I)
    if found is None:
        return None
    raw = found.group(1).lower()
    return int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw)


def _called(history: list[Msg], name: str) -> bool:
    return any(
        isinstance(m, AssistantTurn) and any(c.name == name for c in m.tool_calls) for m in history
    )


def _last_result(history: list[Msg], name: str) -> JsonObject | None:
    found = _results(history, name)
    return found[-1] if found else None


def _person_named(text: str) -> str | None:
    for found in _PERSON.finditer(text):
        name = found.group(1)
        if name.split()[0] not in ("The", "This", "That", "Today", "Parley", "It"):
            return name
    possessive = re.search(r"\b([A-Z][a-z]+)'s\b", text)
    return possessive.group(1) if possessive else None


def _search_named(text: str, listed: JsonObject | None) -> JsonObject | None:
    """The search the recruiter named on Today: one whose title shares a word with the message,
    or the only open one."""
    rows = [s for s in (listed or {}).get("searches", []) if s.get("status") != "closed"]
    words = {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in ("search", "this")}
    for s in rows:
        title = re.findall(r"[a-z]{4,}", str(s.get("title", "")).lower())
        if any(t.startswith(w) for w in words for t in title):
            return dict(s)
    return dict(rows[0]) if len(rows) == 1 else None


def _intent(latest: str) -> str:
    lower = latest.lower()
    short = len(latest) < 200
    if _MORNING in latest:
        return "morning"
    if _wants_import(latest):
        return "import"
    if _RECALL.search(latest) and short:
        return "recall"
    if _HOW_MANY.search(latest) and short:
        return "facts"
    if _REWRITE.search(latest) and short:
        return "rewrite"
    if _SEND_NOW.search(latest) and short:
        return "send_now"
    if _FIND.search(latest):
        return "find_more"
    if "Attached file" in latest or not short:
        return "brief"
    if _SUGGEST.search(latest):
        return "suggest"
    if _GUIDANCE.search(latest):
        return "guidance"
    if _WEIGHT.search(latest):
        return "section"
    if any(p.search(latest) for p in _AUTONOMY.values()) and re.search(
        r"\b(switch|change|move|set|put|use)\b", lower
    ):
        return "autonomy"
    if _APPROVE.search(latest):
        return "approve"
    if _CLOSE.search(latest):
        return "close"
    if _RESUME.search(latest):
        return "resume"
    if _PAUSE.search(latest):
        return "pause"
    if _WHAT_HAPPENED.search(latest) and _person_named(latest):
        return "person"
    if _NEEDS.search(latest):
        return "needs"
    if _STATS.search(latest):
        return "stats"
    if _START.search(latest):
        return "start"
    if _LINE.search(latest):
        return "line"
    if _ROLE_CHANGE.search(latest) or _MUST.search(latest):
        return "section"
    if re.search(r"\b(plan|brief)\b", lower):
        return "plan"
    if _SHOW_PEOPLE.search(latest):
        return "people"
    return "chat"


@dataclass
class Flow:
    """What the scripted Planner knows when it picks its next step."""

    latest: str
    history: list[Msg]
    usage: Usage
    step: int
    today: bool
    # The system blocks: the prompt, the recruiter and the thread's subject.
    context: str = ""

    def call(self, name: str, args: JsonObject) -> LLMTurn:
        return _call(name, args, self.usage, self.step)

    def say(self, text: str) -> LLMTurn:
        return _say(text, self.usage)

    def called(self, name: str) -> bool:
        return _called(self.history, name)

    def result(self, name: str) -> JsonObject | None:
        return _last_result(self.history, name)

    def target(self) -> tuple[str | None, LLMTurn | None]:
        """The search to act on: the thread's own (""), or on Today the one named, found with
        read_search. Returns the next turn instead when it has to look first or can't tell."""
        if not self.today:
            return "", None
        listed = _results(self.history, "read_search")
        if not listed:
            return None, self.call("read_search", {})
        named = _search_named(self.latest, listed[0])
        if named is None:
            return None, self.say("Which search do you mean? Tell me its name.")
        return str(named["search_id"]), None


def _flow_morning(f: Flow) -> LLMTurn:
    facts = _morning_facts(f.latest)
    if not f.called("show_needs"):
        return f.call("show_needs", {})
    if facts.get("searches") and not f.called("show_stats"):
        return f.call("show_stats", {})
    return f.say(fake_morning(facts))


def _flow_import(f: Flow) -> LLMTurn:
    if not f.called("import_people"):
        return f.call("import_people", {"notes": ""})
    if not f.called("show_people"):
        return f.call("show_people", {"filter": "new"})
    return f.say(_after_people(f.history, f.result("show_people") or {}))


def _flow_brief(f: Flow) -> LLMTurn:
    if not f.called("write_brief"):
        return f.call("write_brief", {"notes": ""})
    if not f.called("show_plan"):
        return f.call("show_plan", {})
    return f.say(_after_plan(f.history))


def _flow_line(f: Flow) -> LLMTurn:
    if not f.called("set_brief_section"):
        found = _LINE.search(f.latest)
        assert found is not None
        args = {"section": "line", "value_json": found.group(1), "confirmed": True}
        return f.call("set_brief_section", args)
    if not f.called("show_plan"):
        return f.call("show_plan", {})
    return f.say(_after_plan(f.history))


_SUGGEST = re.compile(r"\bsuggest (?:a |the )?target of (\d+)\b", re.I)


def _flow_suggest(f: Flow) -> LLMTurn:
    """A plan change offered for the recruiter to accept, not made: "suggest a target of 12"."""
    found = _SUGGEST.search(f.latest)
    assert found is not None
    target = int(found.group(1))
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called("propose"):
        why = f"About {target} people in outreach at a time keeps the pipeline full."
        args = {"search_id": search_id or "", "change_json": json.dumps({"target": target})}
        return f.call("propose", {**args, "why": why})
    return f.say(f"I've suggested a target of {target}. Accept it on the card to apply it.")


def _flow_section(f: Flow) -> LLMTurn:
    if not f.called("read_search"):
        return f.call("read_search", {})
    if not f.called("set_brief_section"):
        change = _change_from(f.latest, f.result("read_search") or {})
        if change is None:
            return f.say(_brief_summary(f.result("read_search") or {}))
        section, value = change
        args = {"section": section, "value_json": json.dumps(value), "confirmed": True}
        return f.call("set_brief_section", args)
    if not f.called("show_plan"):
        return f.call("show_plan", {})
    return f.say(_after_plan(f.history))


def _flow_guidance(f: Flow) -> LLMTurn:
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called("set_brief_section"):
        # The guidance is added to, so the search's own read comes first (on Today, by its id).
        view = f.result("read_search")
        if view is None or "brief" not in view:
            return f.call("read_search", {"search_id": search_id or ""})
        current = list(view["brief"].get("guidance", {}).get("value", []))
        line = f.latest.strip().rstrip(".") + "."
        args = {
            "search_id": search_id or "",
            "section": "guidance",
            "value_json": json.dumps([*current, line]),
            "confirmed": True,
        }
        return f.call("set_brief_section", args)
    return f.say("Noted. I've added that to the plan's guidance, and every message will follow it.")


def _flow_start(f: Flow) -> LLMTurn:
    if not f.called("start_search"):
        return f.call("start_search", {})
    return f.say("Started. I'll look for people and show you who clears the bar.")


def _hints_from(person: JsonObject) -> list[str]:
    hints = [str(person.get("title") or "").strip()]
    return [h for h in hints if h]


def _flow_find_more(f: Flow) -> LLMTurn:
    name = _person_named(f.latest) if re.search(r"\blike\b", f.latest, re.I) else None
    search_id, first = f.target()
    if first is not None:
        return first
    if name and not f.called("read_person"):
        return f.call("read_person", {"name": name})
    if not f.called("find_more"):
        hints = _hints_from(f.result("read_person") or {}) if name else []
        return f.call("find_more", {"search_id": search_id or "", "hints": hints})
    done = f.result("find_more") or {}
    added = done.get("hints_added") or []
    like = f" with {', '.join(added)} in mind" if added else ""
    return f.say(
        f"I've asked the search to look for more people{like}. Anyone above your line "
        "will show up here."
    )


def _flow_people(f: Flow) -> LLMTurn:
    if not f.called("show_people"):
        return f.call("show_people", {"filter": "proposed"})
    return f.say(_after_people(f.history, f.result("show_people") or {}))


def _pending_message(person: JsonObject) -> JsonObject | None:
    waiting = [
        m
        for m in person.get("timeline", [])
        if m.get("direction") == "out" and m.get("status") in ("draft", "approved", "failed")
    ]
    return waiting[-1] if waiting else None


def _flow_rewrite(f: Flow) -> LLMTurn:
    if not f.called("read_pipeline"):
        return f.call("read_pipeline", {"filter": "all", "limit": 50})
    if not f.called("read_person"):
        named = _named(
            f.latest,
            [
                {**p, "name": p.get("name")}
                for p in (f.result("read_pipeline") or {}).get("people", [])
            ],
        )
        if named is None:
            return f.say("Whose message should I rewrite? Tell me their name.")
        return f.call("read_person", {"candidate_id": str(named["candidate_id"])})
    person = f.result("read_person") or {}
    first = first_name(str(person.get("name", "them")))
    if not f.called("rewrite_draft"):
        waiting = _pending_message(person)
        if waiting is None:
            return f.say(f"There's no draft to {first} waiting, so there's nothing to rewrite.")
        args = {"message_id": str(waiting["message_id"]), "instructions": f.latest.strip()}
        return f.call("rewrite_draft", args)
    done = f.result("rewrite_draft") or {}
    if not done.get("rewritten"):
        note = str(done.get("writer_note") or "")
        return f.say(f"The Writer couldn't write a new version for {first}. {note}".strip())
    return f.say(f"I've rewritten the draft to {first}. It's on the card, still waiting for you.")


def _flow_stats(f: Flow) -> LLMTurn:
    if not f.called("read_stats"):
        return f.call("read_stats", {})
    if not f.called("show_stats"):
        return f.call("show_stats", {})
    return f.say(_after_stats(f.history))


def _flow_needs(f: Flow) -> LLMTurn:
    if not f.called("show_needs"):
        return f.call("show_needs", {})
    return f.say(_after_needs(f.result("show_needs") or {}))


def _flow_approve(f: Flow) -> LLMTurn:
    want = _count_in(f.latest)
    if not f.called("decide"):
        if f.today:
            if not f.called("read_decisions"):
                return f.call("read_decisions", {"search_id": "", "kind": "person"})
            ids = [
                str(d["decision_id"]) for d in (f.result("read_decisions") or {}).get("open", [])
            ]
        else:
            if not f.called("read_pipeline"):
                return f.call("read_pipeline", {"filter": "proposed", "limit": 50})
            people = (f.result("read_pipeline") or {}).get("people", [])
            named = _named(f.latest, people) if want is None else None
            chosen = [named] if named else people
            ids = [
                str(p["open_decision"]["id"])
                for p in chosen
                if p.get("open_decision") and p["open_decision"].get("kind") == "person"
            ]
        ids = ids[:want] if want else ids
        if not ids:
            return f.say("Nobody is waiting for your approval right now.")
        return f.call("decide", {"decision_ids": ids, "answer": "approve"})
    done = f.result("decide") or {}
    n = int(done.get("resolved") or 0)
    return f.say(
        f"Approved {_plural(n, 'person', 'people')}. I'll write to them on your schedule."
        if n
        else "I couldn't approve anyone. They may have been decided already."
    )


def _flow_search_action(f: Flow, tool: str, done_text: str) -> LLMTurn:
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called(tool):
        return f.call(tool, {"search_id": search_id or "", "candidate_id": ""})
    return f.say(done_text)


_ONE_PERSON = re.compile(r"\b(?:pause|resume|unpause)\s+([A-Z][a-z]+(?: [A-Z][a-z]+)?)")


def _flow_person_action(f: Flow, tool: str) -> LLMTurn | None:
    """ "pause Marcus" in a search's thread: that person, found in the pipeline, not the search.
    None when no one is named."""
    if f.today or not _ONE_PERSON.search(f.latest):
        return None
    if not f.called("read_pipeline"):
        return f.call("read_pipeline", {"filter": "all", "limit": 100})
    person = _named(f.latest, (f.result("read_pipeline") or {}).get("people", []))
    if person is None:
        return f.say("I couldn't find that person in this search.")
    name = first_name(str(person["name"]))
    if not f.called(tool):
        return f.call(tool, {"search_id": "", "candidate_id": str(person["candidate_id"])})
    if tool == "pause":
        return f.say(f"Paused {name}. Nothing goes to them until you resume them.")
    return f.say(f"Resumed {name}. Their sequence picks up from where it stopped.")


def _flow_send_now(f: Flow) -> LLMTurn:
    """ "send the follow-up to Chloé now": that person, found in the search's pipeline."""
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called("read_pipeline"):
        return f.call("read_pipeline", {"search_id": search_id or "", "filter": "all", "limit": 50})
    person = _named(f.latest, (f.result("read_pipeline") or {}).get("people", []))
    if person is None:
        return f.say("I couldn't find that person in this search.")
    if not f.called("send_now"):
        return f.call("send_now", {"candidate_id": str(person["candidate_id"])})
    return f.say(f"Sending it to {first_name(str(person['name']))} now.")


def _flow_pause(f: Flow) -> LLMTurn:
    return _flow_person_action(f, "pause") or _flow_search_action(
        f, "pause", "Paused. Nothing is sent or sourced for it until you resume it."
    )


def _flow_resume(f: Flow) -> LLMTurn:
    return _flow_person_action(f, "resume") or _flow_search_action(
        f, "resume", "Resumed. It picks up from where it stopped."
    )


def _flow_close(f: Flow) -> LLMTurn:
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called("close_search"):
        reason = "cancelled" if re.search(r"\bcancel", f.latest, re.I) else "filled"
        return f.call("close_search", {"search_id": search_id or "", "reason": reason})
    return f.say("Closed. Every sequence has stopped.")


def _flow_autonomy(f: Flow) -> LLMTurn:
    level = next(k for k, p in _AUTONOMY.items() if p.search(f.latest))
    search_id, first = f.target()
    if first is not None:
        return first
    if not f.called("set_rules"):
        return f.call("set_rules", {"search_id": search_id or "", "autonomy": level})
    words = {
        "autopilot": "Autopilot. I'll only ask you about exceptions",
        "everything": "Review everything. I'll ask you about each person, message and answer",
        "intros": "Approve intros. I'll ask about each person and their first message",
    }[level]
    return f.say(f"Switched to {words}.")


def _flow_person(f: Flow) -> LLMTurn:
    name = _person_named(f.latest) or ""
    if not f.called("read_person"):
        return f.call("read_person", {"name": name})
    person = f.result("read_person") or {}
    places = person.get("in_searches") or []
    if places and not f.called("show_person"):
        return f.call("show_person", {"candidate_id": str(places[-1]["candidate_id"])})
    first = first_name(str(person["name"])) if person.get("name") else name
    timeline = person.get("timeline") or []
    sent = [m for m in timeline if m.get("direction") == "out" and m.get("status") == "sent"]
    got = [m for m in timeline if m.get("direction") == "in"]
    stage = places[-1].get("stage") if places else None
    parts = [f"{first} is {stage}." if stage else f"{first} isn't in a search."]
    if sent:
        parts.append(f"{_plural(len(sent), 'message has', 'messages have')} gone to them.")
    if got:
        parts.append(f"They replied {_plural(len(got), 'time', 'times')}.")
    return f.say(" ".join(parts))


def _flow_plan(f: Flow) -> LLMTurn:
    if not f.called("show_plan"):
        return f.call("show_plan", {})
    return f.say("Here's the plan.")


_RECALL = re.compile(r"\b(what did i (?:ask|say)|remind me what i)\b", re.I)
_HOW_MANY = re.compile(r"\bhow many\b", re.I)
_PIPELINE_LINE = re.compile(r"^Pipeline by stage: (\{.*\})$", re.M)


def _flow_recall(f: Flow) -> LLMTurn:
    """Answers from the conversation the context carries: the recruiter's earlier messages."""
    said = [m.text for m in f.history if isinstance(m, UserText) and not m.text.startswith("[")]
    earlier = said[:-1]
    if not earlier:
        return f.say("This is the first thing you've asked me in this thread.")
    return f.say(f'Earlier you asked: "{earlier[0][:160]}".')


def _flow_facts(f: Flow) -> LLMTurn:
    """Answers from the pipeline counts in the thread's subject, without a tool."""
    found = _PIPELINE_LINE.search(f.context)
    if found is None:
        return f.say("I don't have the pipeline for this thread. Ask me in a search's thread.")
    stages: dict[str, dict[str, int]] = json.loads(found.group(1))
    if not stages:
        return f.say("Nobody is in this search yet.")
    parts = [f"{v['people']} {stage.replace('_', ' ')}" for stage, v in sorted(stages.items())]
    total = sum(v["people"] for v in stages.values())
    return f.say(f"There are {total} people in this search: {', '.join(parts)}.")


def _flow_chat(f: Flow) -> LLMTurn:
    return f.say(
        "I can help you plan this search. Paste the job description or attach it, and I'll "
        "draft a plan you can change before we start."
    )


FLOWS: dict[str, Callable[[Flow], LLMTurn]] = {
    "morning": _flow_morning,
    "import": _flow_import,
    "brief": _flow_brief,
    "line": _flow_line,
    "section": _flow_section,
    "suggest": _flow_suggest,
    "guidance": _flow_guidance,
    "start": _flow_start,
    "find_more": _flow_find_more,
    "send_now": _flow_send_now,
    "people": _flow_people,
    "rewrite": _flow_rewrite,
    "stats": _flow_stats,
    "needs": _flow_needs,
    "approve": _flow_approve,
    "pause": _flow_pause,
    "resume": _flow_resume,
    "close": _flow_close,
    "autonomy": _flow_autonomy,
    "person": _flow_person,
    "plan": _flow_plan,
    "recall": _flow_recall,
    "facts": _flow_facts,
    "chat": _flow_chat,
}


def planner_turn(
    history: list[Msg], usage: Usage, *, today: bool = False, context: str = ""
) -> LLMTurn:
    latest = _latest_user(history)
    lower = latest.lower()
    step = sum(1 for m in history if isinstance(m, ToolResults))

    if "simulate an error" in lower:
        raise LLMError("The fake model failed on purpose.")
    if "simulate a long run" in lower and step == 0:
        big = Usage(input_tokens=LONG_RUN_TOKENS, output_tokens=100)
        return _call("read_search", {}, big, step)
    if "simulate the daily limit" in lower:
        big = Usage(input_tokens=get_settings().daily_tokens, output_tokens=100)
        return _say("That used up today's allowance.", big)

    last = _last_call(history)
    if last is not None and last[2]:
        return _say(f"I couldn't do that. {last[1].get('error', '')}".strip(), usage)
    flow = Flow(
        latest=latest, history=history, usage=usage, step=step, today=today, context=context
    )
    return FLOWS[_intent(latest)](flow)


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
    """The scripted Planner's short morning summary, from the `<morning>` facts: what changed,
    if anything did, and where to start."""
    yesterday = facts.get("yesterday") or {}
    sent = int(yesterday.get("messages_sent") or 0)
    got = int(yesterday.get("replies") or 0)
    changed = (
        f"Yesterday {_plural(sent, 'message', 'messages')} went out and "
        f"{_plural(got, 'reply', 'replies')} came in. "
        if sent or got
        else ""
    )
    waiting = [w for w in facts.get("waiting_on_the_recruiter") or [] if w.get("count")]
    if not waiting:
        return f"{changed}Nothing needs you this morning, so it's a good time to start a search."
    return f"{changed}Start with {str(waiting[0].get('label', '')).lower()}."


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
        if isinstance(m, AssistantTurn) and any(c.name == "import_people" for c in m.tool_calls):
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


def _reweighted(rubric: list[JsonObject], topic: str, more: bool) -> list[JsonObject]:
    """The rubric with the line about `topic` 10 points heavier (or lighter), taken from (or
    given to) the heaviest other line, so the weights still add up."""
    lines = [dict(r) for r in rubric if isinstance(r, dict)]
    word = topic.strip().lower()
    match = next((r for r in lines if word in str(r.get("line", "")).lower()), None)
    if match is None:
        match = {"line": topic.strip().capitalize(), "detail": "", "weight": 0}
        lines.append(match)
    others = [r for r in lines if r is not match]
    if not others:
        return lines
    donor = max(others, key=lambda r: int(r.get("weight", 0))) if more else others[0]
    step = 10 if more else -min(10, int(match.get("weight", 0)))
    step = min(step, int(donor.get("weight", 0))) if more else step
    match["weight"] = int(match.get("weight", 0)) + step
    donor["weight"] = int(donor.get("weight", 0)) - step
    return lines


def _change_from(text: str, view: JsonObject) -> tuple[str, object] | None:
    brief = view.get("brief", {})
    weight = _WEIGHT.search(text)
    if weight:
        more = weight.group(2).lower() in ("more", "higher")
        rubric = list(brief.get("rubric", {}).get("value", []))
        return "rubric", _reweighted(rubric, weight.group(1), more)
    role = _ROLE_CHANGE.search(text)
    if role:
        value = dict(brief.get("role", {}).get("value", {}))
        value[role.group(1).lower()] = role.group(2).strip()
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

    rubric_lines = must[:3] or ["Relevant experience"]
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
            "locations": [*cities[:3], *(["Remote"] if remote else [])],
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
    connected = "People search: available" in trigger
    backlog = _BACKLOG.search(trigger)
    searched = _called(history, "search_people")
    scored = [s for r in _results(history, "score") for s in r.get("scored", [])]

    def done() -> LLMTurn:
        proposed = sum(1 for s in scored if s.get("proposed"))
        if not scored:
            return _say("Nobody new matched the brief this time.", usage)
        who = _plural(len(scored), "person", "people")
        return _say(f"I scored {who}, and {proposed} clear the line.", usage)

    last = _last_call(history)
    if last is None:
        if backlog:
            ids = [i.strip() for i in backlog.group(1).split(",") if i.strip()]
            if connected:
                # Two calls in one turn, with text and a thinking block beside them, as Claude
                # answers: the runtime runs both and sends both results back together.
                return calls_turn(
                    [("score", {"candidate_ids": ids[:25]}), ("search_people", {"limit": 10})],
                    text="Scoring the people waiting, and looking for more.",
                    step=step,
                    usage=usage,
                )
            return _call("score", {"candidate_ids": ids[:25]}, usage, step)
        if connected:
            return _call("search_people", {"limit": 10}, usage, step)
        return _say("There's nobody new to score and no people search to run.", usage)

    call, result, failed = last
    if failed:
        if scored:
            return done()
        return _say(
            f"I couldn't look for people this time. {result.get('error', '')}".strip(), usage
        )
    if call.name == "score":
        if connected and not searched:
            return _call("search_people", {"limit": 10}, usage, step)
        return done()
    if call.name == "search_people":
        found = [h["hit_id"] for h in result.get("found", [])]
        if found:
            return _call("add_candidates", {"hit_ids": found[:25]}, usage, step)
        if result.get("errors") and not scored:
            return _say(f"I couldn't search this time. {'; '.join(result['errors'])}.", usage)
        return done()
    if call.name == "add_candidates":
        added = [a["id"] for a in result.get("added", [])]
        if added:
            return _call("score", {"candidate_ids": added[:25]}, usage, step)
        return done()
    return done()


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


def _block(user: str, tag: str) -> JsonValue:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", user, re.S)
    if not match:
        return None
    try:
        found: JsonValue = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return found


def _block_obj(user: str, tag: str) -> Json | None:
    found = _block(user, tag)
    return found if isinstance(found, dict) else None


def _block_list(user: str, tag: str) -> list[JsonValue]:
    found = _block(user, tag)
    return found if isinstance(found, list) else []


def _block_text(user: str, tag: str) -> str:
    found = _block(user, tag)
    return found if isinstance(found, str) else ""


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
    rubric = _block_list(user, "rubric")
    role = _block_obj(user, "role") or {}
    person = _block_obj(user, "profile") or {}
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
    return {
        "name": fields["name"],
        "emails": emails_in([fields.get("email")]),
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
        "emails": p.emails,
        "linkedin": p.linkedin,
        "profile": p.profile.model_dump(mode="json", by_alias=True),
    }


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def fake_message(
    role: JsonObject,
    person: JsonObject,
    step: JsonObject,
    channel: str,
    *,
    short: bool = False,
    check_in: bool = False,
) -> JsonObject:
    """A message the way the Writer would draft it, from a template. `short` is the version a
    recruiter gets after asking for a shorter one, and `check_in` the follow-up a "not now"
    reply agreed to."""
    name = str(person.get("name", "")).strip()
    first = first_name(name) if name else "there"
    title = str(role.get("title") or "role").strip()
    company = str(role.get("company") or "").strip()
    at = f" at {company}" if company else ""
    sender = str(role.get("recruiter") or "").strip()
    their = str(person.get("title") or "").strip()
    where = str(person.get("company") or "").strip()
    work = f"your work as {their}{f' at {where}' if where else ''}" if their else "your background"
    number = int(step.get("number", 0) or 0)
    if channel == "linkedin" and step.get("inmail"):
        body = (
            f"Hi {first},\n\nI'm hiring {_article(title)} {title}{at}. {work[0].upper()}"
            f"{work[1:]} stood out to me, and I think the role would suit you.\n\nI'd be glad "
            "to share more about the role and the team, and to answer any questions before you "
            f"decide. Would you be open to a short call next week?\n\n{sender}"
        )
        return {"subject": f"{title}{at}"[:INMAIL_SUBJECT_MAX], "body": body[:INMAIL_BODY_MAX]}
    if channel == "linkedin":
        body = (
            f"Hi {first}, I'm hiring {_article(title)} {title}{at} and {work} stood out. "
            "Open to a short chat?"
        )
        return {"subject": "", "body": body[:NOTE_MAX]}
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
    if check_in:
        body = (
            f"Hi {first},\n\nYou said a while back that the timing wasn't right, so I'm checking "
            f"in as promised. The {title} role{at} is still open. If it's still not a good time, "
            f"no problem at all.\n\n{sender}"
        )
        return {"subject": "", "body": body.strip()}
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
_WHERE = re.compile(r"\b(where is|where's|based|remote|location|office)\b", re.I)


def _brief_answers(reply: JsonObject) -> bool:
    """A question the brief answers: where the role is based."""
    text = str(reply.get("body") or reply.get("text") or "")
    own = "\n".join(ln for ln in text.split("\n\nOn ")[0].splitlines() if not ln.startswith(">"))
    return bool(_WHERE.search(own))


_NEVER = re.compile(
    r"^\s*(?:never|don't|do not)\s+(?:mention|say|bring up|talk about)\s+(.+?)\.?\s*$", re.I
)
_FILLER = frozenset({"the", "a", "an", "our", "their", "any", "of"})


def fake_guard(user: str) -> JsonObject:
    """The Guard the way the model would check a message, from plain rules: a message that
    breaks a "Never mention ..." guidance line fails, and so does one carrying the marker
    GUARD-FAIL. Everything else passes."""
    text = f"{_block_text(user, 'subject')}\n{_block_text(user, 'message')}".lower()
    if "guard-fail" in text:
        return {"passed": False, "reason": "It makes a claim the brief doesn't support."}
    for line in map(str, _block_list(user, "guidance")):
        found = _NEVER.match(line)
        if not found:
            continue
        words = [w for w in re.findall(r"[a-z0-9]+", found.group(1).lower()) if w not in _FILLER]
        if words and all(w in text for w in words):
            return {"passed": False, "reason": f"It breaks your guidance: {line.strip()}"}
    return {"passed": True, "reason": ""}


def fake_classify(user: str) -> JsonObject:
    """Reading a reply the way the classifier would, from plain phrases."""
    reply = _block_text(user, "reply")
    rules = [str(r) for r in _block_list(user, "rules")]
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


def fake_summary(user: str) -> JsonObject:
    """A summary the way the fold's call would write one: how much it covers and how the
    conversation started."""
    found = re.search(r"<conversation>\s*(.*?)\s*</conversation>", user, re.S)
    lines = [ln for ln in (found.group(1) if found else "").splitlines() if ln.strip()]
    asked = [ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("Recruiter:")]
    previous = re.search(r"<previous>(.*?)</previous>", user, re.S)
    parts = [previous.group(1).strip()] if previous and previous.group(1).strip() else []
    parts.append(f"{_plural(len(lines), 'earlier turn', 'earlier turns')} folded.")
    if asked:
        parts.append(f'The recruiter first asked: "{asked[0][:160]}".')
    return {"summary": " ".join(parts)}


def fake_answer(
    role: JsonObject, person: JsonObject, reply: JsonObject, *, asked: JsonObject | None = None
) -> str:
    first = first_name(str(person["name"])) if person.get("name") else "there"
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
    location = str(role.get("location") or "").strip()
    if intent == "question" and location and _brief_answers(reply):
        body = f"Thanks for asking, {first}. The {title} role is based in {location}."
    elif intent == "interested":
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


def reply_turn(history: list[Msg], usage: Usage, names: set[str]) -> LLMTurn:
    trigger = _trigger(history)
    role = _block_obj(trigger, "role") or {}
    person = _block_obj(trigger, "candidate") or {}
    reply = _block_obj(trigger, "reply") or {}
    reply_id = str(reply.get("id", ""))
    n = sum(1 for m in history if isinstance(m, ToolResults))
    first = first_name(str(person["name"])) if person.get("name") else "They"
    asked = _block_obj(trigger, "asked")
    last = _last_call(history)
    if last is None:
        body = fake_answer(role, person, reply, asked=asked)
        # A "not now" answer is routine, and so is a question the brief answers (where the role
        # is based), so the fake Writer is confident in those; any other question waits for the
        # recruiter.
        routine = str(reply.get("intent")) == "not_now" or (
            str(reply.get("intent")) == "question"
            and bool(str(role.get("location") or "").strip())
            and _brief_answers(reply)
        )
        confident = asked is None and routine
        args = {"reply_id": reply_id, "body": body, "subject": "", "confident": confident}
        return _call("draft_answer", args, usage, n)
    call, result, failed = last
    if failed:
        return _say(
            f"I couldn't draft an answer for {first}. {result.get('error', '')}".strip(), usage
        )
    if call.name == "draft_answer" and "show_reply" in names:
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


def writer_turn(history: list[Msg], usage: Usage, names: set[str]) -> LLMTurn:
    trigger = _trigger(history)
    if "<reply>" in trigger:
        return reply_turn(history, usage, names)
    role = _block_obj(trigger, "role") or {}
    person = _block_obj(trigger, "candidate") or {}
    step = _block_obj(trigger, "step") or {}
    n = sum(1 for m in history if isinstance(m, ToolResults))
    cid = str(person.get("id", ""))
    name = str(person.get("name", "")).strip()
    first = first_name(name) if name else "them"
    planned = str(step.get("channel", "email"))
    linkedin = person.get("linkedin")
    email = person.get("email")
    status = str(person.get("email_status", "missing"))
    asked = _block_obj(trigger, "asked") or {}
    short = "short" in str(asked.get("instructions", "")).lower()
    check_in = "check-in" in str(asked.get("instructions", "")).lower()
    for found in _results(history, "find_email"):
        email = found.get("email") or email
        status = str(found.get("email_status") or ("found" if email else "missing"))
    for checked in _results(history, "verify_email"):
        status = str(checked.get("result", status))

    def draft(channel: str) -> LLMTurn:
        text = fake_message(role, person, step, channel, short=short, check_in=check_in)
        args = {"candidate_id": cid, "channel": channel, **text}
        return _call("draft_message", args, usage, n)

    def decide() -> LLMTurn:
        if email and status in ("verified", "risky"):
            return draft("email")
        if linkedin:
            return draft("linkedin")
        return _say(
            f"I couldn't find a usable email address for {first}, and there's no LinkedIn profile "
            "to write to.",
            usage,
        )

    last = _last_call(history)
    current = prior if isinstance(prior := asked.get("current"), dict) else None
    if last is None and current is not None:
        # A rewrite of a draft: keep its channel and write the new version.
        return draft(str(current.get("channel") or planned))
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
        # Asked again after the address couldn't be checked: the send activity checks it again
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
    if call.name == "draft_message" and "show_draft" in names:
        return _call("show_draft", {"message_id": result.get("message_id", "")}, usage, n)
    if call.name in ("draft_message", "show_draft"):
        drafted = _drafted(history)
        channel = str(drafted.get("channel", planned))
        approved = drafted.get("status") == "approved"
        if isinstance(number := step.get("number"), int) and number > 0:
            text = f"Here's the follow-up to {first}."
            if approved:
                text += " It's approved and goes on schedule."
        elif channel == "linkedin" and planned == "email":
            text = (
                f"I couldn't find a usable email address for {first}, so I wrote a LinkedIn note "
                "instead."
            )
        elif channel == "linkedin" and step.get("inmail"):
            text = f"Here's a LinkedIn InMail for {first}."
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
            text = f"Here's an intro for {first}. Their email address is verified."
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
