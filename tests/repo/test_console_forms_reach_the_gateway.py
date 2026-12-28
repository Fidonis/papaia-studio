"""The console's web server passes the frame's forms on and refuses every other write (ADR-0084)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NGINX = REPO / "apps" / "console" / "nginx" / "nginx.conf"


def _refused(method: str, path: str) -> bool:
    """What the map ``$papaia_studio_refuse`` answers: exact entries first, then patterns."""
    text = NGINX.read_text(encoding="utf-8")
    found = re.search(r"\$papaia_studio_refuse \{(.*?)\n    \}", text, re.DOTALL)
    assert found is not None
    entries = re.findall(r'^\s*"([^"]+)" (\d);', found[1], re.MULTILINE)
    key = f"{method} {path}"
    exact: list[str] = [value for name, value in entries if name == key]
    patterns: list[str] = [
        value for name, value in entries if name.startswith("~") and re.search(name[1:], key)
    ]
    return (exact + patterns + ["1"])[0] == "1"


@pytest.mark.parametrize(
    "path", ["/auth/logout", "/_kit/sidebar", "/_kit/appearance", "/_kit/language"]
)
def test_the_forms_of_the_frame_reach_the_gateway(path: str) -> None:
    assert not _refused("POST", path)
    assert _refused("PUT", path)


@pytest.mark.parametrize("path", ["/", "/apps", "/_kit/theme.css", "/_kit/sidebar/x", "/assets/a"])
def test_other_paths_are_read_only(path: str) -> None:
    assert _refused("POST", path)
    assert not _refused("GET", path)
