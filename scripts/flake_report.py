"""Find the flaky tests in repeated runs, for the nightly flake job (.github/workflows/flake.yml).

The job runs the e2e suite with `--repeat-each=3 --retries=0` and Playwright's JSON reporter, and
the workflow tests three times with a JUnit XML report each. This script reads those reports and
groups every outcome by test. A test that both passed and failed is flaky; a test that failed on
every run is broken, which the job reports too, because the nightly run is often the first to
see it. Skipped runs don't count either way.

    python scripts/flake_report.py --playwright results.json --junit run1.xml run2.xml ...

It prints one line per flaky or broken test, appends the same list as Markdown to
$GITHUB_STEP_SUMMARY when that's set, and exits 1 when it finds any, so the job goes red. The
job ignores the suites' own exit status and leaves the verdict here, so a run that never got as
far as its tests fails too: a report that wasn't written, a Playwright report with top-level
errors (a web server that didn't start, a spec that didn't load), and a report with no test
results at all. Stdlib only, so it runs on the runner's own Python.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TypedDict

PASSED = "passed"
FAILED = "failed"

PLAYWRIGHT_FAILED = {"failed", "timedOut", "interrupted"}


class PlaywrightResult(TypedDict, total=False):
    status: str


class PlaywrightTest(TypedDict, total=False):
    projectName: str
    results: list[PlaywrightResult]


class PlaywrightSpec(TypedDict, total=False):
    title: str
    tests: list[PlaywrightTest]


class PlaywrightSuite(TypedDict, total=False):
    title: str
    specs: list[PlaywrightSpec]
    suites: list[PlaywrightSuite]


class PlaywrightError(TypedDict, total=False):
    message: str
    value: str


class PlaywrightReport(TypedDict, total=False):
    suites: list[PlaywrightSuite]
    errors: list[PlaywrightError]


def playwright_outcomes(report: PlaywrightReport) -> Iterator[tuple[str, str]]:
    """Yield (test id, passed or failed) for every run in a Playwright JSON report."""

    def walk(suite: PlaywrightSuite, path: tuple[str, ...]) -> Iterator[tuple[str, str]]:
        title = suite.get("title", "")
        here = (*path, title) if title else path
        for spec in suite.get("specs", []):
            name = " > ".join((*here, spec.get("title", "")))
            for test in spec.get("tests", []):
                test_id = f"[{test.get('projectName', '')}] {name}"
                for result in test.get("results", []):
                    status = result.get("status")
                    if status == "passed":
                        yield test_id, PASSED
                    elif status in PLAYWRIGHT_FAILED:
                        yield test_id, FAILED
        for child in suite.get("suites", []):
            yield from walk(child, here)

    for suite in report.get("suites", []):
        yield from walk(suite, ())


def junit_outcomes(root: ET.Element) -> Iterator[tuple[str, str]]:
    """Yield (test id, passed or failed) for every test case in a JUnit XML report."""
    for case in root.iter("testcase"):
        test_id = f"{case.get('classname', '')}::{case.get('name', '')}"
        if case.find("skipped") is not None:
            continue
        if case.find("failure") is not None or case.find("error") is not None:
            yield test_id, FAILED
        else:
            yield test_id, PASSED


def classify(outcomes: Iterable[tuple[str, str]]) -> tuple[list[str], list[str], int]:
    """Split the tests into flaky and broken, and count every test seen."""
    seen: dict[str, set[str]] = defaultdict(set)
    for test_id, outcome in outcomes:
        seen[test_id].add(outcome)
    flaky = sorted(t for t, o in seen.items() if o == {PASSED, FAILED})
    broken = sorted(t for t, o in seen.items() if o == {FAILED})
    return flaky, broken, len(seen)


def playwright_errors(report: PlaywrightReport) -> list[str]:
    """The first line of each run-level error in a Playwright JSON report.

    Playwright puts failures that happen outside any test here, such as a webServer that timed
    out or a spec file that failed to import. The run stops, every test is left with no
    results, and stats.unexpected stays 0, so the tests alone would read as a quiet night.
    """
    lines: list[str] = []
    for error in report.get("errors", []):
        message = error.get("message") or error.get("value") or "unknown error"
        lines.append(message.strip().splitlines()[0] if message.strip() else "unknown error")
    return lines


def report(label: str, flaky: list[str], broken: list[str], total: int) -> list[str]:
    lines = [f"### {label}: {total} tests, {len(flaky)} flaky, {len(broken)} failing every run"]
    lines += [f"- flaky: `{t}`" for t in flaky]
    lines += [f"- failing: `{t}`" for t in broken]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--playwright", type=Path, help="a Playwright JSON report")
    parser.add_argument("--junit", type=Path, nargs="*", default=[], help="JUnit XML reports")
    args = parser.parse_args(argv)

    sections: list[str] = []
    found = False
    missing: list[str] = []
    run_errors: list[str] = []

    if args.playwright is not None:
        if args.playwright.is_file():
            data: PlaywrightReport = json.loads(args.playwright.read_text())
            flaky, broken, total = classify(playwright_outcomes(data))
            sections += report("End to end (Playwright)", flaky, broken, total)
            found = found or bool(flaky or broken)
            run_errors += [f"Playwright: {e}" for e in playwright_errors(data)]
            if total == 0:
                run_errors.append(f"Playwright: `{args.playwright}` has no test results")
        else:
            missing.append(str(args.playwright))

    junit: list[tuple[str, str]] = []
    for path in args.junit:
        if path.is_file():
            junit.extend(junit_outcomes(ET.parse(path).getroot()))
        else:
            missing.append(str(path))
    if args.junit:
        flaky, broken, total = classify(junit)
        sections += report("Workflow tests (pytest)", flaky, broken, total)
        found = found or bool(flaky or broken)
        if total == 0 and len(missing) < len(args.junit):
            run_errors.append("pytest: the JUnit reports have no test results")

    if run_errors:
        # The suite stopped before its tests ran, or ran none: that's a failure worth seeing,
        # and an intermittent one (a dev server that's slow to start) is the kind this job hunts.
        sections.append("### Run errors")
        sections += [f"- {e}" for e in run_errors]
        found = True

    if missing:
        # A report that was never written means its run crashed before the end: that's a failure
        # worth seeing, not a clean night.
        sections.append("### Missing reports")
        sections += [f"- `{m}` wasn't written; that run stopped early" for m in missing]
        found = True

    text = "\n".join(sections)
    sys.stdout.write(f"{text}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as f:
            f.write(f"## Flake report\n\n{text}\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
