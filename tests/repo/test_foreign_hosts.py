"""Console and app runtime load nothing from a foreign host (STU-13-A5, B-10).

Fonts, scripts, styles, images and frames come from the stack itself. The
check reads HTML, CSS and JavaScript and reports every resource that would be
loaded from an absolute or protocol-relative address; links a person follows
(``<a href>``) and XML namespaces are not loads and stay allowed.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import foreign_hosts
import pytest

REPO = Path(__file__).resolve().parents[2]


def _write(root: Path, rel: str, body: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("rel", "body"),
    [
        ("index.html", '<link rel="stylesheet" href="https://fonts.example.com/css?family=x">'),
        ("index.html", "<script src='//cdn.example.com/lib.js'></script>"),
        ("index.html", '<img srcset="/a.png 1x, https://img.example.com/b.png 2x">'),
        ("index.html", '<iframe src="https://frame.example.com/"></iframe>'),
        ("index.html", '<link rel="preconnect" href="https://fonts.example.com">'),
        ("app.css", "@import url('https://fonts.example.com/inter.css');"),
        ("app.css", '@import "https://cdn.example.com/reset.css";'),
        ("app.css", "@font-face { src: url(https://fonts.example.com/inter.woff2); }"),
        ("main.js", 'import x from "https://cdn.example.com/x.mjs";'),
        ("main.js", "const m = await import('https://cdn.example.com/x.mjs');"),
        ("bundle.min.js", 'n.src="https://cdn.example.com/s.js";'),
    ],
)
def test_a_resource_from_a_foreign_host_is_found(tmp_path: Path, rel: str, body: str) -> None:
    _write(tmp_path, rel, body)
    found = foreign_hosts.scan([tmp_path])
    assert len(found) == 1, found
    assert found[0].path.name == Path(rel).name
    assert "example.com" in found[0].reference


def test_links_namespaces_and_local_resources_are_not_loads(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "index.html",
        """\
        <a href="https://docs.example.com/help">Help</a>
        <svg xmlns="http://www.w3.org/2000/svg"><use href="#icon"/></svg>
        <link rel="stylesheet" href="/assets/app.css">
        <script type="module" src="./main.js"></script>
        <img src="data:image/png;base64,AAAA">
        """,
    )
    _write(tmp_path, "app.css", "@font-face { src: url(/fonts/inter.woff2); } a{b:url(data:x)}")
    _write(tmp_path, "main.js", 'import x from "./x.js"; const doc = "https://docs.example.com";')
    assert foreign_hosts.scan([tmp_path]) == []


def test_console_app_host_and_templates_load_nothing_from_outside() -> None:
    """The shipped sources of every page Studio serves (console, app host, templates)."""
    roots = [
        REPO / "apps" / "console" / "index.html",
        REPO / "apps" / "console" / "src",
        REPO / "apps" / "console" / "public",
        REPO / "services" / "app-host" / "src",
        REPO / "templates",
        REPO / "packages" / "sdk" / "src",
        REPO / "packages" / "blocks" / "src",
    ]
    found = foreign_hosts.scan([r for r in roots if r.exists()])
    assert found == [], "\n".join(f"{f.path}: {f.reference}" for f in found)


def test_the_command_fails_on_a_finding(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "dist/index.html", '<script src="https://cdn.example.com/x.js"></script>')
    assert foreign_hosts.main([str(tmp_path / "dist")]) == 1
    assert "cdn.example.com" in capsys.readouterr().out
    _write(tmp_path, "clean/index.html", '<script src="/x.js"></script>')
    assert foreign_hosts.main([str(tmp_path / "clean")]) == 0
    assert foreign_hosts.main([str(tmp_path / "missing")]) == 2  # noqa: PLR2004
