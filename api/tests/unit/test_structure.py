"""scripts/check_structure.py, the gate that refuses suppressions and a loosened lint setup.

It lives outside the app, so it's loaded from its path. The suppression forms are written in
pieces so this file doesn't trip the check it tests.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_structure.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_structure", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


structure = load()

REFUSED = [
    ("api/a.py", "x = 1  # no" + "qa: E501"),
    ("api/b.py", "x = f()  # type: " + "ignore[no-untyped-call]"),
    ("api/c.py", "x = (1,)  # fmt: " + "skip"),
    ("api/d.py", "# fmt: " + "off"),
    ("api/e.py", "x = f()  # pyright: " + "ignore"),
    ("api/f.py", "if x:  # pragma: no " + "cover"),
    ("web/a.ts", "// eslint-dis" + "able-next-line"),
    ("web/b.ts", "/* es" + 'lint @typescript-eslint/no-explicit-any: "off" */'),
    ("web/c.ts", "// @ts-ig" + "nore"),
    ("web/d.ts", "// @ts-expect" + "-error"),
    ("web/e.tsx", "{/* prettier-ig" + "nore */}"),
    ("web/f.ts", "// prettier-ig" + "nore"),
    ("web/g.ts", "/* v8 ig" + "nore next */"),
    ("web/h.ts", "/* c8 ig" + "nore start */"),
    ("web/i.ts", "/* istanbul ig" + "nore else */"),
    ("scripts/a.sh", "# shellcheck dis" + "able=SC2086"),
]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.setattr(structure, "ROOT", tmp_path)
    return tmp_path


@pytest.mark.parametrize(("name", "line"), REFUSED)
def test_every_suppression_form_is_refused_in_a_source_file(
    repo: Path, name: str, line: str
) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"first = 1\n{line}\n")

    assert structure.check_suppressions() == [
        f"{name}:2: {structure.SUPPRESSIONS.search(line).group(0)}"
    ]


def test_prose_that_mentions_the_tools_passes(repo: Path) -> None:
    (repo / "notes.py").write_text(
        '"""Format with ruff, lint with eslint, and ignore nothing."""\n'
        "# We never skip formatting or type checks here.\n"
    )
    (repo / "view.ts").write_text("// eslint runs over this file with prettier\n")

    assert structure.check_suppressions() == []


def test_the_eslint_config_must_refuse_inline_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert structure.check_eslint() == []

    loosened = tmp_path / "eslint.config.js"
    loosened.write_text(structure.ESLINT.read_text().replace("noInlineConfig: true, ", "", 1))
    monkeypatch.setattr(structure, "ESLINT", loosened)

    assert structure.check_eslint() == ["web/eslint.config.js: noInlineConfig: true is missing"]
