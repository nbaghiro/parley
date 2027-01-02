"""The eval set's harness (`app.evals`, `.docs/testing.md`, The eval set). These run it against
FakeLLM, so they check the harness and the data, not the model: `make eval` is what measures
Claude."""

import pytest

from app import evals
from app.agents.fake import FakeLLM
from app.demo import payments_brief
from app.shapes import Brief, Profile


def test_the_set_has_ten_jobs_fifty_profiles_and_twenty_replies() -> None:
    data = evals.load_set()
    assert len(data.jobs) == 10
    assert len(data.people) == 50
    assert len(data.replies) == 20
    jobs = {j.id for j in data.jobs}
    assert {p.job for p in data.people} == jobs
    for job in jobs:
        mine = [p for p in data.people if p.job == job]
        assert len(mine) == 5
        assert {"yes", "no"} <= {p.judgement for p in mine}
    intents = {r.intent for r in data.replies}
    assert intents == {"interested", "question", "not_now", "decline", "opt_out"}


def test_kappa() -> None:
    assert evals.kappa([(True, True), (False, False)]) == 1.0
    assert evals.kappa([(True, False), (False, True)]) == -1.0
    assert evals.kappa([]) is None
    assert evals.kappa([(True, True), (True, True)]) is None


def test_brief_checks_on_a_good_brief() -> None:
    brief = Brief.model_validate(payments_brief())
    job = evals.Job(
        id="x",
        description="",
        expect={
            "title_words": ["backend"],
            "location_words": ["toronto"],
            "must_terms": ["payments"],
            "salary": bool(brief.role.value.salary),
        },
    )
    checks = evals.brief_checks(job, brief)
    assert checks["title"]
    assert checks["location"]
    assert checks["salary"]


def test_draft_checks() -> None:
    profile = Profile(company="Ledgerline", skills=["Go"])
    good = evals.draft_checks(
        "email",
        "Payments role at Northwind",
        "Hi Priya, your settlement work at Ledgerline stood out. Open to a call?",
        "Priya",
        profile,
        salary="",
    )
    assert all(good.values())
    bad = evals.draft_checks(
        "email",
        "",
        "Hello — the role pays $200k. " + "word " * 160,
        "Priya",
        profile,
        salary="",
    )
    assert not any(bad[k] for k in ("short", "names_them", "specific", "no_unsupported_pay"))
    assert not bad["no_em_dash"]
    assert not bad["asks"]
    assert not bad["subject"]


def test_stand_in_names_are_stable() -> None:
    assert evals.stand_in_name("p01") == evals.stand_in_name("p01")
    assert evals.stand_in_name("p01") != evals.stand_in_name("p02")


async def test_a_dry_run_without_drafting() -> None:
    report = await evals.run(FakeLLM(), llm_name="fake", only=("brief", "score", "classify"))
    assert set(report.results) == {"brief", "score", "classify"}
    assert len(report.results["brief"]["jobs"]) == 10
    assert report.results["score"]["decided"] == 40
    assert report.results["classify"]["replies"] == 20
    lines = report.summary()
    assert lines[1].startswith("Brief")
    assert lines[3].startswith("Replies")
    # The judgements are ours, not a recruiter's, and the summary says so.
    assert lines[-1].startswith("Note")
    assert "stand-ins" in lines[-1]
    assert "50 of 50 profile judgements and 20 of 20 reply intents" in lines[-1]


def test_the_stand_in_note_goes_once_a_recruiter_has_judged_everything() -> None:
    data = evals.load_set()
    assert evals.stand_in_note(data) is not None
    for p in data.people:
        p.judged_by = "recruiter"
    assert evals.stand_in_note(data) is not None
    for r in data.replies:
        r.judged_by = "recruiter"
    assert evals.stand_in_note(data) is None


async def test_drafting_runs_through_the_writer(db: str) -> None:
    report = await evals.run(FakeLLM(), llm_name="fake", only=("draft",), limit=2)
    draft = report.results["draft"]
    assert draft["drafts"] >= 1
    for row in draft["people"]:
        assert row["checks"].get("drafted") is True, row


def test_arguments() -> None:
    args = evals.parse_args(["--llm", "fake", "--only", "score,classify", "--limit", "1"])
    assert args.llm == "fake"
    assert args.only == ("score", "classify")
    assert args.limit == 1
    with pytest.raises(SystemExit):
        evals.parse_args(["--only", "vibes"])
