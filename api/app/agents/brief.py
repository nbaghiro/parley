"""Brief parsing (plan sections 7.2 and 13, M2): a job description in, a search brief out.

One structured-output request (`output_config.format`, effort `high`) returns a `BriefDraft`,
and `apply_draft` writes it into the search's brief. Sections the recruiter set themselves
(`by: "user"`) are kept, and reported back so the Planner can mention them.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.agents.runtime import AgentLLM, Usage
from app.shapes import Brief, Criteria, Role, RubricLine, Source, Step, dump

PROMPT = (Path(__file__).parent / "prompts" / "brief.md").read_text(encoding="utf-8")
DRAFTED = ("role", "objective", "criteria", "rubric", "line", "sequence", "handoff")


class BriefDraft(BaseModel):
    """What the model returns for a job description: every section's value."""

    title: str = Field(description="A short name for the search")
    role: Role
    objective: str
    criteria: Criteria
    rubric: list[RubricLine]
    line: int = Field(description="The fit score needed to be proposed, 0 to 100")
    sequence: list[Step]
    handoff: list[str]


@dataclass(frozen=True)
class Parsed:
    draft: BriefDraft
    usage: Usage


async def parse_brief(llm: AgentLLM, text: str) -> Parsed:
    """Parse a job description. The caller counts `usage` against the run and the day."""
    answer = await llm.structured(
        name="brief",
        system=PROMPT,
        user=f"<job_description>\n{text}\n</job_description>",
        schema=BriefDraft,
        effort="high",
    )
    draft = BriefDraft.model_validate(answer.data)
    draft.line = max(0, min(100, draft.line))
    return Parsed(draft, answer.usage)


@dataclass(frozen=True)
class Applied:
    brief: Brief
    written: list[str]
    kept: list[str]


def apply_draft(current: Brief, draft: BriefDraft, source: Source) -> Applied:
    raw = dump(current)
    at = datetime.now(UTC).isoformat()
    drafted = dump(draft)
    written: list[str] = []
    kept: list[str] = []
    for section in DRAFTED:
        if raw[section].get("by") == "user":
            kept.append(section)
            continue
        raw[section] = {"value": drafted[section], "by": "planner", "at": at}
        written.append(section)
    raw["source"] = {"value": dump(source), "by": "user", "at": at}
    return Applied(Brief.model_validate(raw), written, kept)
