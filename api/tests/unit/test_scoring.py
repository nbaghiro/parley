"""Fit, proposed and the one-line reason (plan section 4.3)."""

from app import scoring
from app.shapes import Brief, RubricLine, Section, Verdict, dump

RUBRIC = [
    RubricLine(line="Payments or ledger experience", weight=35),
    RubricLine(line="Go or Java in production", weight=25),
    RubricLine(line="Seniority and scope", weight=25),
    RubricLine(line="Location fit", weight=15),
]


def v(line: str, result: str, evidence: str = "") -> Verdict:
    return Verdict(line=line, result=result, evidence=evidence)


def test_met_partial_and_missed_weigh_one_half_and_nothing() -> None:
    verdicts = [
        v("Payments or ledger experience", "met"),
        v("Go or Java in production", "partial"),
        v("Seniority and scope", "missed"),
        v("Location fit", "met"),
    ]
    # 35 + 12.5 + 0 + 15 = 62.5, rounded half up.
    assert scoring.fit(verdicts, RUBRIC) == 63
    assert scoring.fit([v(r.line, "met") for r in RUBRIC], RUBRIC) == 100
    assert scoring.fit([v(r.line, "missed") for r in RUBRIC], RUBRIC) == 0


def test_lines_match_ignoring_case_and_spacing_and_gaps_count_as_missed() -> None:
    verdicts = [v("  payments OR ledger   experience ", "met"), v("Not in the rubric", "met")]
    assert scoring.fit(verdicts, RUBRIC) == 35


def test_unscored_is_none_not_zero() -> None:
    assert scoring.fit([], RUBRIC) is None
    assert scoring.fit([v("Location fit", "met")], []) is None
    assert scoring.fit([v("x", "met")], [RubricLine(line="x", weight=0)]) is None


def test_proposed_needs_new_and_the_bar() -> None:
    assert scoring.proposed("new", 80, 80)
    assert not scoring.proposed("new", 79, 80)
    assert not scoring.proposed("approved", 95, 80)
    assert not scoring.proposed("new", None, 0)


def test_reason_leads_with_the_heaviest_evidence_and_names_the_gap() -> None:
    verdicts = [
        v("Payments or ledger experience", "met", "Staff Engineer, Payments at Lumen Pay."),
        v("Go or Java in production", "met", "Lists Go"),
        v("Seniority and scope", "partial", ""),
        v("Location fit", "missed", "Based in Denver."),
    ]
    assert scoring.reason(verdicts, RUBRIC) == (
        "Staff Engineer, Payments at Lumen Pay. No evidence of location fit."
    )
    assert scoring.reason([], RUBRIC) == "Not scored yet."
    only_partial = [v("Go or Java in production", "partial")]
    assert scoring.reason(only_partial, RUBRIC) == "Partly meets go or Java in production."


def test_reason_keeps_the_case_of_acronyms_and_one_word_lines() -> None:
    rubric = [
        RubricLine(line="Airflow", weight=40),
        RubricLine(line="SQL", weight=30),
        RubricLine(line="Python", weight=30),
    ]
    verdicts = [
        v("Airflow", "met", "Runs Airflow in production."),
        v("SQL", "missed"),
        v("Python", "partial"),
    ]
    assert scoring.reason(verdicts, rubric) == "Runs Airflow in production. No evidence of SQL."
    assert scoring.reason([v("SQL", "partial")], rubric) == "Partly meets SQL."


def test_score_reads_the_brief_and_the_stored_column() -> None:
    brief = Brief(rubric=Section[list[RubricLine]](value=RUBRIC), line=Section[int](value=60))
    raw = [*dump([v(r.line, "met", "yes") for r in RUBRIC]), {"junk": True}]
    scored = scoring.score("new", raw, brief)
    assert (scored.fit, scored.proposed) == (100, True)
    assert scoring.score("skipped", raw, brief).proposed is False
