"""Reading a profile the parsers in `app.imports` couldn't (plan section 13, M3).

LinkedIn's pages and PDFs change, and a recruiter may paste a profile from somewhere else. When
the deterministic parser finds no name, or a name but no title and no career, the import asks
the model once, with structured output (effort `low`), and validates what comes back the same
way: work email only, a normalised LinkedIn URL, and a `Profile` that fits the shape.
"""

from pathlib import Path

from pydantic import BaseModel, Field

from app.agents.runtime import AgentLLM, LLMError, Usage
from app.imports import Imported, Kind, normalize_linkedin, work_email
from app.shapes import Profile

PROMPT = (Path(__file__).parent / "prompts" / "profile.md").read_text(encoding="utf-8")
MAX_TEXT = 30_000


class ProfileDraft(BaseModel):
    name: str = Field(description="The person's name, or empty if this isn't a profile")
    email: str | None
    linkedin: str | None
    profile: Profile


def thin(person: Imported) -> bool:
    """A parse that found a name but nothing to score."""
    return not person.profile.title and not person.profile.career


async def read_profile(llm: AgentLLM, text: str, kind: Kind) -> tuple[Imported | None, Usage]:
    answer = await llm.structured(
        name="profile",
        system=PROMPT,
        user=f"<kind>{kind}</kind>\n<text>\n{text[:MAX_TEXT]}\n</text>",
        schema=ProfileDraft,
        effort="low",
    )
    try:
        draft = ProfileDraft.model_validate(answer.data)
    except ValueError as e:
        raise LLMError("The profile couldn't be read.") from e
    name = " ".join(draft.name.split())
    if not name:
        return None, answer.usage
    return (
        Imported(
            name=name[:200],
            email=work_email(draft.email),
            linkedin=normalize_linkedin(draft.linkedin),
            profile=draft.profile,
            kind=kind,
        ),
        answer.usage,
    )
