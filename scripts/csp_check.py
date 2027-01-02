"""Check a built web bundle against render.yaml's Content-Security-Policy, for make image-check.

    python scripts/csp_check.py <dist> <render.yaml>

Two things the policy would refuse in production and nothing else catches before then:

- An inline script in index.html whose sha256 isn't in `script-src`. Every `<script>` without a
  `src` counts, whatever its other attributes.
- A font Vite inlined into the CSS as a `data:` URL while `font-src` doesn't allow `data:`.
  web/vite.config.ts keeps fonts as files, so this holds that setting.

It prints a line per problem and exits 1 when there is one. Stdlib only, so it runs on the
machine's own Python.
"""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from pathlib import Path

INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.S | re.I)
DATA_FONT = re.compile(r"url\(\s*['\"]?data:(?:font/|application/(?:x-)?font)", re.I)


def policy(render_yaml: str) -> dict[str, list[str]]:
    """The Content-Security-Policy header render.yaml sets, directive by directive."""
    for line in render_yaml.splitlines():
        if "script-src" in line and "default-src" in line:
            value = line.split(":", 1)[1].strip().strip("\"'")
            directives: dict[str, list[str]] = {}
            for part in value.split(";"):
                words = part.split()
                if words:
                    directives[words[0]] = words[1:]
            return directives
    raise ValueError("render.yaml sets no Content-Security-Policy with a script-src")


def inline_script_hashes(html: str) -> list[str]:
    return [
        base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        for body in INLINE_SCRIPT.findall(html)
    ]


def problems(dist: Path, render_yaml: str) -> list[str]:
    csp = policy(render_yaml)
    allowed = set(csp.get("script-src", []))
    html = (dist / "index.html").read_text(encoding="utf-8")
    found = [
        f"index.html has an inline script hashing to sha256-{digest}, "
        "which script-src doesn't allow"
        for digest in inline_script_hashes(html)
        if f"'sha256-{digest}'" not in allowed
    ]
    if "data:" not in csp.get("font-src", csp.get("default-src", [])):
        found += [
            f"{css.name} inlines a font as a data: URL, which font-src doesn't allow"
            for css in sorted((dist / "assets").glob("*.css"))
            if DATA_FONT.search(css.read_text(encoding="utf-8"))
        ]
    return found


def main(argv: list[str]) -> int:
    dist, render = Path(argv[1]), Path(argv[2])
    found = problems(dist, render.read_text(encoding="utf-8"))
    for line in found:
        sys.stderr.write(f"{line}\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
