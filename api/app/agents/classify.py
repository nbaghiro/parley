"""Reading a candidate's reply (plan sections 7.2 and 7.3): one structured-output request at
effort `low` that returns the intent, a one-line summary and the hand-off rule it matches.

What the model returns is checked: a hand-off rule that isn't one of the recruiter's (or the
search's) is dropped, a reply that declines or opts out never hands off, and the summary is
trimmed to one line.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.runtime import AgentLLM, Usage
from app.replies import Reading

PROMPT = (Path(__file__).parent / "prompts" / "classify.md").read_text(encoding="utf-8")
SUMMARY_MAX = 240


class ReplyAnswer(BaseModel):
    intent: Literal["interested", "question", "not_now", "decline", "opt_out"]
    summary: str = Field(description="One short sentence saying what the person wrote")
    handoff: str | None = Field(
        description="The hand-off rule the reply matches, exactly as given, or null"
    )


def request_text(
    *, role: str, candidate: str, thread: list[dict[str, str]], reply: str, rules: list[str]
) -> str:
    return (
        f"<role>{json.dumps(role)}</role>\n"
        f"<candidate>{json.dumps(candidate)}</candidate>\n"
        f"<thread>{json.dumps(thread)}</thread>\n"
        f"<rules>{json.dumps(rules)}</rules>\n"
        f"<reply>{json.dumps(reply)}</reply>"
    )


def checked(answer: ReplyAnswer, rules: list[str]) -> Reading:
    by_text = {" ".join(r.lower().split()): r for r in rules}
    handoff = None
    if answer.handoff and answer.intent not in ("decline", "opt_out"):
        handoff = by_text.get(" ".join(answer.handoff.lower().split()))
    summary = " ".join(answer.summary.split())[:SUMMARY_MAX]
    return Reading(intent=answer.intent, summary=summary, handoff=handoff)


async def classify(
    llm: AgentLLM,
    *,
    role: str,
    candidate: str,
    thread: list[dict[str, str]],
    reply: str,
    rules: list[str],
) -> tuple[Reading, Usage]:
    """Raises `LLMError` (or `ValueError` for an answer that doesn't fit the schema)."""
    answer = await llm.structured(
        name="classify",
        system=PROMPT,
        user=request_text(role=role, candidate=candidate, thread=thread, reply=reply, rules=rules),
        schema=ReplyAnswer,
        effort="low",
    )
    return checked(ReplyAnswer.model_validate(answer.data), rules), answer.usage
