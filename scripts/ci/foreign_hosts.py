"""Find resources that a page would load from a foreign host (STU-13-A5, B-10).

Studio serves every font, script, style, image and frame from the stack
itself. This check reads HTML, CSS and JavaScript (source trees, a built
bundle or files exported from an image) and reports each resource that would
be loaded from an absolute (``https://``) or protocol-relative (``//``)
address. Links a person follows (``<a href>``) and XML namespaces are not
loads. Usage::

    python scripts/ci/foreign_hosts.py apps/console/dist services/app-host/src

Exit status: 0 nothing found, 1 findings (one line each), 2 a path is missing.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

__all__ = ["Finding", "main", "scan"]

_FOREIGN: Final = r"(?:[a-z][a-z0-9+.-]*:)?//[^\s\"'<>)]+"
_HTML_SUFFIXES: Final = frozenset({".html", ".htm", ".svg"})
_CSS_SUFFIXES: Final = frozenset({".css"})
_JS_SUFFIXES: Final = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"})
_SKIPPED_DIRS: Final = frozenset({"node_modules", ".git", "test", "tests", "__pycache__"})
_MAX_BYTES: Final = 8 * 1024 * 1024

# Elements whose src/href/srcset/poster/data is fetched by the browser (`<a>` is not).
_HTML_LOAD = re.compile(
    r"<(?:script|link|img|iframe|frame|source|video|audio|track|embed|object|input|image|use)\b"
    r"[^>]*?\s(?:src|href|xlink:href|srcset|poster|data)\s*=\s*(['\"]?)([^'\">]*)\1",
    re.IGNORECASE | re.DOTALL,
)
_CSS_LOAD = re.compile(
    rf"@import\s+(?:url\(\s*)?['\"]?({_FOREIGN})|url\(\s*['\"]?({_FOREIGN})", re.IGNORECASE
)
_JS_LOAD = re.compile(
    rf"(?:\bimport\s*(?:[\w*{{}}\s,]+\s+from\s*)?|\bimport\s*\(\s*|\bimportScripts\s*\(\s*"
    rf"|\.src\s*=\s*)['\"`]({_FOREIGN})",
)
_ABSOLUTE = re.compile(rf"^\s*{_FOREIGN}", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Finding:
    """One resource from a foreign host."""

    path: Path
    reference: str


def _html(text: str) -> Iterable[str]:
    for match in _HTML_LOAD.finditer(text):
        value = match.group(2)
        # srcset: "url 1x, url 2x"
        for candidate in value.split(","):
            reference = candidate.strip().split(" ")[0]
            if _ABSOLUTE.match(reference):
                yield reference
    yield from _css(text)  # inline <style> and style="" attributes


def _css(text: str) -> Iterable[str]:
    for match in _CSS_LOAD.finditer(text):
        yield match.group(1) or match.group(2)


def _js(text: str) -> Iterable[str]:
    for match in _JS_LOAD.finditer(text):
        yield match.group(1)


def _files(roots: Iterable[Path]) -> Iterable[Path]:
    for root in roots:
        candidates = [root] if root.is_file() else sorted(root.rglob("*"))
        for path in candidates:
            if path.is_symlink() or not path.is_file():
                continue
            if _SKIPPED_DIRS.intersection(
                path.relative_to(root).parts[:-1] if root.is_dir() else ()
            ):
                continue
            yield path


def scan(roots: Sequence[Path]) -> list[Finding]:
    """Every resource under ``roots`` that would be loaded from a foreign host."""
    found: list[Finding] = []
    for path in _files(roots):
        suffix = path.suffix.lower()
        if suffix in _HTML_SUFFIXES:
            reader = _html
        elif suffix in _CSS_SUFFIXES:
            reader = _css
        elif suffix in _JS_SUFFIXES:
            reader = _js
        else:
            continue
        if path.stat().st_size > _MAX_BYTES:
            found.append(Finding(path, f"larger than {_MAX_BYTES} bytes, not checked"))
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        found.extend(Finding(path, reference) for reference in reader(text))
    return found


def main(argv: Sequence[str] | None = None) -> int:
    """Command line: paths to check; prints one line per finding."""
    paths = [Path(a) for a in (sys.argv[1:] if argv is None else argv)]
    missing = [p for p in paths if not p.exists()]
    if not paths or missing:
        print(f"usage: foreign_hosts.py PATH...; missing: {', '.join(map(str, missing))}")
        return 2
    found = scan(paths)
    for finding in found:
        print(f"{finding.path}: {finding.reference}")
    if found:
        print(f"{len(found)} resource(s) from a foreign host; serve them from the stack")
        return 1
    print("no resource from a foreign host")
    return 0


if __name__ == "__main__":
    sys.exit(main())
