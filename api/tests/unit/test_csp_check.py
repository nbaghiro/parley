"""scripts/csp_check.py, which make image-check runs on the built web bundle against
render.yaml's Content-Security-Policy. Loaded from its path, as it runs outside the app."""

from __future__ import annotations

from pathlib import Path

from tests.helpers import load_script

ROOT = Path(__file__).resolve().parents[3]
csp_check = load_script(ROOT / "scripts" / "csp_check.py")

THEME = "document.documentElement.dataset.theme = 'dark';"
POLICY = (
    "        value: \"default-src 'self'; script-src 'self' 'sha256-{digest}'; "
    "font-src 'self'; object-src 'none'\"\n"
)


def bundle(tmp_path: Path, html: str, css: str = "") -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(html, encoding="utf-8")
    (tmp_path / "assets" / "index.css").write_text(css, encoding="utf-8")
    return tmp_path


def render_yaml(*bodies: str) -> str:
    [digest] = csp_check.inline_script_hashes("".join(f"<script>{b}</script>" for b in bodies))
    return POLICY.format(digest=digest)


def test_an_inline_script_with_attributes_is_hashed_and_a_module_tag_is_not() -> None:
    html = (
        f'<script type="text/javascript" id="theme">{THEME}</script>'
        '<script type="module" crossorigin src="/assets/index.js"></script>'
    )
    assert csp_check.inline_script_hashes(html) == csp_check.inline_script_hashes(
        f"<script>{THEME}</script>"
    )


def test_an_inline_script_the_policy_doesnt_allow_fails(tmp_path: Path) -> None:
    dist = bundle(tmp_path, f"<script>{THEME}</script><script id='x'>alert(1)</script>")
    [problem] = csp_check.problems(dist, render_yaml(THEME))
    assert "index.html has an inline script hashing to sha256-" in problem


def test_a_font_inlined_as_a_data_url_fails_while_font_src_refuses_data(tmp_path: Path) -> None:
    css = "@font-face{font-family:Geist;src:url(data:font/woff2;base64,d09GMgAB) format(woff2)}"
    dist = bundle(tmp_path, f"<script>{THEME}</script>", css)
    assert csp_check.problems(dist, render_yaml(THEME)) == [
        "index.css inlines a font as a data: URL, which font-src doesn't allow"
    ]
    allowing = render_yaml(THEME).replace("font-src 'self'", "font-src 'self' data:")
    assert csp_check.problems(dist, allowing) == []


def test_the_real_index_html_has_one_inline_script_and_render_yaml_allows_it(
    tmp_path: Path,
) -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert len(csp_check.inline_script_hashes(html)) == 1
    dist = bundle(tmp_path, html, "@font-face{src:url(/assets/geist.woff2)}")
    assert csp_check.problems(dist, (ROOT / "render.yaml").read_text(encoding="utf-8")) == []
