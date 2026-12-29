"""Summarising a conversation for the context fold (`.docs/agent-runtime.md` sections 3.2 and
4.4): one structured call that turns the older turns of a thread, and the summary before them,
into a few paragraphs. The caller saves it as a `summary` turn and counts its tokens."""

from pathlib import Path

from pydantic import BaseModel, Field

from app.agents.engine import Usage
from app.agents.runtime import AgentLLM

PROMPT = (Path(__file__).parent / "prompts" / "summarise.md").read_text(encoding="utf-8")
SUMMARY_MAX = 6_000


class SummaryAnswer(BaseModel):
    summary: str = Field(description="A few short paragraphs on what happened and what's open")


async def summarise(llm: AgentLLM, *, previous: str, transcript: str) -> tuple[str, Usage]:
    """Raises `LLMError` (or `ValueError` for an answer that doesn't fit the schema)."""
    answer = await llm.structured(
        name="summarise",
        system=PROMPT,
        user=f"<previous>{previous}</previous>\n<conversation>\n{transcript}\n</conversation>",
        schema=SummaryAnswer,
        effort="low",
    )
    text = SummaryAnswer.model_validate(answer.data).summary.strip()
    return text[:SUMMARY_MAX], answer.usage
