"""Markup rules every starter template keeps (B11).

The runner sets the document language from the person's locale, so the
``<title>`` is translated like the heading (``data-i18n``); landmarks and
scrollable regions each carry their own name (axe ``landmark-unique``).
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PAGES = sorted(
    p for p in (REPO / "templates").glob("*/index.html") if p.parent.name != "vendor-libs"
)


def test_templates_are_found() -> None:
    assert len(PAGES) >= 8


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.parent.name)
def test_title_follows_the_interface_language(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    if 'lang="de"' in html[:200]:
        return  # German-only page (block app shell)
    assert re.search(r"<title data-i18n=\"[\w.-]+\">", html), page


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.parent.name)
def test_landmarks_and_regions_have_unique_names(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    named = re.findall(r"<(?:section|nav|aside|div)\b[^>]*?aria-labelledby=\"([^\"]+)\"", html)
    repeated = [name for name, count in Counter(named).items() if count > 1]
    assert repeated == [], f"{page}: {repeated}"


def test_the_rule_catches_a_shared_name() -> None:
    html = '<section aria-labelledby="h"></section><div role="region" aria-labelledby="h"></div>'
    named = re.findall(r"<(?:section|nav|aside|div)\b[^>]*?aria-labelledby=\"([^\"]+)\"", html)
    assert Counter(named)["h"] == 2
