"""``get_build_rules`` (S3): the prompt pack, without sign-in-dependent data."""

from __future__ import annotations

import json

import pytest

from papaia_studio_builder_mcp.server import build_server
from papaia_studio_builder_mcp.service import BuilderService
from papaia_studio_core.promptpack import prompt_pack


@pytest.mark.parametrize("locale", ["en", "de"])
async def test_build_rules_match_the_prompt_pack(service: BuilderService, locale: str) -> None:
    server = build_server(service, token_verifier=None, auth=None)
    result = await server.call_tool("get_build_rules", {"locale": locale})
    payload = json.loads(result.content[0].text)  # type: ignore[union-attr]
    assert payload == prompt_pack(locale)
    assert payload["locale"] == locale
    assert "chart.js" in {lib["name"] for lib in payload["libraries"]}


async def test_build_rules_default_and_annotations(service: BuilderService) -> None:
    server = build_server(service, token_verifier=None, auth=None)
    tools = {tool.name: tool for tool in await server.list_tools()}
    annotations = tools["get_build_rules"].annotations
    assert annotations is not None and annotations.read_only_hint is True
    result = await server.call_tool("get_build_rules", {})
    assert json.loads(result.content[0].text)["locale"] == "en"  # type: ignore[union-attr]
