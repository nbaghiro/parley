"""Fit, proposed and the one-line reason (plan section 4.3). Derived, never stored.

A candidate's `verdicts` say, for each rubric line, whether the profile `met` it, met it in part
(`partial`) or `missed` it, with the evidence. The fit score weighs them by the brief's rubric:
met counts 1, partial 0.5 and missed 0, so the score runs from 0 to 100.

- A verdict is matched to its rubric line by the line's text, ignoring case and spacing. A rubric
  line with no verdict counts as missed, and a verdict for a line the rubric no longer has is
  ignored, so editing the rubric changes scores without rescoring anyone.
- A candidate with no verdicts hasn't been scored yet: their fit is None, never 0.
- A candidate is *proposed* when they're still `new` and their fit is at or above the brief's
  line (the bar).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.shapes import Brief, RubricLine, Verdict

POINTS = {"met": 1.0, "partial": 0.5, "missed": 0.0}


def _norm(line: str) -> str:
    return " ".join(line.lower().split())


def verdicts_of(raw: Sequence[Any]) -> list[Verdict]:
    """Read a `candidate.verdicts` column, skipping anything that isn't a verdict."""
    out: list[Verdict] = []
    for item in raw:
        try:
            out.append(Verdict.model_validate(item))
        except ValueError:
            continue
    return out


def fit(verdicts: Sequence[Verdict], rubric: Sequence[RubricLine]) -> int | None:
    """The fit score, 0 to 100, or None when the candidate hasn't been scored or the rubric
    has no weight to score against."""
    if not verdicts:
        return None
    total = sum(line.weight for line in rubric)
    if total <= 0:
        return None
    by_line = {_norm(v.line): v for v in verdicts}
    earned = 0.0
    for line in rubric:
        verdict = by_line.get(_norm(line.line))
        if verdict is not None:
            earned += line.weight * POINTS[verdict.result]
    # Half up, so 92.5 reads as 93 (Python's round() would give 92).
    return int(earned * 100 / total + 0.5)


def proposed(stage: str, score: int | None, line: int) -> bool:
    return stage == "new" and score is not None and score >= line


@dataclass(frozen=True)
class Line:
    """One rubric line as a card shows it: its weight, and the verdict when there is one."""

    line: str
    weight: int
    result: str | None
    evidence: str


def lines(verdicts: Sequence[Verdict], rubric: Sequence[RubricLine]) -> list[Line]:
    by_line = {_norm(v.line): v for v in verdicts}
    out = []
    for r in rubric:
        v = by_line.get(_norm(r.line))
        out.append(
            Line(
                line=r.line,
                weight=r.weight,
                result=v.result if v else None,
                evidence=v.evidence if v else "",
            )
        )
    return out


def reason(verdicts: Sequence[Verdict], rubric: Sequence[RubricLine]) -> str:
    """One line for a people card row: the strongest evidence, and the heaviest gap."""
    if not verdicts:
        return "Not scored yet."
    ranked = sorted(lines(verdicts, rubric), key=lambda x: -x.weight)
    met = [x for x in ranked if x.result == "met"]
    gaps = [x for x in ranked if x.result in (None, "missed")]
    if met:
        top = met[0]
        text = top.evidence.strip().rstrip(".") or top.line
    else:
        partial = [x for x in ranked if x.result == "partial"]
        text = f"Partly meets {_mid(partial[0].line)}" if partial else "Meets none of the rubric"
    if gaps and met:
        text += f". No evidence of {_mid(gaps[0].line)}"
    return text + "."


def _mid(line: str) -> str:
    """A rubric line as it reads mid-sentence: "Seniority and scope" becomes "seniority and scope",
    but a one-word line ("Python") and an acronym ("SQL", "AWS experience") keep their case."""
    words = line.split()
    if len(words) < 2 or not words[0][1:].islower():
        return line
    return line[0].lower() + line[1:]


@dataclass(frozen=True)
class Scored:
    fit: int | None
    proposed: bool
    reason: str


def score(stage: str, raw_verdicts: Sequence[Any], brief: Brief) -> Scored:
    """Everything a card derives from one candidate and the search's brief."""
    verdicts = verdicts_of(raw_verdicts)
    rubric = brief.rubric.value
    value = fit(verdicts, rubric)
    return Scored(
        fit=value,
        proposed=proposed(stage, value, brief.line.value),
        reason=reason(verdicts, rubric),
    )
