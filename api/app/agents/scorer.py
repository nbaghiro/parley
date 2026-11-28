"""Scoring candidates against the rubric (plan sections 7.2 and 13, M3).

One structured-output request per candidate (`output_config.format`, effort `medium`) returns a
verdict for every rubric line: `met`, `partial` or `missed`, with the evidence from the profile.
The verdicts are stored on the candidate; the fit score is derived from them (`app.scoring`).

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

from app import scoring
from app.agents.runtime import AgentLLM, LLMError, Usage, daily_tokens
from app.log import subject, write_log
from app.settings import get_settings
from app.shapes import Brief, Profile, Rules, Verdict, dump
from app.tables import Candidate, Search, User

PROMPT = (Path(__file__).parent / "prompts" / "score.md").read_text(encoding="utf-8")
CONCURRENCY = 6
# The most people one tool call scores. A larger import leaves the rest for the source job.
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
    people: Sequence[Candidate],
    llm: AgentLLM,
    *,
    spend: Spend,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Batch:
    """Score `people` (at most `BATCH`) and save their verdicts. `spend` records each request's
    usage against the run and the day."""
    brief = Brief.model_validate(search.brief)
    if not brief.rubric.value or sum(r.weight for r in brief.rubric.value) <= 0:
        return Batch([])
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    if await daily_tokens(session, user, search, tz) >= get_settings().search_daily_tokens:
        return Batch([], capped=True)

    chosen = list(people)[:BATCH]
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(c: Candidate) -> tuple[list[Verdict], Usage] | LLMError:
        async with gate:
            try:
                return await score_one(llm, brief, c.name, Profile.model_validate(c.profile))
            except (LLMError, ValueError) as e:
                return LLMError(str(e))

    answers = await asyncio.gather(*(one(c) for c in chosen))
    results: list[ScoreResult] = []
    for c, answer in zip(chosen, answers, strict=True):
        if isinstance(answer, LLMError):
            results.append(ScoreResult(str(c.id), c.name, None, False, str(answer)))
            continue
        verdicts, usage = answer
        await spend("score", usage)
        c.verdicts = dump(verdicts)
        value = scoring.fit(verdicts, brief.rubric.value)
        is_proposed = scoring.proposed(c.stage, value, brief.line.value)
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="candidate.scored",
            subject=subject("candidate", c.id),
            run_id=run_id,
            data={"search_id": str(search.id), "fit": value, "proposed": is_proposed},
        )
        results.append(ScoreResult(str(c.id), c.name, value, is_proposed))
    return Batch(results)
