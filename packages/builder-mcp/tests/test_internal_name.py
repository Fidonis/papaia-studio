"""Who issues tokens for the server, as a module reads it before it sends one (ADR-0094).

The workplace asks without a token, follows ``resource_metadata`` of the 401
only on the host it called, and exchanges a person's token only when that
document names the platform's issuer. Chat clients at the Studio URL keep
being sent to Studio's gateway.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

import httpx
import pytest

from papaia_studio_builder_mcp.server import create_app
from papaia_studio_builder_mcp.settings import BuilderSettings

PUBLIC = "https://tools.example.com"
ISSUER = "https://auth.example.com/realms/papaia"
INTERNAL = "http://papaia-studio-builder-mcp:8090"
CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def _client(**extra: str) -> httpx.AsyncClient:
    env = {
        "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC,
        "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "s3cret",
        "PAPAIA_STUDIO_BUILDER_HOST": "0.0.0.0",  # noqa: S104 - as in the container
        **extra,
    }
    app = create_app(BuilderSettings.from_env(env))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))


@pytest.fixture
async def stack() -> AsyncIterator[httpx.AsyncClient]:
    async with _client(PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER=ISSUER) as client:
        yield client


async def _hint(client: httpx.AsyncClient, url: str) -> str:
    refused = await client.post(url, json=CALL)
    assert refused.status_code == 401
    (challenge,) = refused.headers.get_list("www-authenticate")
    found = re.search(r'resource_metadata="([^"]+)"', challenge)
    assert found is not None
    return found.group(1)


async def test_the_service_name_names_the_platform_as_issuer(stack: httpx.AsyncClient) -> None:
    hint = await _hint(stack, f"{INTERNAL}/mcp")
    assert hint.startswith(f"{INTERNAL}/")
    document = (await stack.get(hint)).json()
    assert document["resource"] == f"{INTERNAL}/mcp"
    assert document["authorization_servers"] == [ISSUER]
    root = await stack.get(f"{INTERNAL}/.well-known/oauth-protected-resource")
    assert root.json() == document


async def test_chat_clients_are_still_sent_to_the_gateway(stack: httpx.AsyncClient) -> None:
    hint = await _hint(stack, f"{PUBLIC}/mcp")
    assert hint.startswith(f"{PUBLIC}/")
    document = (await stack.get(hint)).json()
    assert [str(server).rstrip("/") for server in document["authorization_servers"]] == [PUBLIC]


async def test_without_the_issuer_nothing_changes() -> None:
    async with _client() as client:
        assert (await _hint(client, f"{INTERNAL}/mcp")).startswith(f"{PUBLIC}/")


async def test_another_name_is_no_way_in(stack: httpx.AsyncClient) -> None:
    refused = await stack.get(
        "http://rebound.example.net:8090/.well-known/oauth-protected-resource"
    )
    assert refused.status_code == 404
