"""The Guard (`.docs/agent-runtime.md` section 4.4): one structured call that checks an outbound
message before it sends without the recruiter approving it. It sees the message, the effective
rules, the brief including `guidance`, and the person's last inbound message, never the drafting
history. It returns pass or fail with a reason; the candidate workflow's `guard` activity turns a
fail into a `message` decision."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from app.agents.engine import Usage
from app.agents.runtime import AgentLLM
from app.shapes import Brief, Rules

PROMPT = (Path(__file__).parent / "prompts" / "guard.md").read_text(encoding="utf-8")
REASON_MAX = 300


class GuardAnswer(BaseModel):
    passed: bool
    reason: str = Field(description="One sentence saying what's wrong, or empty when it passes")


@dataclass(frozen=True)
class Outbound:
    label: str
    channel: str
    subject: str
    body: str


def digest(subject: str | None, body: str) -> str:
    """What a pass covers: the message as it was checked. An edit needs a new check."""
    return hashlib.sha256(f"{subject or ''}\n{body}".encode()).hexdigest()[:16]


def request_text(*, message: Outbound, brief: Brief, rules: Rules, last_inbound: str | None) -> str:
    role = brief.role.value
    return (
        f"<step>{json.dumps(message.label)}</step>\n"
        f"<channel>{json.dumps(message.channel)}</channel>\n"
        f"<subject>{json.dumps(message.subject)}</subject>\n"
        f"<message>{json.dumps(message.body)}</message>\n"
        f"<role>{json.dumps(role.model_dump(mode='json'))}</role>\n"
        f"<objective>{json.dumps(brief.objective.value)}</objective>\n"
        f"<guidance>{json.dumps(list(brief.guidance.value))}</guidance>\n"
        f"<exclusions>{json.dumps(rules.exclude.model_dump(mode='json'))}</exclusions>\n"
        f"<handoff>{json.dumps(list(rules.handoff))}</handoff>\n"
        f"<last_inbound>{json.dumps(last_inbound)}</last_inbound>"
    )


async def check(
    llm: AgentLLM,
    *,
    message: Outbound,
    brief: Brief,
    rules: Rules,
    last_inbound: str | None,
) -> tuple[GuardAnswer, Usage]:
    """Raises `LLMError` (or `ValueError` for an answer that doesn't fit the schema)."""
    answer = await llm.structured(
        name="guard",
        system=PROMPT,
        user=request_text(message=message, brief=brief, rules=rules, last_inbound=last_inbound),
        schema=GuardAnswer,
        effort="low",
    )
    found = GuardAnswer.model_validate(answer.data)
    reason = " ".join(found.reason.split())[:REASON_MAX]
    if not found.passed and not reason:
        reason = "The Guard flagged this message without saying why."
    return GuardAnswer(passed=found.passed, reason=reason if not found.passed else ""), answer.usage
