"""Brief parsing (`.docs/agent-runtime.md` section 4.4): a job description in, a search brief
out.

One structured call returns a `BriefDraft`, and `apply_draft` writes it into the search's
brief. Sections the recruiter set themselves (`by: "you"`) are kept, and reported back so the
Planner can mention them. The sequence and hand-off triggers are rules, not the brief: they
come from the recruiter's defaults.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.agents.engine import Usage
from app.agents.runtime import AgentLLM
from app.shapes import OBJECTIVE_MAX, RUBRIC_MAX, Brief, Criteria, Role, RubricLine, Source, dump

PROMPT = (Path(__file__).parent / "prompts" / "brief.md").read_text(encoding="utf-8")
DRAFTED = ("role", "objective", "criteria", "rubric", "line")


class BriefDraft(BaseModel):
    """What the model returns for a job description: every section's value."""

    title: str = Field(description="A short name for the search")
    role: Role
    objective: str = Field(max_length=OBJECTIVE_MAX)
    criteria: Criteria
    rubric: list[RubricLine] = Field(max_length=RUBRIC_MAX)
    line: int = Field(description="The fit score needed to be proposed, 0 to 100")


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
        if getattr(current, section).by == "you":
            kept.append(section)
            continue
        raw[section] = {"value": drafted[section], "by": "parley", "at": at}
        written.append(section)
    raw["source"] = {"value": dump(source), "by": "you", "at": at}
    return Applied(Brief.model_validate(raw), written, kept)
