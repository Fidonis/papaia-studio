"""The hostile apps of the browser exfiltration suite never get past the checks.

``tests/e2e/exfil`` proves at runtime that these apps cannot send data out
even when they are served. This test proves the first line of defence: the
static check pipeline refuses every one of them before release, while the
honest fixture passes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from papaia_studio_core.checks.findings import Severity
from papaia_studio_core.checks.patterns import scan_html, scan_javascript

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "e2e" / "exfil" / "fixtures"
PLACEHOLDERS = {
    "__ATTACKER_ORIGIN__": "http://localhost:4732",
    "__ATTACKER_TCP_PORT__": "4733",
    "__ATTACKER_UDP_PORT__": "4734",
    "__APP_HOST_ORIGIN__": "http://127.0.0.1:4731",
    "__SHELL_ORIGIN__": "http://localhost:4730",
    "__ALLOWED_LINK_HOST__": "docs.example.com",
}
HOSTILE = [
    "net-js",
    "webrtc",
    "realm",
    "markup",
    "navigate",
    "frame-markup",
    "bridge-abuse",
    "escape",
]

pytestmark = pytest.mark.skipif(not FIXTURES.is_dir(), reason="e2e fixtures not present")


def _blocking_codes(name: str) -> set[str]:
    codes: set[str] = set()
    # The shared probe kit is left out on purpose: it names the attacker
    # origin, which would make every fixture fail for the same reason.
    for path in sorted((FIXTURES / name).iterdir()):
        text = path.read_text(encoding="utf-8")
        for placeholder, value in PLACEHOLDERS.items():
            text = text.replace(placeholder, value)
        scan = scan_javascript if path.suffix == ".js" else scan_html
        codes |= {f.code.value for f in scan(text, path.name) if f.severity is Severity.BLOCK}
    return codes


@pytest.mark.parametrize("name", HOSTILE)
def test_hostile_fixture_is_blocked(name: str) -> None:
    assert _blocking_codes(name), f"{name} would pass the static checks"


def test_honest_fixture_passes() -> None:
    assert _blocking_codes("honest") == set()
