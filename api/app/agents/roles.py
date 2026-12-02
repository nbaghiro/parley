"""One tool registry and the roles that draw from it (`.docs/agent-runtime.md` section 4).

Every tool is defined once, in `app.agents.tools.planner`, `.sourcer` or `.writer`, and lands in
`REGISTRY` by name. A role is a prompt and an allow-list of tool names: the Planner (Parley in
chat and the author of the morning brief), the Sourcer and the Writer. `Role.tools` is sorted
by name, so the tool list, and with it the cached prefix, is the same on every request.

`REWRITE` is the Writer's narrowed set for a rewrite the Planner runs inline.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.agents.runtime import Effort, Tool
from app.agents.tools import planner, sourcer, writer

PROMPTS = Path(__file__).parent / "prompts"


@cache
def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()


def _registry(*groups: list[Tool]) -> dict[str, Tool]:
    out: dict[str, Tool] = {}
    for group in groups:
        for tool in group:
            if tool.name in out and out[tool.name] is not tool:
                raise ValueError(f"Two tools are called {tool.name}.")
            out[tool.name] = tool
    return out


REGISTRY: dict[str, Tool] = _registry(planner.TOOLS, sourcer.TOOLS, writer.TOOLS)


@dataclass(frozen=True)
class Role:
    name: str
    allowed: tuple[str, ...]
    effort: Effort
    # The role prompt's file in `prompts/`, when it isn't the role's name.
    prompt_name: str = ""

    def __post_init__(self) -> None:
        missing = [n for n in self.allowed if n not in REGISTRY]
        if missing:
            raise ValueError(f"{self.name} allows tools that don't exist: {', '.join(missing)}")

    @property
    def tools(self) -> tuple[Tool, ...]:
        return tuple(REGISTRY[n] for n in sorted(self.allowed))

    @property
    def system(self) -> str:
        return prompt("base") + "\n\n" + prompt(self.prompt_name or self.name)


PLANNER = Role(
    name="planner",
    allowed=(
        "read_search",
        "read_pipeline",
        "read_person",
        "read_activity",
        "read_decisions",
        "read_stats",
        "write_brief",
        "set_brief_section",
        "set_rules",
        "start_search",
        "pause",
        "resume",
        "close_search",
        "decide",
        "find_more",
        "import_people",
        "rewrite_draft",
        "propose",
        "show_plan",
        "show_people",
        "show_person",
        "show_draft",
        "show_reply",
        "show_stats",
        "show_needs",
    ),
    effort="medium",
)
SOURCER = Role(
    name="sourcer",
    allowed=(
        "search_people",
        "add_candidates",
        "import_people",
        "enrich_profile",
        "find_email",
        "verify_email",
        "score",
    ),
    effort="medium",
)
WRITER = Role(
    name="writer",
    allowed=(
        "read_thread",
        "find_email",
        "verify_email",
        "draft_message",
        "draft_answer",
        "classify_reply",
    ),
    effort="medium",
)
REWRITE = Role(
    name="rewrite",
    allowed=("read_thread", "draft_message", "draft_answer", "show_draft", "show_reply"),
    effort="medium",
    prompt_name="writer",
)
ROLES = (PLANNER, SOURCER, WRITER, REWRITE)
