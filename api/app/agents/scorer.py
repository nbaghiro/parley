"""Scoring candidates against the rubric (`.docs/agent-runtime.md` section 4.4).

One structured-output request per candidate (`output_config.format`, effort `medium`) returns a
verdict for every rubric line: `met`, `partial` or `missed`, with the evidence from the profile.
The verdicts and the fit they give are stored on the candidate (`app.candidates.score`).

`score_all` scores several candidates at once, `CONCURRENCY` requests at a time, then writes
the verdicts one by one in the caller's session. It stops before starting when the search has
used today's token allowance, and leaves those people unscored for a later run.

What the model returns is checked: a verdict for a line the rubric doesn't have is dropped, a
line without a verdict is recorded as `missed`, and the line's text is the rubric's own, so the
fit score always lines up with the rubric it was scored against.
"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, scoring
from app.agents.runtime import AgentLLM, LLMError, Usage, daily_tokens
from app.settings import get_settings
from app.shapes import Brief, Profile, Rules, Verdict, dump
from app.tables import Candidate, Person, Search, User

PROMPT = (Path(__file__).parent / "prompts" / "score.md").read_text(encoding="utf-8")
CONCURRENCY = 6
# The most people one tool call scores. A larger import leaves the rest for the next sourcing round.
BATCH = 25


class VerdictOut(BaseModel):
    line: str = Field(description="The rubric line's text, exactly as given")
    result: Literal["met", "partial", "missed"]
    evidence: str = Field(description="One short sentence from the profile, or what's missing")


class ScoreAnswer(BaseModel):
    verdicts: list[VerdictOut]


def request_text(brief: Brief, name: str, profile: Profile) -> str:
    rubric = [{"line": r.line, "detail": r.detail, "weight": r.weight} for r in brief.rubric.value]
    role = brief.role.value
    context = {
        "title": role.title,
        "location": role.location,
        "locations": brief.criteria.value.locations,
        "must": brief.criteria.value.must,
    }
    person = {"name": name, **dump(profile)}
    return (
        f"<role>\n{json.dumps(context)}\n</role>\n"
        f"<rubric>\n{json.dumps(rubric)}\n</rubric>\n"
        f"<profile>\n{json.dumps(person)}\n</profile>"
    )


def checked(answer: ScoreAnswer, brief: Brief) -> list[Verdict]:
    given = {" ".join(v.line.lower().split()): v for v in answer.verdicts}
    out: list[Verdict] = []
    for r in brief.rubric.value:
        v = given.get(" ".join(r.line.lower().split()))
        if v is None:
            out.append(Verdict(line=r.line, result="missed", evidence="Not assessed."))
        else:
            out.append(Verdict(line=r.line, result=v.result, evidence=v.evidence.strip()[:500]))
    return out


async def score_one(
    llm: AgentLLM, brief: Brief, name: str, profile: Profile
) -> tuple[list[Verdict], Usage]:
    answer = await llm.structured(
        name="score",
        system=PROMPT,
        user=request_text(brief, name, profile),
        schema=ScoreAnswer,
        effort="medium",
    )
    return checked(ScoreAnswer.model_validate(answer.data), brief), answer.usage


@dataclass(frozen=True)
class ScoreResult:
    candidate_id: str
    name: str
    fit: int | None
    proposed: bool
    error: str | None = None


@dataclass(frozen=True)
class Batch:
    results: list[ScoreResult]
    # True when the daily allowance stopped scoring before it started.
    capped: bool = False


Spend = Callable[[str, Usage], Awaitable[None]]


async def score_all(
    session: AsyncSession,
    user: User,
    search: Search,
    people: Sequence[tuple[Candidate, Person]],
    llm: AgentLLM,
    *,
    spend: Spend,
    run_id: uuid.UUID | None = None,
) -> Batch:
    """Score `people` (at most `BATCH`) and save their verdicts. `spend` records each request's
    usage against the run and the day."""
    brief = Brief.model_validate(search.brief)
    if not brief.rubric.value or sum(r.weight for r in brief.rubric.value) <= 0:
        return Batch([])
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    if await daily_tokens(session, user, tz) >= get_settings().daily_tokens:
        return Batch([], capped=True)

    chosen = list(people)[:BATCH]
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(p: Person) -> tuple[list[Verdict], Usage] | LLMError:
        async with gate:
            try:
                return await score_one(llm, brief, p.name, Profile.model_validate(p.profile))
            except (LLMError, ValueError) as e:
                return LLMError(str(e))

    answers = await asyncio.gather(*(one(p) for _, p in chosen))
    results: list[ScoreResult] = []
    for (c, p), answer in zip(chosen, answers, strict=True):
        if isinstance(answer, LLMError):
            results.append(ScoreResult(str(c.id), p.name, None, False, str(answer)))
            continue
        verdicts, usage = answer
        await spend("score", usage)
        value = candidates.score(c, verdicts, brief)
        is_proposed = scoring.proposed(c.stage, value, brief.line.value)
        results.append(ScoreResult(str(c.id), p.name, value, is_proposed))
    return Batch(results)
