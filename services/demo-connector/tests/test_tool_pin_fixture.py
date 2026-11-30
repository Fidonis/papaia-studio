"""The full-stack suite pins the demo tools from a committed fixture.

``tests/e2e/full-stack/fixtures/demo-tools.json`` holds the wire form of every
tool (name, description, input and output schema): exactly the members the
gateway hashes for its schema pin (ADR-0016). The end-to-end setup registers
the demo connector with these definitions, so a tool change here that is not
reflected in the fixture would turn every full-stack call into
``schema_drift``. This test fails first, with a hint how to refresh it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp import Client

from papaia_studio_demo_connector.config import Settings
from papaia_studio_demo_connector.server import build_server

FIXTURE = Path(__file__).resolve().parents[3] / "tests/e2e/full-stack/fixtures/demo-tools.json"
OPEN = {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open", "PAPAIA_STUDIO_DEMO_DEV_MODE": "true"}
PINNED_MEMBERS = ("name", "description", "inputSchema", "outputSchema")


def _wire(tool: Any) -> dict[str, Any]:
    dumped: dict[str, Any] = tool.model_dump(by_alias=True, mode="json")
    return {member: dumped.get(member) for member in PINNED_MEMBERS}


async def test_full_stack_fixture_matches_the_published_tools() -> None:
    async with Client(build_server(Settings.from_env(OPEN))) as client:
        live = sorted(
            (_wire(t) for t in (await client.list_tools()).tools), key=lambda t: t["name"]
        )
    pinned = sorted(json.loads(FIXTURE.read_text("utf-8")), key=lambda t: t["name"])
    assert pinned == live, (
        "the demo tools changed; refresh tests/e2e/full-stack/fixtures/demo-tools.json "
        "(tests/e2e/README.md, 'Full-stack suite')"
    )
