"""scripts/flake_report.py, which decides whether the nightly flake job (flake.yml) goes red.

It lives outside the app because the job runs it on the runner's own Python, so it's loaded
from its path here. The reports are small hand-written copies of the shapes Playwright's JSON
reporter and pytest's --junitxml write.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "flake_report.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("flake_report", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


flake_report = load()


def playwright_report(results: dict[str, list[str]]) -> dict[str, object]:
    """A report for one spec file, with each test run once per status given (--repeat-each)."""
    specs = [
        {
            "title": title,
            "tests": [
                {"projectName": "chromium", "results": [{"status": status}]} for status in statuses
            ],
        }
        for title, statuses in results.items()
    ]
    return {"suites": [{"title": "search.spec.ts", "specs": specs, "suites": []}]}


def junit(path: Path, cases: dict[str, str]) -> Path:
    body = "".join(
        f'<testcase classname="tests.workflows.test_day" name="{name}">'
        + {"passed": "", "failed": "<failure/>", "error": "<error/>", "skipped": "<skipped/>"}[
            outcome
        ]
        + "</testcase>"
        for name, outcome in cases.items()
    )
    path.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>")
    return path


def test_a_test_that_passed_and_failed_is_flaky_and_one_that_always_failed_is_broken(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "e2e.json"
    report.write_text(
        json.dumps(
            playwright_report(
                {
                    "approves a draft": ["passed", "timedOut", "passed"],
                    "signs in": ["passed", "passed", "passed"],
                    "pauses a search": ["failed", "failed", "failed"],
                    "is skipped": ["skipped", "skipped", "skipped"],
                }
            )
        )
    )

    assert flake_report.main(["--playwright", str(report)]) == 1
    out = capsys.readouterr().out
    assert "3 tests, 1 flaky, 1 failing every run" in out
    assert "flaky: `[chromium] search.spec.ts > approves a draft`" in out
    assert "failing: `[chromium] search.spec.ts > pauses a search`" in out
    assert "signs in" not in out


def test_steady_runs_pass(tmp_path: Path) -> None:
    runs = [junit(tmp_path / f"{i}.xml", {"test_a": "passed", "test_b": "skipped"}) for i in "123"]
    assert flake_report.main(["--junit", *map(str, runs)]) == 0


def test_junit_failures_and_errors_both_count_across_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = junit(tmp_path / "1.xml", {"test_a": "failed", "test_b": "passed"})
    second = junit(tmp_path / "2.xml", {"test_a": "passed", "test_b": "error"})
    assert flake_report.main(["--junit", str(first), str(second)]) == 1
    out = capsys.readouterr().out
    assert "tests.workflows.test_day::test_a" in out
    assert "tests.workflows.test_day::test_b" in out


def test_a_missing_report_fails_the_job(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A run that crashed before writing its report isn't a clean night."""
    present = junit(tmp_path / "1.xml", {"test_a": "passed"})
    absent = tmp_path / "2.xml"
    assert flake_report.main(["--junit", str(present), str(absent)]) == 1
    assert "wasn't written" in capsys.readouterr().out


def test_a_playwright_run_that_stopped_before_its_tests_fails_the_job(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A web server that timed out leaves top-level errors and tests with no results."""
    report = tmp_path / "e2e.json"
    report.write_text(
        json.dumps(
            {
                "errors": [{"message": "Error: webServer timed out\n    at the stack"}],
                "suites": [
                    {
                        "title": "a.spec.ts",
                        "specs": [
                            {"title": "t", "tests": [{"projectName": "chromium", "results": []}]}
                        ],
                    }
                ],
            }
        )
    )
    assert flake_report.main(["--playwright", str(report)]) == 1
    out = capsys.readouterr().out
    assert "### Run errors" in out
    assert "Playwright: Error: webServer timed out" in out
    assert "at the stack" not in out


def test_a_report_with_no_tests_fails_the_job(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No outcomes at all, with no error to explain it, still isn't a clean night."""
    report = tmp_path / "e2e.json"
    report.write_text(json.dumps({"suites": []}))
    empty = tmp_path / "1.xml"
    empty.write_text("<testsuites><testsuite></testsuite></testsuites>")
    assert flake_report.main(["--playwright", str(report), "--junit", str(empty)]) == 1
    out = capsys.readouterr().out
    assert "has no test results" in out
    assert "pytest: the JUnit reports have no test results" in out


def test_the_summary_goes_to_the_step_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    run = junit(tmp_path / "1.xml", {"test_a": "passed"})
    assert flake_report.main(["--junit", str(run)]) == 0
    assert summary.read_text().startswith("## Flake report")
