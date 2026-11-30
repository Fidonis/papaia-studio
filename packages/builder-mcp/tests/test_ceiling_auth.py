"""Data ceiling (ADR-0008), token verification, token exchange and settings."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from mcp.server.auth.provider import AccessToken

from papaia_studio_builder_mcp.auth import (
    CEILING_CLAIM,
    CHANNEL_CLAIM,
    AuthError,
    BuilderIdentity,
    GatewayAuth,
    ceiling_from_claim,
    identity_from_token,
)
from papaia_studio_builder_mcp.ceiling import MAX_READ_BYTES, manifest_or_none, release_file
from papaia_studio_builder_mcp.settings import BuilderSettings, SettingsError
from papaia_studio_cli.configdocs import catalog_from_documents
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import load_manifest

PUBLIC = "https://tools.example.com"
RESOURCE = f"{PUBLIC}/builder/mcp"


@pytest.fixture
def manifest(manifest_text: str) -> Any:
    return load_manifest(manifest_text)


@pytest.fixture
def catalog() -> CatalogView:
    return catalog_from_documents(
        [
            {
                "kind": "Connector",
                "metadata": {"name": "erp"},
                "spec": {
                    "tools": [
                        {"name": "list_orders", "class": "internal"},
                        {"name": "salaries", "class": "employee"},
                    ]
                },
            },
            {"kind": "View", "metadata": {"name": "open"}, "spec": {"class": "public"}},
        ]
    )


# -- ceiling ------------------------------------------------------------------------------
def test_mock_fixture_entries_above_ceiling_are_withheld(
    manifest: Any, catalog: CatalogView, draft_files: dict[str, bytes]
) -> None:
    released = release_file(
        "fixtures/gateway.json",
        draft_files["fixtures/gateway.json"],
        manifest=manifest,
        catalog=catalog,
        ceiling=DataClass.INTERNAL,
    )
    assert released.content is not None
    data = json.loads(released.content)
    assert set(data["data"]) == {"erp/list_orders"}
    assert set(data["store"]) == {"requests"}
    assert "llm" not in data  # the app touches employee data
    assert data["user"]["display_name"] == "Demo User"
    assert set(released.withheld) == {
        "data:erp/salaries",
        "data:hr/unknown",
        "store:staff",
        "llm",
    }


def test_public_ceiling_withholds_internal(manifest: Any, catalog: CatalogView) -> None:
    content = json.dumps(
        {"data": {"erp/list_orders": {"result": 1}}, "views": {"open": {}, "x": {}}}
    )
    released = release_file(
        "fixtures/a.json",
        content.encode(),
        manifest=manifest,
        catalog=catalog,
        ceiling=DataClass.PUBLIC,
    )
    assert released.content is not None
    assert json.loads(released.content) == {"data": {}, "views": {"open": {}}}
    assert set(released.withheld) == {"data:erp/list_orders", "views:x"}


def test_mock_fixture_without_withheld_entries_is_returned_verbatim(catalog: CatalogView) -> None:
    text = '{"views": {"open": {"result": 1}}}'
    released = release_file(
        "fixtures/a.json", text.encode(), manifest=None, catalog=catalog, ceiling=DataClass.INTERNAL
    )
    assert released.content == text
    malformed = '{"data": {"not a tool": {}}, "views": "x"}'
    released = release_file(
        "fixtures/b.json",
        malformed.encode(),
        manifest=None,
        catalog=catalog,
        ceiling=DataClass.INTERNAL,
    )
    assert released.withheld == ("data:not a tool",)


def test_generic_fixtures_follow_app_class(
    manifest: Any, catalog: CatalogView, manifest_text: str
) -> None:
    csv = b"amount,total\n1,2\n"
    above = release_file(
        "fixtures/values.csv", csv, manifest=manifest, catalog=catalog, ceiling=DataClass.INTERNAL
    )
    assert above.content is None
    assert above.reason == "above_ceiling"
    no_manifest = release_file(
        "tests/x.json", b"[1, 2]", manifest=None, catalog=catalog, ceiling=DataClass.INTERNAL
    )
    assert no_manifest.reason == "above_ceiling"
    low = load_manifest(manifest_text.replace("class: employee", "class: internal"))
    ok = release_file(
        "fixtures/values.csv", csv, manifest=low, catalog=catalog, ceiling=DataClass.INTERNAL
    )
    assert ok.content == csv.decode()
    invalid_json = release_file(
        "fixtures/x.json", b"{not json", manifest=low, catalog=catalog, ceiling=DataClass.INTERNAL
    )
    assert invalid_json.content == "{not json"


def test_personal_data_and_secrets_are_withheld(manifest: Any, catalog: CatalogView) -> None:
    personal = release_file(
        "fixtures/people.csv",
        b"name,mail\nAnna,anna.schmidt@kunde.zz\n",
        manifest=manifest,
        catalog=catalog,
        ceiling=DataClass.INTERNAL,
    )
    assert personal.content is None
    assert personal.reason == "personal_data"
    assert personal.findings[0]["line"] == 2
    assert "anna" not in json.dumps(personal.to_dict())
    secret = release_file(
        "app.js",
        b'const key = "AKIAIOSFODNN7EXAMPLE";\n',
        manifest=manifest,
        catalog=catalog,
        ceiling=DataClass.INTERNAL,
    )
    assert secret.content is None
    assert secret.reason == "secret"
    assert "AKIA" not in json.dumps(secret.to_dict())


def test_code_binary_and_large_files(manifest: Any, catalog: CatalogView) -> None:
    kwargs: dict[str, Any] = {
        "manifest": manifest,
        "catalog": catalog,
        "ceiling": DataClass.INTERNAL,
    }
    assert release_file("app.js", b"let a = 1;\n", **kwargs).content == "let a = 1;\n"
    assert release_file("logo.png", b"\x89PNG\x00\x00", **kwargs).reason == "binary"
    assert release_file("x.txt", b"\xff\xfe", **kwargs).reason == "binary"
    assert release_file("big.js", b"a" * (MAX_READ_BYTES + 1), **kwargs).reason == "too_large"


def test_manifest_or_none(draft_files: dict[str, bytes]) -> None:
    assert manifest_or_none(draft_files) is not None
    assert manifest_or_none({}) is None
    assert manifest_or_none({"papaia-studio.yaml": b"kind: App\n"}) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("internal", DataClass.INTERNAL),
        ("PUBLIC ", DataClass.PUBLIC),
        ("confidential", DataClass.INTERNAL),
        ("professional_secret", DataClass.INTERNAL),
        ("bogus", DataClass.PUBLIC),
        (None, DataClass.PUBLIC),
        (3, DataClass.PUBLIC),
    ],
)
def test_ceiling_never_exceeds_internal(value: Any, expected: DataClass) -> None:
    assert ceiling_from_claim(value) is expected


def test_identity_from_token() -> None:
    assert identity_from_token(None) is None
    bare = AccessToken(token="t", client_id="c", scopes=[])
    assert identity_from_token(bare) is None
    token = AccessToken(
        token="t", client_id="c", scopes=[], subject="s", claims={CEILING_CLAIM: "public"}
    )
    assert identity_from_token(token) == BuilderIdentity("s", "c", DataClass.PUBLIC, "t")


# -- settings -------------------------------------------------------------------------------
ENV = {"PAPAIA_STUDIO_PUBLIC_URL": PUBLIC, "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "s3cret"}


def test_settings_defaults() -> None:
    settings = BuilderSettings.from_env(ENV)
    assert settings.resource_url == RESOURCE
    assert settings.api_url == PUBLIC
    assert settings.client_id == "papaia-studio-builder-mcp"
    assert (settings.host, settings.port) == ("127.0.0.1", 8090)


def test_settings_secret_file(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("from-file\n", "utf-8")
    env = {
        "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC,
        "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET_FILE": str(secret),
    }
    assert BuilderSettings.from_env(env).client_secret == "from-file"
    env["PAPAIA_STUDIO_BUILDER_CLIENT_SECRET_FILE"] = str(tmp_path / "missing")
    with pytest.raises(SettingsError, match="cannot be read"):
        BuilderSettings.from_env(env)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "PAPAIA_STUDIO_PUBLIC_URL is required"),
        ({"PAPAIA_STUDIO_PUBLIC_URL": PUBLIC}, "CLIENT_SECRET"),
        (ENV | {"PAPAIA_STUDIO_PUBLIC_URL": "http://tools.example.com"}, "https"),
        (ENV | {"PAPAIA_STUDIO_BUILDER_PORT": "99999"}, "PORT"),
        (ENV | {"PAPAIA_STUDIO_BUILDER_PORT": "abc"}, "PORT"),
    ],
)
def test_settings_fail_closed(env: dict[str, str], message: str) -> None:
    with pytest.raises(SettingsError, match=message):
        BuilderSettings.from_env(env)


def test_settings_read_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    assert BuilderSettings.from_env().public_url == PUBLIC


# -- gateway auth ------------------------------------------------------------------------------
METADATA = {
    "issuer": PUBLIC,
    "token_endpoint": f"{PUBLIC}/gw/oauth/token",
    "introspection_endpoint": f"{PUBLIC}/gw/oauth/introspect",
}
ACTIVE = {
    "active": True,
    "sub": "user-1",
    "client_id": "chat-client",
    "aud": [RESOURCE, "other"],
    "exp": 2_000,
    "iss": PUBLIC,
    "scope": "builder",
    CEILING_CLAIM: "internal",
    CHANNEL_CLAIM: "builder",
}


@pytest.fixture
def gateway(http: httpx.AsyncClient) -> GatewayAuth:
    return GatewayAuth(BuilderSettings.from_env(ENV), http, clock=lambda: 1_000.0)


@respx.mock
async def test_verify_token_accepts_registered_client(gateway: GatewayAuth) -> None:
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    route = respx.post(METADATA["introspection_endpoint"]).respond(json=ACTIVE)
    token = await gateway.verify_token("incoming")
    assert token is not None
    assert token.subject == "user-1"
    assert token.resource == RESOURCE
    assert token.scopes == ["builder"]
    request = route.calls[0].request
    assert request.headers["Authorization"].startswith("Basic ")
    assert b"token=incoming" in request.content
    identity = identity_from_token(token)
    assert identity is not None
    assert identity.ceiling is DataClass.INTERNAL


@respx.mock
@pytest.mark.parametrize(
    "change",
    [
        {"active": False},
        {"exp": 999},
        {"exp": True},
        {"exp": None},
        {"aud": "https://elsewhere.example.com/mcp"},
        {"aud": None},
        {"iss": "https://evil.example.net"},
        {"client_id": ""},
        {"sub": None},
        {CEILING_CLAIM: None, "drop": CEILING_CLAIM},
        {CHANNEL_CLAIM: "cli"},
        {CHANNEL_CLAIM: "browser"},
        {CHANNEL_CLAIM: None, "drop": CHANNEL_CLAIM},
    ],
)
async def test_verify_token_rejects(gateway: GatewayAuth, change: dict[str, Any]) -> None:
    data = ACTIVE | change
    if "drop" in change:
        data = {k: v for k, v in data.items() if k not in {change["drop"], "drop"}}
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    respx.post(METADATA["introspection_endpoint"]).respond(json=data)
    assert await gateway.verify_token("incoming") is None


@respx.mock
@pytest.mark.parametrize(
    "response",
    [httpx.Response(401, json={}), httpx.Response(200, text="<html>"), httpx.ConnectError("x")],
)
async def test_introspection_failures_reject(gateway: GatewayAuth, response: Any) -> None:
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    route = respx.post(METADATA["introspection_endpoint"])
    if isinstance(response, Exception):
        route.mock(side_effect=response)
    else:
        route.mock(return_value=response)
    assert await gateway.verify_token("incoming") is None


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json=[1]),
        httpx.Response(200, json={"issuer": PUBLIC}),
        httpx.Response(200, json=METADATA | {"token_endpoint": "https://evil.example.net/t"}),
        httpx.Response(200, text="not json"),
    ],
)
async def test_discovery_failures_raise(gateway: GatewayAuth, response: httpx.Response) -> None:
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").mock(return_value=response)
    with pytest.raises(AuthError):
        await gateway.verify_token("incoming")


@respx.mock
async def test_token_exchange_and_cache(gateway: GatewayAuth) -> None:
    discovery = respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    exchange = respx.post(METADATA["token_endpoint"]).respond(
        json={"access_token": "api-1", "token_type": "Bearer", "expires_in": 300}
    )
    identity = BuilderIdentity("user-1", "chat-client", DataClass.INTERNAL, "incoming")
    assert await gateway.api_token(identity) == "api-1"
    assert await gateway.api_token(identity) == "api-1"
    assert exchange.call_count == 1
    assert discovery.call_count == 1
    body = exchange.calls[0].request.content.decode()
    assert "grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Atoken-exchange" in body
    assert "audience=papaia-studio-api" in body
    assert "subject_token=incoming" in body
    other = BuilderIdentity("user-2", "chat-client", DataClass.INTERNAL, "other")
    assert await gateway.api_token(other) == "api-1"
    assert exchange.call_count == 2


@respx.mock
async def test_token_exchange_cache_is_bounded(
    gateway: GatewayAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("papaia_studio_builder_mcp.auth._CACHE_SIZE", 2)
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    respx.post(METADATA["token_endpoint"]).respond(json={"access_token": "a"})
    for index in range(4):
        await gateway.api_token(BuilderIdentity("u", "c", DataClass.PUBLIC, f"t{index}"))
    assert len(gateway._cache) == 2


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, json={}),
        httpx.ConnectError("x"),
    ],
)
async def test_token_exchange_failures(gateway: GatewayAuth, response: Any) -> None:
    respx.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)
    route = respx.post(METADATA["token_endpoint"])
    if isinstance(response, Exception):
        route.mock(side_effect=response)
    else:
        route.mock(return_value=response)
    with pytest.raises(AuthError):
        await gateway.api_token(BuilderIdentity("u", "c", DataClass.PUBLIC, "t"))


def test_kritis_refuses_plain_http_urls() -> None:
    from papaia_studio_builder_mcp.hardening import security_findings  # noqa: PLC0415

    assert security_findings(BuilderSettings.from_env(ENV)) == []
    weak = BuilderSettings.from_env(ENV | {"PAPAIA_STUDIO_API_URL": "http://localhost:8080"})
    assert [f.setting for f in security_findings(weak)] == ["PAPAIA_STUDIO_API_URL"]
