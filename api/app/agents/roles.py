"""The assistant's roles (plan section 7.3): each one's prompt, tools and effort.

The prompt is the shared base followed by the role's own file, both from `prompts/`. It never
changes between requests, so together with the tools it forms the cached prefix (plan 7.2).
M2 builds the Planner; the Sourcer and the Writer join in M3 and M4.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.agents.runtime import Effort, Tool
from app.agents.tools import planner

PROMPTS = Path(__file__).parent / "prompts"


@cache
def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()


@dataclass(frozen=True)
class Role:
    name: str
    speaker: str
    tools: tuple[Tool, ...]
    # The conversation's effort. Brief parsing runs at `high` in its own request (brief.py).
    effort: Effort

    @property
    def system(self) -> str:
        return prompt("base") + "\n\n" + prompt(self.name)


PLANNER = Role(name="planner", speaker="planner", tools=tuple(planner.TOOLS), effort="medium")
