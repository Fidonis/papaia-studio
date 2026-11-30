"""The platform prelude: text, insertion and agreement with the static checks."""

from __future__ import annotations

import re
from importlib import resources

import pytest

from papaia_studio_core.checks.findings import CheckCode, Severity
from papaia_studio_core.checks.patterns import scan_html, scan_javascript
from papaia_studio_core.checks.runtime import (
    BLOCKED_GLOBALS,
    CSP_DIRECTIVES,
    FRAME_TAGS,
    PRELUDE_ROUTE_PREFIX,
    REPORTED_APIS,
    contains_frame_markup,
    inject_prelude,
    prelude_path,
    prelude_source,
)

SHELL = "https://tools.example.com"
RAW = (resources.files("papaia_studio_core.checks") / "prelude.js").read_text(encoding="utf-8")


def test_prelude_globals_match_the_python_list() -> None:
    block = re.search(r"var GLOBALS = \[(.*?)\];", RAW, re.DOTALL)
    assert block is not None
    names = tuple(re.findall(r'"([^"]+)"', block.group(1)))
    assert names == BLOCKED_GLOBALS


def test_prelude_csp_directives_match_the_python_list() -> None:
    block = re.search(r"var CSP_DIRECTIVES = \[(.*?)\];", RAW, re.DOTALL)
    assert block is not None
    assert tuple(re.findall(r'"([^"]+)"', block.group(1))) == CSP_DIRECTIVES
    assert {f"csp.{d}" for d in CSP_DIRECTIVES} <= REPORTED_APIS


def test_prelude_reports_only_the_closed_vocabulary() -> None:
    literals = set(re.findall(r'(?:report|blocked|stub)\("([^"]+)"\)', RAW))
    assert literals
    assert literals <= REPORTED_APIS
    # Every global is reported under its own name through stub(GLOBALS[i]).
    assert set(BLOCKED_GLOBALS) <= REPORTED_APIS


def test_prelude_activity_signal_is_bare_and_throttled() -> None:
    """Kiosk idle (UI-02): the prelude reports that input happened, never what it was."""
    posts = re.findall(r"apply\(portPost, connection\.port, \[(.+?)\]\)", RAW)
    assert posts == ['{ ns: "papaia-studio", type: "activity" }']
    events = re.search(r"var ACTIVITY_EVENTS = \[([^\]]+)\]", RAW)
    assert events is not None
    assert events.group(1) == '"pointerdown", "keydown", "touchstart", "wheel"'
    assert "var ACTIVITY_INTERVAL = 5000;" in RAW
    assert "{ capture: true, passive: true }" in RAW


def test_prelude_frame_tags_match() -> None:
    selector = re.search(r'var FRAME_SELECTOR = "([^"]+)"', RAW)
    assert selector is not None
    assert tuple(selector.group(1).split(",")) == FRAME_TAGS


def test_prelude_source_fills_in_the_shell_origin() -> None:
    text = prelude_source(SHELL).decode()
    assert f'var SHELL_ORIGIN = "{SHELL}";' in text
    assert "__TY_SHELL_ORIGIN__" not in text
    # Nothing in the prelude posts to a wildcard target origin.
    assert '"*"' not in text


@pytest.mark.parametrize(
    "origin",
    ['https://x.example"+alert(1)+"', "javascript:alert(1)", "https://x.example/path", ""],
)
def test_prelude_source_rejects_unsafe_origins(origin: str) -> None:
    with pytest.raises(ValueError, match="origin"):
        prelude_source(origin)


def test_prelude_path_is_content_addressed() -> None:
    first = prelude_path(SHELL)
    assert first.startswith(f"{PRELUDE_ROUTE_PREFIX}prelude-")
    assert first.endswith(".js")
    assert prelude_path(SHELL) == first
    assert prelude_path("https://other.example.com") != first


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        (b"<!doctype html><html>", b'<!doctype html><script src="/_ty/p.js"></script><html>'),
        (b"<!DOCTYPE HTML>\n<p>", b'<!DOCTYPE HTML><script src="/_ty/p.js"></script>\n<p>'),
        (
            b"\xef\xbb\xbf  <!-- c -->\n<!doctype html><p>",
            b'  <!-- c -->\n<!doctype html><script src="/_ty/p.js"></script><p>',
        ),
        (b"<script src=a.js></script>", b'<script src="/_ty/p.js"></script><script src=a.js>'),
        (b"", b'<script src="/_ty/p.js"></script>'),
    ],
)
def test_inject_prelude_places_the_script_first(document: bytes, expected: bytes) -> None:
    assert inject_prelude(document, "/_ty/p.js").startswith(expected)


@pytest.mark.parametrize("path", ['/x" onload="y', "relative.js", "/" + "a" * 200, "//evil/x.js"])
def test_inject_prelude_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(ValueError, match="path"):
        inject_prelude(b"<p>", path)


@pytest.mark.parametrize(
    ("markup", "found"),
    [
        (b"<iframe>", True),
        (b"< IFRAME\tsrc=x>", True),
        (b"<object/data=x>", True),
        (b"<embed>", True),
        (b"<fencedframe>", True),
        (b"<objective>", False),
        (b"<p>iframe</p>", False),
        (b"<framework>", False),
    ],
)
def test_contains_frame_markup(markup: bytes, found: bool) -> None:
    assert contains_frame_markup(markup) is found


@pytest.mark.parametrize("name", [n for n in BLOCKED_GLOBALS if n not in {"open", "print"}])
def test_every_blocked_global_named_by_string_is_blocked(name: str) -> None:
    findings = scan_javascript(f'window["{name}"]', "app.js")
    assert any(f.severity is Severity.BLOCK for f in findings), name


@pytest.mark.parametrize("tag", FRAME_TAGS)
def test_every_frame_tag_is_blocked_in_html(tag: str) -> None:
    findings = scan_html(f"<{tag}></{tag}>", "index.html")
    assert any(
        f.code is CheckCode.HTML_EMBEDDED_FRAME and f.severity is Severity.BLOCK for f in findings
    )
