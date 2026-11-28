from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.shapes import BRIEF_SECTIONS, Brief, CardRef, Origin, Profile, Rules, Verdict, dump


def test_empty_rules_read_as_the_defaults() -> None:
    rules = Rules.model_validate({})
    assert rules.approval == "every_message"
    assert rules.daily_limit == 40
    assert rules.quiet_hours.from_ == "19:00"
    assert rules.brief_at == "07:00"


def test_rules_round_trip_with_the_from_alias() -> None:
    stored = dump(
        Rules.model_validate({"quiet_hours": {"from": "20:30", "tz": "America/Vancouver"}})
    )
    assert stored["quiet_hours"] == {"from": "20:30", "to": "08:00", "tz": "America/Vancouver"}
    assert Rules.model_validate(stored).quiet_hours.from_ == "20:30"


@pytest.mark.parametrize(
    "bad",
    [
        {"approval": "never"},
        {"daily_limit": 0},
        {"daily_limit": 201},
        {"quiet_hours": {"from": "25:00"}},
        {"quiet_hours": {"tz": "Mars/Olympus"}},
        {"brief_at": "7am"},
        {"unknown": 1},
    ],
)
def test_rules_refuse_bad_values(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Rules.model_validate(bad)


def test_empty_brief_has_every_section() -> None:
    brief = dump(Brief.model_validate({}))
    assert (
        set(brief)
        == set(BRIEF_SECTIONS)
        == {
            "role",
            "objective",
            "criteria",
            "rubric",
            "line",
            "sequence",
            "handoff",
            "source",
        }
    )
    assert brief["line"] == {"value": 80, "by": None, "at": None}
    assert [s["channel"] for s in brief["sequence"]["value"]] == ["email", "linkedin"]


def test_brief_keeps_who_set_a_section_and_when() -> None:
    brief = Brief.model_validate(
        {
            "rubric": {
                "value": [{"line": "Payments domain", "weight": 30}],
                "by": "planner",
                "at": "2026-11-27T10:00:00Z",
            }
        }
    )
    assert brief.rubric.by == "planner"
    assert brief.rubric.value[0].line == "Payments domain"
    assert dump(brief)["rubric"]["at"] == "2026-11-27T10:00:00Z"


def test_brief_refuses_a_bad_section_value() -> None:
    with pytest.raises(ValidationError):
        Brief.model_validate({"line": {"value": "high"}})
    with pytest.raises(ValidationError):
        Brief.model_validate({"rubric": {"value": [{"line": "x", "weight": 30}], "by": "someone"}})


def test_candidate_shapes() -> None:
    profile = Profile.model_validate(
        {"title": "Staff Engineer", "career": [{"from": "2019", "title": "Engineer"}]}
    )
    assert dump(profile)["career"][0]["from"] == "2019"
    origin = Origin(kind="paste", fetched_at=datetime(2026, 11, 27, tzinfo=UTC))
    assert dump(origin)["basis"] == "legitimate_interest"
    with pytest.raises(ValidationError):
        Origin.model_validate({"kind": "scraped", "fetched_at": "2026-11-27T00:00:00Z"})
    verdicts = [Verdict(line="Payments domain", result="met", evidence="Built Stripe billing")]
    assert dump(verdicts) == [
        {"line": "Payments domain", "result": "met", "evidence": "Built Stripe billing"}
    ]


def test_card_refs_name_a_known_type() -> None:
    assert dump(CardRef(type="plan", ref="search:1")) == {"type": "plan", "ref": "search:1"}
    with pytest.raises(ValidationError):
        CardRef.model_validate({"type": "chart", "ref": "x"})
