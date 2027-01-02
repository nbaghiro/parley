from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.shapes import (
    ANSWERS,
    PAYLOADS,
    Brief,
    CardRef,
    DecisionKind,
    NextStep,
    Origin,
    Profile,
    Rules,
    RulesChange,
    SearchRules,
    Step,
    Verdict,
    dump,
    effective_rules,
    search_rules_dump,
)


def test_empty_rules_read_as_the_defaults() -> None:
    rules = Rules.model_validate({})
    assert rules.autonomy == "intros"
    assert rules.target == 20
    assert [(s.day, s.channel) for s in rules.sequence] == [
        (0, "email"),
        (3, "email"),
        (7, "linkedin"),
    ]
    assert rules.answers == ["not_now", "question", "opt_out"]
    assert "asks about pay" in rules.handoff
    assert rules.daily_limit == 40
    assert rules.quiet_hours.from_ == "19:00"
    assert rules.exclude.companies == []
    assert rules.exclude.domains == []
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
        {"autonomy": "never"},
        {"approval": "every_message"},
        {"target": 0},
        {"sequence": []},
        {"sequence": [{"day": 0, "channel": "fax"}]},
        {"answers": ["interested"]},
        {"daily_limit": 0},
        {"daily_limit": 201},
        {"quiet_hours": {"from": "25:00"}},
        {"quiet_hours": {"tz": "Mars/Olympus"}},
        {"exclude": {"people": ["x"]}},
        {"brief_at": "7am"},
        {"unknown": 1},
    ],
)
def test_rules_refuse_bad_values(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Rules.model_validate(bad)


def test_search_rules_hold_only_the_overrides() -> None:
    rules = SearchRules.model_validate({"autonomy": "autopilot"})
    assert search_rules_dump(rules) == {"autonomy": "autopilot"}
    with pytest.raises(ValidationError):
        SearchRules.model_validate({"daily_limit": 100})


def test_effective_rules_put_the_search_over_the_recruiter() -> None:
    mine = Rules(autonomy="everything", target=10, daily_limit=25)
    merged = effective_rules(mine, SearchRules(autonomy="autopilot", handoff=["asks about visas"]))
    assert merged.autonomy == "autopilot"
    assert merged.handoff == ["asks about visas"]
    # Absent keys keep the recruiter's default, and account-level settings always do.
    assert merged.target == 10
    assert merged.daily_limit == 25
    assert effective_rules(mine, SearchRules()) == mine
    assert effective_rules(mine, None).autonomy == "everything"
    short = effective_rules(Rules(), SearchRules(sequence=[Step(day=0, channel="email")]))
    assert short.sequence == [Step(day=0, channel="email")]


def test_empty_brief_has_every_section_and_no_rules() -> None:
    brief = dump(Brief.model_validate({}))
    assert (
        set(brief)
        == set(Brief.model_fields)
        == {
            "role",
            "objective",
            "criteria",
            "rubric",
            "line",
            "guidance",
            "source",
        }
    )
    assert brief["line"] == {"value": 80, "by": None, "at": None}
    with pytest.raises(ValidationError):
        Brief.model_validate({"sequence": {"value": []}})


def test_brief_keeps_who_set_a_section_and_when() -> None:
    at = datetime(2026, 12, 1, tzinfo=UTC)
    brief = Brief.model_validate({"line": {"value": 85, "by": "you", "at": at.isoformat()}})
    assert (brief.line.value, brief.line.by, brief.line.at) == (85, "you", at)
    with pytest.raises(ValidationError):
        Brief.model_validate({"line": {"value": 85, "by": "planner"}})


def test_brief_source_names_its_file() -> None:
    brief = Brief.model_validate(
        {
            "source": {
                "value": {
                    "kind": "file",
                    "text": "Staff ML Engineer",
                    "file": {"key": "u/x/jd.pdf", "name": "Staff ML Engineer.pdf"},
                }
            }
        }
    )
    assert brief.source.value.file is not None
    assert brief.source.value.file.name == "Staff ML Engineer.pdf"


def test_person_shapes() -> None:
    profile = Profile.model_validate({"title": "Engineer", "career": [{"from": "2020"}]})
    assert profile.career[0].from_ == "2020"
    origin = Origin.model_validate(
        {
            "kind": "pdf",
            "fetched_at": "2026-12-01T00:00:00Z",
            "file": {"key": "u/x/p/y/cv.pdf", "name": "cv.pdf"},
        }
    )
    assert origin.basis == "legitimate_interest"
    assert origin.file is not None
    with pytest.raises(ValidationError):
        Origin.model_validate({"kind": "scraped", "fetched_at": "2026-12-01T00:00:00Z"})


def test_candidate_shapes() -> None:
    assert Verdict(line="Go", result="met").evidence == ""
    with pytest.raises(ValidationError):
        Verdict.model_validate({"line": "Go", "result": "maybe"})
    step = NextStep.model_validate({"kind": "send", "label": "Follow-up 2", "at": "2026-12-04"})
    assert step.kind == "send"
    with pytest.raises(ValidationError):
        NextStep.model_validate({"kind": "later"})


@pytest.mark.parametrize(
    ("kind", "payload", "answer"),
    [
        ("person", {}, {"approve": True}),
        ("message", {}, {"approve": False}),
        ("reply", {"reply_id": "r1", "intent": "question", "summary": "s"}, {"send": True}),
        ("handoff", {"why": "Interested"}, {"handled": True}),
        ("proposal", {"change": {"line": 85}, "why": "Skips"}, {"accept": True}),
    ],
)
def test_decision_payloads_and_answers(
    kind: DecisionKind, payload: dict[str, object], answer: dict[str, object]
) -> None:
    PAYLOADS[kind].model_validate(payload)
    ANSWERS[kind].model_validate(answer)
    with pytest.raises(ValidationError):
        ANSWERS[kind].model_validate({"nonsense": True})


def test_card_refs_name_a_known_type() -> None:
    assert CardRef(type="proposal", ref="decision:1").type == "proposal"
    with pytest.raises(ValidationError):
        CardRef.model_validate({"type": "notice", "ref": "log:1"})


def _bounds(schema: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in schema.items() if k not in ("default", "title")}


@pytest.mark.parametrize("change", [RulesChange, SearchRules])
def test_partial_rules_take_the_same_fields_and_bounds_as_the_rules(
    change: type[RulesChange] | type[SearchRules],
) -> None:
    rules = Rules.model_json_schema()["properties"]
    partial = change.model_json_schema()["properties"]
    if change is RulesChange:
        assert set(partial) == set(rules)
    for key, schema in partial.items():
        assert schema["default"] is None, key
        assert schema["anyOf"] == [_bounds(rules[key]), {"type": "null"}], key


def test_only_a_linkedin_step_is_an_inmail() -> None:
    assert Step(day=7, channel="linkedin", label="InMail", inmail=True).inmail
    assert Step.model_validate({"day": 7, "channel": "linkedin"}).inmail is False
    with pytest.raises(ValidationError, match="Only a LinkedIn step can be an InMail"):
        Step(day=0, channel="email", inmail=True)
