"""Refuses any loosening of the lint, type, test and coverage setup, and any suppression comment.

Run by `make structure` (part of `make check`, so the pre-commit hook and CI run it too). Each
refusal names the file and what changed. The floors and lists below are the agreed baseline:
raising a floor or adding a rule means editing both the config and this file, lowering one
means arguing for it in review.
"""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "api" / "pyproject.toml"
MAKEFILE = ROOT / "Makefile"
ESLINT = ROOT / "web" / "eslint.config.js"
PACKAGE = ROOT / "web" / "package.json"
PRETTIERIGNORE = ROOT / "web" / ".prettierignore"
TSCONFIG = ROOT / "web" / "tsconfig.json"
TSCONFIG_PROJECTS = (ROOT / "web" / "tsconfig.app.json", ROOT / "web" / "tsconfig.node.json")
VITE = ROOT / "web" / "vite.config.ts"
WEB_COVERAGE_GATE = ROOT / "web" / "scripts" / "coverage.mjs"
CI = ROOT / ".github" / "workflows" / "ci.yml"

RUFF_SELECT = frozenset(
    {
        *("E", "F", "I", "UP", "B", "ASYNC", "RUF", "SIM", "C4", "PIE", "RET"),
        *("PTH", "PERF", "ERA", "PT", "ISC", "TID", "SLF", "LOG", "G", "PGH", "T20", "ANN"),
    }
)
RUFF_LOOSENING = frozenset(
    {
        "ignore",
        "extend-ignore",
        "per-file-ignores",
        "extend-per-file-ignores",
        "unfixable",
        "extend-safe-fixes",
        "exclude",
        "extend-exclude",
        "force-exclude",
        "external",
        "include",
    }
)
MYPY_KEYS = frozenset({"python_version", "strict", "warn_unreachable", "plugins", "overrides"})
MYPY_UNTYPED_MODULES = frozenset({"asyncpg.*", "boto3.*", "botocore.*"})
API_COVERAGE_FLOOR = 86
API_COVERAGE_OMIT = frozenset({"app/smoke_llm.py", "app/worker.py", "app/openapi_export.py"})
WEB_COVERAGE_FLOORS = {"statements": 85, "branches": 80, "functions": 80, "lines": 89}
WEB_COVERAGE_EXCLUDE = '["src/**/*.test.{ts,tsx}", "src/**/*.d.ts", "src/test/**"]'
TS_STRICT_OPTIONS = (
    "strict",
    "noUncheckedIndexedAccess",
    "noUnusedLocals",
    "noUnusedParameters",
    "noFallthroughCasesInSwitch",
)

ESLINT_IGNORES = (
    "dist",
    "node_modules",
    "coverage",
    "playwright-report",
    "test-results",
    "src/lib/api/schema.d.ts",
)
PRETTIER_IGNORES = (
    "dist",
    "coverage",
    "node_modules",
    "playwright-report",
    "test-results",
    "public",
    "src/lib/api/schema.d.ts",
    "openapi.json",
    "package-lock.json",
    "*.tsbuildinfo",
)

RULE_OFF_OR_WARN = re.compile(
    r"""["']?[\w@/-]+["']?\s*:\s*\[?\s*(["'](?:off|warn)["']|[01])\s*[,\]}\n]"""
)

SOURCE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".sh"})
SOURCE_NAMES = frozenset({"scripts/hooks/pre-commit"})
GENERATED = frozenset({"web/src/lib/api/schema.d.ts"})
# Built from pieces so this file doesn't refuse itself.
SUPPRESSIONS = re.compile(
    "|".join(
        [
            r"#\s*no" + r"qa\b",
            r"#\s*type:\s*ig" + r"nore\b",
            r"eslint-dis" + r"able",
            r"@ts-ig" + r"nore",
            r"@ts-expect" + r"-error",
            r"@ts-no" + r"check",
            r"pragma:\s*no\s*co" + r"ver",
            r"shellcheck\s+dis" + r"able",
            r"/\*\s*es" + r"lint\s",
            r"fmt:\s*(?:sk" + r"ip|of" + r"f)\b",
            r"prettier-ig" + r"nore",
            r"\b(?:v8|c8|istanbul)\s+ig" + r"nore\b",
            r"pyright:\s*ig" + r"nore\b",
        ]
    )
)


def table(data: dict[str, object], *path: str) -> dict[str, object]:
    for key in path:
        inner = data.get(key, {})
        data = inner if isinstance(inner, dict) else {}
    return data


def check_ruff(pyproject: dict[str, object]) -> list[str]:
    errors: list[str] = []
    ruff = table(pyproject, "tool", "ruff")
    lint = table(ruff, "lint")
    scopes = (
        (ruff, "[tool.ruff]"),
        (lint, "[tool.ruff.lint]"),
        (table(ruff, "format"), "[tool.ruff.format]"),
    )
    for scope, name in scopes:
        errors.extend(
            f"api/pyproject.toml: {name} sets {key}, which waives ruff rules or narrows its files"
            for key in sorted(RUFF_LOOSENING & scope.keys())
        )
    select = lint.get("select")
    chosen = frozenset(select) if isinstance(select, list) else frozenset()
    if missing := RUFF_SELECT - chosen:
        errors.append(f"api/pyproject.toml: ruff select is missing {', '.join(sorted(missing))}")
    errors.extend(
        f"{path.relative_to(ROOT)}: a ruff config of its own overrides api/pyproject.toml"
        for name in ("ruff.toml", ".ruff.toml")
        for path in ROOT.rglob(name)
        if "node_modules" not in path.parts and ".venv" not in path.parts
    )
    return errors


def check_mypy(pyproject: dict[str, object]) -> list[str]:
    errors: list[str] = []
    mypy = table(pyproject, "tool", "mypy")
    if mypy.get("strict") is not True:
        errors.append("api/pyproject.toml: mypy strict must be true")
    if mypy.get("warn_unreachable") is not True:
        errors.append("api/pyproject.toml: mypy warn_unreachable must be true")
    errors.extend(
        f"api/pyproject.toml: [tool.mypy] sets {key}; only {', '.join(sorted(MYPY_KEYS))} "
        "may be set"
        for key in sorted(mypy.keys() - MYPY_KEYS)
    )
    overrides = mypy.get("overrides", [])
    for override in overrides if isinstance(overrides, list) else []:
        entry = override if isinstance(override, dict) else {}
        modules = entry.get("module", [])
        names = frozenset(modules if isinstance(modules, list) else [modules])
        if entry.keys() != {"module", "ignore_missing_imports"}:
            errors.append(
                "api/pyproject.toml: a mypy override may only set ignore_missing_imports, "
                f"not {', '.join(sorted(entry.keys() - {'module'}))}"
            )
        if extra := names - MYPY_UNTYPED_MODULES:
            errors.append(
                f"api/pyproject.toml: mypy ignores missing imports for {', '.join(sorted(extra))}"
            )
    errors.extend(
        f"api/{name}: mypy config outside api/pyproject.toml"
        for name in ("mypy.ini", ".mypy.ini", "setup.cfg")
        if (ROOT / "api" / name).exists()
    )
    return errors


def check_pytest(pyproject: dict[str, object]) -> list[str]:
    errors: list[str] = []
    pytest = table(pyproject, "tool", "pytest", "ini_options")
    addopts = pytest.get("addopts", [])
    if not isinstance(addopts, list) or "--strict-markers" not in addopts:
        errors.append("api/pyproject.toml: pytest addopts must include --strict-markers")
    if pytest.get("xfail_strict") is not True:
        errors.append("api/pyproject.toml: pytest xfail_strict must be true")
    if pytest.get("filterwarnings") != ["error"]:
        errors.append('api/pyproject.toml: pytest filterwarnings must be exactly ["error"]')
    return errors


def check_coverage(pyproject: dict[str, object]) -> list[str]:
    errors: list[str] = []
    report = table(pyproject, "tool", "coverage", "report")
    floor = report.get("fail_under", 0)
    if not isinstance(floor, int | float) or floor < API_COVERAGE_FLOOR:
        errors.append(
            f"api/pyproject.toml: coverage fail_under is {floor}, below {API_COVERAGE_FLOOR}"
        )
    errors.extend(
        f"api/pyproject.toml: coverage sets {key}, which hides code"
        for key in ("exclude_lines", "exclude_also", "partial_branches")
        if key in report
    )
    omit = table(pyproject, "tool", "coverage", "run").get("omit", [])
    if extra := frozenset(omit if isinstance(omit, list) else []) - API_COVERAGE_OMIT:
        errors.append(f"api/pyproject.toml: coverage omits {', '.join(sorted(extra))}")

    # The web floors count Vitest and the e2e specs together, so they live in the gate that merges
    # the two (web/scripts/coverage.mjs), which CI's e2e job and make confirm run after the specs.
    gate = WEB_COVERAGE_GATE.read_text()
    floors = re.search(r"^const FLOORS = \{([^}]*)\};$", gate, re.MULTILINE)
    for name, minimum in WEB_COVERAGE_FLOORS.items():
        found = floors and re.search(rf"\b{name}:\s*(\d+(?:\.\d+)?)", floors.group(1))
        if not found or float(found.group(1)) < minimum:
            errors.append(f"web/scripts/coverage.mjs: the {name} floor is below {minimum}")
    vite = VITE.read_text()
    exclude = re.search(r"exclude:\s*(\[[^\]]*\])", vite)
    if exclude is None or exclude.group(1) != WEB_COVERAGE_EXCLUDE:
        errors.append(f"web/vite.config.ts: coverage exclude must stay {WEB_COVERAGE_EXCLUDE}")
    if '"json"' not in vite:
        errors.append("web/vite.config.ts: coverage must write the json report the gate reads")
    makefile = MAKEFILE.read_text()
    if not re.search(
        r"^coverage-web:\n\tcd web && node scripts/coverage\.mjs$", makefile, re.MULTILINE
    ):
        errors.append("Makefile: coverage-web must run web/scripts/coverage.mjs")
    confirm = re.search(r"^confirm:\n((?:\t.*\n)+)", makefile, re.MULTILINE)
    if confirm is None or not re.search(
        r"E2E_COVERAGE=web .*\be2e\n\t.*\bcoverage-web\b", confirm.group(1)
    ):
        errors.append("Makefile: confirm must run e2e with E2E_COVERAGE=web, then coverage-web")
    ci = CI.read_text()
    if "E2E_COVERAGE: web" not in ci or "- run: make coverage-web" not in ci:
        errors.append(
            ".github/workflows/ci.yml: the e2e shards must record E2E_COVERAGE=web and "
            "web-coverage must run make coverage-web on them"
        )
    if "- run: make coverage-api" not in ci:
        errors.append(".github/workflows/ci.yml: api-coverage must run make coverage-api")
    return errors


def check_eslint() -> list[str]:
    config = ESLINT.read_text()
    errors = [
        f"web/eslint.config.js: {required} is missing"
        for required in (
            "tseslint.configs.strictTypeChecked",
            "tseslint.configs.stylisticTypeChecked",
            "projectService:",
            'reportUnusedDisableDirectives: "error"',
            "noInlineConfig: true",
            (
                '"@typescript-eslint/consistent-type-assertions": '
                '["error", { assertionStyle: "never" }]'
            ),
        )
        if required not in config
    ]
    errors.extend(
        f"web/eslint.config.js: {loosening} loosens the lint"
        for loosening in ("disableTypeChecked", "noInlineConfig: false")
        if loosening in config
    )
    errors.extend(
        f"web/eslint.config.js:{config.count(chr(10), 0, found.start()) + 1}: a rule set to "
        f"{found.group(1)}; every rule is an error"
        for found in RULE_OFF_OR_WARN.finditer(config)
    )
    ignores = re.search(r"globalIgnores\(\[(.*?)\]\)", config, re.DOTALL)
    listed = tuple(re.findall(r"""["']([^"']+)["']""", ignores.group(1))) if ignores else ()
    others = config.count("globalIgnores(") != 1 or re.search(r"\bignores\s*:", config)
    if listed != ESLINT_IGNORES or others:
        errors.append(
            f"web/eslint.config.js: globalIgnores must stay {list(ESLINT_IGNORES)}, with no "
            "other ignores"
        )
    kept = tuple(
        line.strip()
        for line in PRETTIERIGNORE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    )
    if kept != PRETTIER_IGNORES:
        errors.append(f"web/.prettierignore: the entries must stay {list(PRETTIER_IGNORES)}")

    scripts = json.loads(PACKAGE.read_text()).get("scripts", {})
    lint = scripts.get("lint", "") if isinstance(scripts, dict) else ""
    if not re.search(r"\beslint \. [^&]*--max-warnings 0", lint):
        errors.append('web/package.json: the lint script must run "eslint . --max-warnings 0"')
    if not re.search(r"\bprettier --check \.", lint):
        errors.append('web/package.json: the lint script must run "prettier --check ."')
    if not re.search(r"\bnode scripts/check-e2e-mocks\.mjs\b", lint):
        errors.append("web/package.json: the lint script must run scripts/check-e2e-mocks.mjs")
    prettier = ROOT / "web" / ".prettierrc.json"
    style = json.loads(prettier.read_text()) if prettier.exists() else {}
    if style.get("tabWidth") != 4 or style.get("singleQuote") not in (None, False):
        errors.append("web/.prettierrc.json: hand-written code uses four spaces and double quotes")
    return errors


def check_tsconfig() -> list[str]:
    options = json.loads(TSCONFIG.read_text()).get("compilerOptions", {})
    errors = [
        f"web/tsconfig.json: compilerOptions.{name} must be true"
        for name in TS_STRICT_OPTIONS
        if options.get(name) is not True
    ]
    for project in TSCONFIG_PROJECTS:
        overrides = json.loads(project.read_text()).get("compilerOptions", {})
        errors.extend(
            f"web/{project.name}: compilerOptions.{name} must not be overridden"
            for name in TS_STRICT_OPTIONS
            if name in overrides
        )
    app = json.loads(TSCONFIG_PROJECTS[0].read_text()).get("compilerOptions", {})
    if "node" in app.get("types", []):
        errors.append('web/tsconfig.app.json: browser code must not get Node types ("node")')
    return errors


def check_makefile() -> list[str]:
    errors: list[str] = []
    makefile = MAKEFILE.read_text()
    if not re.search(r"(?i)ruff\)? check --ignore-noqa", makefile):
        errors.append("Makefile: lint-api must run ruff check with --ignore-noqa")
    if not re.search(
        r"^PY_SCRIPTS = \.\./scripts \.\./web/scripts/ridge\.py$", makefile, re.MULTILINE
    ):
        errors.append("Makefile: PY_SCRIPTS must stay ../scripts ../web/scripts/ridge.py")
    if not re.search(r"(?i)ruff\)? check --ignore-noqa .*\$\(PY_SCRIPTS\)", makefile):
        errors.append("Makefile: lint-api must run ruff check over $(PY_SCRIPTS)")
    test_api = re.search(r"^test-api:\n((?:\t.*\n)+)", makefile, re.MULTILINE)
    if test_api is None or "--cov" not in test_api.group(1) or "--ignore" in test_api.group(1):
        errors.append(
            "Makefile: test-api must run every API test, the workflow tests included, under "
            "coverage, since the floor counts them"
        )
    tiers = re.search(r"^API_TIERS = (.*)$", makefile, re.MULTILINE)
    listed = tiers.group(1).split() if tiers else []
    with_tests = sorted(
        path.name
        for path in (ROOT / "api" / "tests").iterdir()
        if path.is_dir() and path.name != "migrations" and any(path.rglob("test_*.py"))
    )
    if sorted(listed) != with_tests:
        errors.append(f"Makefile: API_TIERS must be the test directories {with_tests}")
    if any((ROOT / "api" / "tests").glob("test_*.py")):
        errors.append("api/tests: a test file outside a tier directory runs in no CI job")
    matrix = re.search(r"^\s+tier: \[(.*)\]$", CI.read_text(), re.MULTILINE)
    if matrix is None or [tier.strip() for tier in matrix.group(1).split(",")] != listed:
        errors.append(".github/workflows/ci.yml: the api job's tiers must be API_TIERS, in order")
    if not re.search(r"mypy app tests migrations \.\./scripts", makefile):
        errors.append("Makefile: typecheck-api must run mypy over app, tests, migrations, scripts")
    check = re.search(r"^check:(.*)$", makefile, re.MULTILINE)
    if check is None or not {"lint", "typecheck", "schema-check", "structure"} <= set(
        check.group(1).split()
    ):
        errors.append("Makefile: check must run lint, typecheck, schema-check and structure")
    return errors


def source_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    return [
        ROOT / name
        for name in listed
        if name
        and (Path(name).suffix in SOURCE_SUFFIXES or name in SOURCE_NAMES)
        and name not in GENERATED
        and (ROOT / name).is_file()
    ]


def check_suppressions() -> list[str]:
    errors: list[str] = []
    for path in source_files():
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if found := SUPPRESSIONS.search(line):
                errors.append(f"{path.relative_to(ROOT)}:{number}: {found.group(0)}")
    return errors


def main() -> int:
    pyproject = tomllib.loads(PYPROJECT.read_text())
    errors = [
        *check_ruff(pyproject),
        *check_mypy(pyproject),
        *check_pytest(pyproject),
        *check_coverage(pyproject),
        *check_eslint(),
        *check_tsconfig(),
        *check_makefile(),
        *check_suppressions(),
    ]
    if errors:
        sys.stderr.write("".join(f"{error}\n" for error in errors))
        sys.stderr.write(f"check_structure: {len(errors)} refusals\n")
        return 1
    sys.stdout.write("check_structure: the lint, type and coverage setup is intact\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
