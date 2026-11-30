"""Every image a document embeds exists, and guides show their own language (C8).

Screenshots moved from ``docs/screenshots/*.png`` to one folder per locale
(``docs/screenshots/en/``, ``docs/screenshots/de/``). A stale link renders as
a broken image on the repository page without anyone noticing, and a German
guide showing English screens defeats the point of translating it. Both are
cheap to check here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from deploy_helpers import DEPLOY_DIR

REPO = DEPLOY_DIR.parent
_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def _documents() -> list[Path]:
    return [REPO / "README.md", *sorted((REPO / "docs").rglob("*.md"))]


def _local_images(document: Path) -> list[str]:
    links = _IMAGE.findall(document.read_text(encoding="utf-8"))
    return [link for link in links if not re.match(r"^[a-z]+:", link)]


@pytest.mark.parametrize("document", _documents(), ids=lambda p: str(p.relative_to(REPO)))
def test_embedded_images_exist(document: Path) -> None:
    """A relative image link resolves to a file in the repository."""
    missing = [
        link
        for link in _local_images(document)
        if not (document.parent / link.split("#", 1)[0]).resolve().is_file()
    ]
    assert missing == [], f"{document.relative_to(REPO)} embeds missing images: {missing}"


def test_screenshots_live_in_locale_folders() -> None:
    """No flat screenshots remain, and German guides embed German screens only."""
    shots = REPO / "docs" / "screenshots"
    assert sorted(p.name for p in shots.glob("*.png")) == []
    for document in sorted((REPO / "docs" / "guides" / "de").glob("*.md")):
        for link in _local_images(document):
            if "screenshots/" in link:
                assert "/screenshots/de/" in link, f"{document.name}: {link}"
