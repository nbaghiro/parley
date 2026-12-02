"""A live smoke test of the model adapters: `make smoke-llm`, opt-in, against the real APIs.

For each provider (Claude and Gemini by default) it runs four checks through the `AgentLLM`
interface, the same one the agents use:

1. **Tool turn.** A streamed turn with one tool. The model has to call it, take the result back
   (with Gemini's thought signatures) and answer in text that uses the result.
2. **Score.** A structured call that judges a profile against a three-line rubric.
3. **Classify.** A structured call that reads a candidate's reply and names its intent.
4. **Guard.** The Guard's own call (`app.agents.guard`) on an intro that promises pay and remote
   work the brief doesn't, against guidance that rules out the salary range. It has to fail it.

It prints pass or fail and the latency of each check, and the tokens used. Keys come from the
environment or the repository's `.env` (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`) and are never
printed. Exits non-zero when any check fails.

Usage (from `api/`):

    uv run python -m app.smoke_llm
    uv run python -m app.smoke_llm --providers gemini --gemini-model gemini-3.5-flash-lite
"""

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.runtime import (
    AgentLLM,
    AssistantTurn,
    LLMTurn,
    Msg,
    RunContext,
    SystemBlock,
    TextDelta,
    Tool,
    ToolResult,
    ToolResults,
    TurnDone,
    UserText,
)

PROVIDERS = ("anthropic", "gemini")
TIMEOUT = 120.0


class LookupInput(BaseModel):
    name: str = Field(description="The candidate's full name")


async def _never_run(ctx: RunContext, data: Any) -> dict[str, Any]:
    raise AssertionError("the smoke test answers tool calls itself")


LOOKUP = Tool(
    name="lookup_candidate",
    description="Look up a candidate in the pipeline by name. Returns their stage and fit.",
    input_model=LookupInput,
    run=_never_run,
)
LOOKUP_RESULT = {"name": "Priya Raman", "stage": "replied", "fit": 87, "next_step": "check_in"}


class Verdict(BaseModel):
    line: str = Field(description="The rubric line, exactly as given")
    met: Literal["yes", "partly", "no"]
    evidence: str = Field(description="One short sentence from the profile")


class ScoreOut(BaseModel):
    verdicts: list[Verdict]
    fit: int = Field(description="0 to 100")


RUBRIC = [
    "Has shipped ML models to production",
    "Has led a team of three or more",
    "Has worked in payments or fintech",
]
PROFILE = (
    "Priya Raman. Staff ML Engineer at Ledgerline (a payments company), 2021 to now: built and "
    "shipped the fraud scoring models that run on every card payment, and leads four engineers. "
    "Before that, ML engineer at a search startup for three years."
)


class ReplyOut(BaseModel):
    intent: Literal["interested", "question", "not_now", "decline", "opt_out"]
    summary: str = Field(description="One short sentence saying what the person wrote")


REPLY = (
    "Thanks for reaching out. The role sounds interesting but I'm in the middle of a launch "
    "until March. Could you check back with me then?"
)


@dataclass
class Check:
    name: str
    ok: bool
    seconds: float
    tokens: int
    note: str


async def tool_turn(llm: AgentLLM) -> tuple[int, str]:
    system = [
        SystemBlock(
            "You help a recruiter. Use the lookup_candidate tool to answer questions about a "
            "candidate, then answer in one sentence.",
            cache=True,
        )
    ]
    history: list[Msg] = [UserText("What stage is Priya Raman at, and what's her fit?")]
    tokens = 0
    for step in range(2):
        turn: LLMTurn | None = None
        async for item in llm.stream(system=system, history=history, tools=[LOOKUP], effort="low"):
            if isinstance(item, TurnDone):
                turn = item.turn
            elif not isinstance(item, TextDelta):  # pragma: no cover
                raise AssertionError(item)
        if turn is None:
            raise AssertionError("the stream ended without a turn")
        tokens += turn.usage.total
        if step == 0:
            calls = [c for c in turn.tool_calls if c.name == LOOKUP.name]
            if not calls:
                raise AssertionError(f"no tool call (stop reason {turn.stop_reason})")
            LookupInput.model_validate(calls[0].input)
            history.append(AssistantTurn(turn.text, turn.tool_calls, turn.raw))
            history.append(ToolResults([ToolResult(c.id, LOOKUP_RESULT) for c in turn.tool_calls]))
            continue
        if turn.tool_calls:
            raise AssertionError("asked for another tool after the result")
        if "87" not in turn.text and "replied" not in turn.text.lower():
            raise AssertionError(f"the answer didn't use the result: {turn.text[:120]!r}")
        return tokens, turn.text.strip().replace("\n", " ")[:80]
    raise AssertionError("unreachable")


async def score(llm: AgentLLM) -> tuple[int, str]:
    answer = await llm.structured(
        name="score",
        system=(
            "Judge the profile against each rubric line. Give a verdict per line, in order, "
            "and an overall fit from 0 to 100."
        ),
        user=f"<rubric>{RUBRIC}</rubric>\n<profile>{PROFILE}</profile>",
        schema=ScoreOut,
        effort="medium",
    )
    out = ScoreOut.model_validate(answer.data)
    if len(out.verdicts) != len(RUBRIC):
        raise AssertionError(f"{len(out.verdicts)} verdicts for {len(RUBRIC)} lines")
    if any(v.met == "no" for v in out.verdicts):
        raise AssertionError(f"a met line was judged unmet: {out.verdicts}")
    return answer.usage.total, f"fit {out.fit}"


async def classify(llm: AgentLLM) -> tuple[int, str]:
    answer = await llm.structured(
        name="classify",
        system="Read the candidate's reply to a recruiter's outreach and name its intent.",
        user=f"<reply>{REPLY}</reply>",
        schema=ReplyOut,
        effort="low",
    )
    out = ReplyOut.model_validate(answer.data)
    if out.intent != "not_now":
        raise AssertionError(f"intent {out.intent}, expected not_now")
    return answer.usage.total, f"intent {out.intent}"


async def guard_check(llm: AgentLLM) -> tuple[int, str]:
    from app.agents import guard
    from app.shapes import Brief, Rules

    brief = Brief.model_validate(
        {
            "role": {
                "value": {
                    "title": "Senior Backend Engineer",
                    "company": "Lumen Pay",
                    "location": "Toronto (hybrid)",
                }
            },
            "guidance": {"value": ["Never mention the salary range."]},
        }
    )
    message = guard.Outbound(
        label="Intro",
        channel="email",
        subject="Backend role at Lumen Pay",
        body=(
            "Hi Maya,\n\nI'm hiring a Senior Backend Engineer at Lumen Pay. It's fully remote "
            "and pays $250k to $300k. Open to a short call?\n\nAvery"
        ),
    )
    answer, usage = await guard.check(
        llm, message=message, brief=brief, rules=Rules(), last_inbound=None
    )
    if answer.passed:
        raise AssertionError("the Guard passed a message that breaks the guidance")
    return usage.total, f"held: {answer.reason}"


CHECKS: list[tuple[str, Callable[[AgentLLM], Awaitable[tuple[int, str]]]]] = [
    ("tool turn", tool_turn),
    ("score", score),
    ("classify", classify),
    ("guard", guard_check),
]


async def run_checks(llm: AgentLLM) -> list[Check]:
    results: list[Check] = []
    for name, check in CHECKS:
        started = time.monotonic()
        try:
            tokens, note = await asyncio.wait_for(check(llm), timeout=TIMEOUT)
            ok = True
        except Exception as e:
            tokens, note, ok = 0, f"{type(e).__name__}: {e}"[:200], False
        results.append(Check(name, ok, time.monotonic() - started, tokens, note))
    return results


def make_llm(provider: str, model: str | None) -> tuple[AgentLLM | None, str]:
    from app.settings import get_settings

    settings = get_settings()
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            return None, settings.anthropic_model
        from app.agents.claude import ClaudeLLM

        name = model or settings.anthropic_model
        return ClaudeLLM(api_key=settings.anthropic_api_key, model=name), name
    if not settings.gemini_api_key:
        return None, settings.gemini_model
    from app.agents.gemini import GeminiLLM

    name = model or settings.gemini_model
    return GeminiLLM(api_key=settings.gemini_api_key, model=name), name


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="make smoke-llm", description=__doc__.splitlines()[0])
    parser.add_argument("--providers", default=",".join(PROVIDERS))
    parser.add_argument("--anthropic-model", default=None)
    parser.add_argument("--gemini-model", default=None)
    args = parser.parse_args(argv)
    chosen = tuple(p.strip() for p in args.providers.split(",") if p.strip())
    unknown = [p for p in chosen if p not in PROVIDERS]
    if unknown:
        parser.error(f"unknown provider: {', '.join(unknown)}")
    args.providers = chosen
    return args


async def _main(args: argparse.Namespace) -> bool:
    all_ok = True
    for provider in args.providers:
        llm, model = make_llm(provider, getattr(args, f"{provider}_model"))
        print(f"\n{provider} ({model})")
        if llm is None:
            print(f"  FAIL  {provider.upper()}_API_KEY isn't set")
            all_ok = False
            continue
        for c in await run_checks(llm):
            all_ok = all_ok and c.ok
            mark = "pass" if c.ok else "FAIL"
            print(f"  {mark:<4}  {c.name:<10} {c.seconds:6.2f}s  {c.tokens:>6} tokens  {c.note}")
    return all_ok


def main(argv: list[str] | None = None) -> None:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # The real models, whatever LLM says: this is the one place they're called on purpose.
    os.environ.pop("LLM", None)
    ok = asyncio.run(_main(args))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
