"""The block templates carry answers of this connector as mock fixtures.

``templates/management-dashboard``, ``wall-display`` and ``voice-app`` read the
demo tools. Their ``fixtures/gateway.json`` holds what the tools return for
the arguments in ``app.screens.json``, so ``papaia-studio dev`` shows the same
figures as an installation with the demo connector. This test fails when tools,
data or arguments change without the fixtures. Refresh them with::

    PAPAIA_STUDIO_REFRESH_FIXTURES=1 uv run --package papaia-studio-demo-connector \
        pytest services/demo-connector/tests/test_template_fixtures.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from papaia_studio_demo_connector.config import Settings
from papaia_studio_demo_connector.server import build_server

TEMPLATES = Path(__file__).resolve().parents[3] / "templates"
OPEN = {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open", "PAPAIA_STUDIO_DEMO_DEV_MODE": "true"}


def _calls(name: str, file: str) -> dict[str, list[dict[str, Any]]]:
    """Arguments per demo tool, as the sources of a screens file name them."""
    screens = json.loads((TEMPLATES / name / file).read_text(encoding="utf-8"))
    calls: dict[str, list[dict[str, Any]]] = {}
    for source in screens["sources"].values():
        if source["kind"] == "tool":
            assert source["connector"] == "demo"
            calls.setdefault(f"demo/{source['tool']}", []).append(source.get("args", {}))
    return calls


def _write(path: Path, fixtures: dict[str, Any]) -> None:
    """One row per line, so that a change stays readable."""

    def lines(value: Any, depth: int) -> str:
        pad = "  " * (depth + 1)
        text = json.dumps(value, ensure_ascii=False)
        if len(text) <= 100 - len(pad) or not isinstance(value, dict | list):  # noqa: PLR2004
            return text
        if isinstance(value, list):
            rows = ",\n".join(pad + lines(v, depth + 1) for v in value)
            return f"[\n{rows}\n{'  ' * depth}]"
        if all(not isinstance(v, dict | list) for v in value.values()):
            return text
        items = ",\n".join(f"{pad}{json.dumps(k)}: {lines(v, depth + 1)}" for k, v in value.items())
        return f"{{\n{items}\n{'  ' * depth}}}"

    path.write_text(lines(fixtures, 0) + "\n", encoding="utf-8")


@pytest.mark.parametrize("name", ["management-dashboard", "voice-app", "wall-display"])
async def test_fixtures_are_the_answers_of_the_demo_tools(name: str) -> None:
    calls = _calls(name, "app.screens.json")
    assert calls == _calls(name, "app.screens.en.json")
    expected: dict[str, Any] = {}
    async with Client(build_server(Settings.from_env(OPEN))) as client:
        for key, arguments in calls.items():
            cases = []
            for args in arguments:
                answer = await client.call_tool(key.removeprefix("demo/"), args)
                result = answer.structured_content
                assert result is not None and result["items"], (key, args)
                # A second page would mean that the app shows sums of a part.
                assert result["next_page_token"] is None, (key, args)
                cases.append({"match": args, "result": result})
            expected[key] = {"cases": cases}
    path = TEMPLATES / name / "fixtures" / "gateway.json"
    fixtures = json.loads(path.read_text(encoding="utf-8"))
    if os.environ.get("PAPAIA_STUDIO_REFRESH_FIXTURES") == "1":
        fixtures["data"] = expected
        _write(path, fixtures)
    assert fixtures["data"] == expected
