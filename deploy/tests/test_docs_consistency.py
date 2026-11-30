"""Operator documents agree with the add-on about who issues connector tokens (B-ISS).

The installation guide of release 0.1 told operators that the papaia MCP
servers must accept the gateway as token issuer, while the add-on registers
them with ``token_exchange`` and the servers validate the papaia Keycloak.
An operator following the guide would have reconfigured working servers and
broken them. Both documents must now say the same thing.
"""

from __future__ import annotations

import re

from deploy_helpers import ADDON_DIR, DEPLOY_DIR

INSTALLATION = DEPLOY_DIR.parent / "docs" / "operations" / "installation.md"
ADDON_README = ADDON_DIR / "README.md"
FRAGMENT = "accept the gateway as token issuer"


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    following = re.search(r"^## ", text[start + len(heading) :], re.MULTILINE)
    end = start + len(heading) + following.start() if following else len(text)
    return text[start:end]


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def test_installation_addon_section_names_token_exchange() -> None:
    section = _section(INSTALLATION.read_text(encoding="utf-8"), "## papAIa add-on")
    assert "token_exchange" in section
    assert "papaia Keycloak" in section
    for paragraph in _paragraphs(section):
        if FRAGMENT in " ".join(paragraph.split()):
            assert "gateway_sts" in paragraph, "the gateway issuer applies to gateway_sts only"


def test_addon_readme_agrees() -> None:
    text = " ".join(ADDON_README.read_text(encoding="utf-8").split())
    assert "token_exchange" in text
    for paragraph in _paragraphs(ADDON_README.read_text(encoding="utf-8")):
        flat = " ".join(paragraph.split())
        if "gateway as token issuer" in flat:
            assert "gateway_sts" in flat, "the gateway issuer applies to gateway_sts only"
    # The OIDC wiki MCP server is connectable through token exchange (M3).
    assert "`wiki-mcp`" in text
