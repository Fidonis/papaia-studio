"""Proxy, well-known endpoints, lifecycle, wiring and connector auth modes."""

from __future__ import annotations

import asyncio
import base64
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import uvicorn
from gateway_testkit import (
    MCP_URL,
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    Harness,
    all_scopes,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of
from psycopg import sql

import papaia_studio_gateway.__main__ as entry
from papaia_studio_core.manifest import StoreTable
from papaia_studio_core.qualification import EvidenceSource, QualificationLevel
from papaia_studio_core.serving import drain_state
from papaia_studio_gateway.app import create_app
from papaia_studio_gateway.bootstrap import build_gateway, claim_mapping
from papaia_studio_gateway.claims import ClaimMapping, ClaimMappingError, Identity, map_claims
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.controlplane import ViewConfig
from papaia_studio_gateway.store import (
    StoreParamError,
    compile_order,
    compile_where,
    decode_page_token,
    encode_page_token,
    page_after,
    schema_name,
)
from papaia_studio_gateway.views import ViewError, ViewParamError, validate_view_params
from papaia_studio_gateway.web import CSRF_HEADER

KEY = base64.b64encode(bytes(range(32))).decode()
CONSOLE_MANIFEST = Path(__file__).parent / "fixtures" / "console-manifest.json"
CONSOLE_ROUTES = Path(__file__).parent / "fixtures" / "console-routes.json"
CP = "http://cp.test"


def _env(**extra: str) -> dict[str, str]:
    return {
        "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY,
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": CP,
        "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY,
        "PAPAIA_STUDIO_INTERNAL_SECRET": "internal",
        # The console build's manifest the image carries (ADR-0084).
        "PAPAIA_STUDIO_CONSOLE_MANIFEST": str(CONSOLE_MANIFEST),
        "PAPAIA_STUDIO_CONSOLE_ROUTES": str(CONSOLE_ROUTES),
        **extra,
    }


# ---------------------------------------------------------------------------
# Control-plane API proxy
# ---------------------------------------------------------------------------


async def test_proxy_forwards_with_principal_assertion_and_filters_headers(
    harness: Harness,
) -> None:
    unauthenticated = await harness.client.get("/api/v1/apps")
    assert unauthenticated.status_code == 401
    await harness.login()
    response = await harness.client.get(
        "/api/v1/apps",
        params={"q": "x"},
        headers={"X-Papaia-Studio-Principal": "forged", "Cookie-Extra": "y", "Accept": "*/*"},
    )
    assert response.status_code == 201
    assert response.headers["location"] == "/api/v1/apps/1"
    assert "set-cookie" not in response.headers
    assert "x-internal" not in response.headers
    upstream = harness.control_plane.proxied[-1]
    assertion = upstream.headers["x-papaia-studio-principal"]
    assert assertion != "forged"
    claims = harness.tokens.verify(assertion, audience="control-plane")
    assert claims["sub"] == "u-alice" and claims["name"] == "Alice Example"
    assert "cookie" not in upstream.headers
    assert upstream.url.params["q"] == "x"


async def test_proxy_requires_csrf_for_writes(harness: Harness) -> None:
    await harness.login()
    refused = await harness.client.post("/api/v1/apps", json={})
    assert refused.status_code == 403
    wrong = await harness.client.put(
        "/api/v1/apps/x/owners", json={}, headers={CSRF_HEADER: "forged", "Origin": PUBLIC_URL}
    )
    assert wrong.status_code == 403
    cross_site = await harness.client.delete(
        "/api/v1/apps/x",
        headers={CSRF_HEADER: harness.csrf, "Origin": "https://evil.example"},
    )
    assert cross_site.status_code == 403
    # None of the refused writes reached the control plane.
    assert harness.control_plane.proxied == []
    assert len(harness.sink.events("csrf_failure")) == 3
    allowed = await harness.client.post(
        "/api/v1/apps", json={"a": 1}, headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
    )
    assert allowed.status_code == 201
    assert harness.control_plane.proxied[-1].content == b'{"a":1}'


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/%2e%2e/%2e%2e/internal/v1/policy-bundle?tenant=other",
        "/api/v1/..%2F..%2Finternal/v1/policy-bundle",
        "/api/v1/apps/%2e%2e/%2e%2e/%2e%2e/internal/v1/killswitch",
        "/api/v1/apps/.%2e/x",
        "/api/v1/apps%5C..%5C..%5Cinternal",
        "/api/v1/apps//x",
        "/api/v1/apps/%252e%252e/x",
        "/api/v1/apps/%00",
    ],
)
async def test_proxy_refuses_path_traversal(harness: Harness, path: str) -> None:
    """Encoded dot segments must never leave /api/v1 (regression: /internal/v1 reachable)."""
    await harness.login()
    before = len(harness.control_plane.seen_paths)
    response = await harness.client.get(path)
    assert response.status_code == 404
    # Nothing reached the control plane at all, internal routes included.
    assert harness.control_plane.seen_paths[before:] == []
    assert harness.control_plane.proxied == []
    assert harness.sink.events("proxy_path_rejected")


async def test_proxy_reencodes_segments_and_keeps_custom_methods(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.get("/api/v1/apps/a%20b/releases/r1:promote")
    assert response.status_code == 201
    upstream = harness.control_plane.proxied[-1]
    assert upstream.url.raw_path.split(b"?")[0] == b"/api/v1/apps/a%20b/releases/r1:promote"


async def test_proxy_uses_the_api_client_not_the_internal_one(harness: Harness) -> None:
    """In mTLS mode the internal client carries the gateway certificate."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={})

    harness.gateway.api_http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://cp.internal"
    )
    await harness.login()
    assert (await harness.client.get("/api/v1/apps")).status_code == 200
    assert seen == ["/api/v1/apps"]
    assert harness.control_plane.proxied == []
    await harness.gateway.api_http.aclose()


async def test_request_id_is_issued_and_forwarded(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.get(
        "/api/v1/apps", headers={"X-Request-Id": "chosen-by-client"}
    )
    issued = response.headers["x-request-id"]
    assert issued != "chosen-by-client"
    assert harness.control_plane.proxied[-1].headers["x-request-id"] == issued


async def test_usage_is_reported_per_tenant_and_day(harness: Harness) -> None:
    app_uuid = "6f1c2a3e-0000-4000-8000-000000000001"
    harness.control_plane.add_release(release_doc(app_id=app_uuid))
    await harness.gateway.state.poll_once()
    await harness.login()
    assert (await harness.rpc("app.info", app_id=app_uuid)).json()["ok"] is True
    assert (await harness.rpc("app.info", app_id=app_uuid)).json()["ok"] is True
    await harness.login(default_identity(sub="u-bob"))
    assert (await harness.rpc("app.info", app_id=app_uuid)).json()["ok"] is True
    assert harness.gateway.usage is not None
    sent = await harness.gateway.usage.report(harness.gateway.control_plane)
    assert sent == 1
    tenant, body = harness.control_plane.usage_reports[-1]
    assert tenant == TENANT
    (entry,) = body["entries"]
    assert entry["app_id"] == app_uuid
    assert (entry["calls"], entry["distinct_users"]) == (3, 2)
    # Usage days are UTC days (the tracker's clock); a local date differs around midnight.
    assert entry["day"] == datetime.now(UTC).date().isoformat()


async def test_usage_report_failure_does_not_raise(harness: Harness) -> None:
    await harness.login()
    harness.control_plane.add_release(release_doc(app_id="6f1c2a3e-0000-4000-8000-000000000002"))
    await harness.gateway.state.poll_once()
    await harness.rpc("app.info", app_id="6f1c2a3e-0000-4000-8000-000000000002")
    harness.control_plane.fail = True
    assert harness.gateway.usage is not None
    assert await harness.gateway.usage.report(harness.gateway.control_plane) == 0


async def test_proxy_drops_offsite_location(harness: Harness) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "//evil.example/x"})

    harness.gateway.control_plane_http._transport = httpx.MockTransport(handler)  # noqa: SLF001
    await harness.login()
    response = await harness.client.get("/api/v1/apps")
    assert "location" not in response.headers


async def test_proxy_keeps_the_upstream_content_security_policy(harness: Harness) -> None:
    policy = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"<svg/>",
            headers={"Content-Type": "image/svg+xml", "Content-Security-Policy": policy},
        )

    harness.gateway.control_plane_http._transport = httpx.MockTransport(handler)  # noqa: SLF001
    await harness.login()
    response = await harness.client.get("/api/v1/branding/logo")
    assert response.headers["content-security-policy"] == policy
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-type"] == "image/svg+xml"


async def test_jwks_health_and_readiness(harness: Harness) -> None:
    jwks = (await harness.client.get("/.well-known/jwks.json")).json()
    assert jwks["keys"][0]["kty"] == "EC" and jwks["keys"][0]["crv"] == "P-256"
    assert "d" not in jwks["keys"][0]
    assert (await harness.client.get("/healthz")).json() == {"status": "ok"}
    assert (await harness.client.get("/readyz")).status_code == 200
    # A stop signal drains: not ready, while the process still serves (ADR-0067).
    drain_state().begin()
    try:
        draining = await harness.client.get("/readyz")
        assert (draining.status_code, draining.text) == (503, "draining")
        assert (await harness.client.get("/healthz")).status_code == 200
    finally:
        drain_state().reset()
    harness.control_plane.fail = True
    harness.gateway.state._last_ok = -1e9  # noqa: SLF001
    assert (await harness.client.get("/readyz")).status_code == 503
    openapi = (await harness.client.get("/gw/v1/openapi.json")).json()
    assert "/gw/v1/rpc" in openapi["paths"]
    assert (await harness.client.get("/docs")).status_code == 404


async def test_lifespan_runs_poller_and_closes(harness: Harness) -> None:
    harness.gateway.start_background = True
    app = create_app(harness.gateway)
    calls = harness.control_plane.version_calls
    async with harness.gateway.lifespan(app):
        await asyncio.sleep(0.15)
    assert harness.control_plane.version_calls > calls


# ---------------------------------------------------------------------------
# Connector auth modes
# ---------------------------------------------------------------------------


def _with_connector(harness: Harness, connector: dict[str, Any]) -> None:
    harness.control_plane.bundle["connectors"].append(connector)
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "tool", "connector": connector["id"], "tools": ["search_documents"]}
    )
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["manifest"] = manifest
    release["approved_scopes"] = all_scopes(manifest)
    assert harness.mcp is not None
    release["tool_pins"][f"{connector['id']}/search_documents"] = harness.mcp.pins[
        "search_documents"
    ]


async def test_legacy_passthrough_forwards_idp_token(harness: Harness) -> None:
    _with_connector(
        harness,
        {
            "id": "legacy",
            "url": MCP_URL,
            "auth_mode": "legacy_passthrough",
            "tools": [{"name": "search_documents", "data_class": "internal"}],
        },
    )
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "legacy", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["ok"] is True
    assert harness.mcp is not None
    assert harness.mcp.seen_headers[-1]["authorization"] == f"Bearer {harness.idp_token}"


async def test_service_view_connector_is_never_called_for_tools(harness: Harness) -> None:
    """``service_view`` is for curated views only: a tool call gets no service identity."""
    _with_connector(
        harness,
        {
            "id": "svc",
            "url": MCP_URL,
            "auth_mode": "service_view",
            "tools": [{"name": "search_documents", "data_class": "internal"}],
        },
    )
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "svc", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["ok"] is False
    assert response.json()["error"]["code"] == "unavailable"
    # Nothing left the gateway: no MCP request, no token for the connector.
    assert harness.mcp is not None and not harness.mcp.seen_headers
    assert harness.idp_token not in response.text


SERVICE_SECRET = "svc-credential-0123456789"  # noqa: S105 - test value


@respx.mock
async def test_view_service_credential_never_reaches_the_app_or_the_logs(
    control_plane: Any, mcp_fixture: Any
) -> None:
    """The data source's credential goes to the backend and nowhere else (SR-02)."""
    control_plane.bundle["data_sources"][0]["credential_ref"] = "env:PAPAIA_STUDIO_SECRET_HR_API"
    h = build_harness(
        control_plane,
        mcp=mcp_fixture,
        environ={"PAPAIA_STUDIO_SECRET_HR_API": SERVICE_SECRET},
    )
    await h.gateway.state.poll_once()
    ok = respx.get("https://hr.example.com/api/orders").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "region": "north"}])
    )
    await h.login()
    answers = [
        await h.rpc("app.info"),
        await h.rpc("data.view", {"view": "open-orders", "params": {}}),
    ]
    assert answers[1].json()["ok"] is True, answers[1].json()
    assert ok.calls.last.request.headers["authorization"] == f"Bearer {SERVICE_SECRET}"
    # A backend that echoes the request back must not leak it either.
    ok.mock(return_value=httpx.Response(500, text=f"upstream rejected Bearer {SERVICE_SECRET}"))
    answers.append(await h.rpc("data.view", {"view": "open-orders", "params": {}}))
    assert answers[-1].json()["ok"] is False
    for answer in answers:
        assert SERVICE_SECRET not in answer.text
    for stream, record in h.sink.records:
        assert SERVICE_SECRET not in repr(record), stream
    await h.client.aclose()


async def test_legacy_passthrough_refused_for_personal_data(harness: Harness) -> None:
    _with_connector(
        harness,
        {
            "id": "legacy",
            "url": MCP_URL,
            "auth_mode": "legacy_passthrough",
            "tools": [{"name": "search_documents", "data_class": "personal"}],
        },
    )
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "legacy", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["ok"] is False
    assert harness.mcp is not None and not harness.mcp.seen_headers


async def test_token_exchange_connector_uses_exchanged_token(harness: Harness) -> None:
    _with_connector(
        harness,
        {
            "id": "xchg",
            "url": MCP_URL,
            "auth_mode": "token_exchange",
            "tools": [{"name": "search_documents", "data_class": "internal"}],
            "token_exchange": {
                "kind": "rfc8693",
                "token_endpoint": "https://idp.example.com/token",
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
                "audience": "mcp-docs",
            },
        },
    )
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await harness.login()
    async with respx.mock(assert_all_called=True) as router:
        router.post("https://idp.example.com/token").mock(side_effect=IssuerDouble())
        for _ in range(2):
            response = await harness.rpc(
                "data.call",
                {"connector": "xchg", "tool": "search_documents", "args": {"query": "q"}},
            )
            assert response.json()["ok"] is True
        assert router.calls.call_count == 1  # cached per session
    assert harness.mcp is not None
    bearer = harness.mcp.seen_headers[-1]["authorization"].removeprefix("Bearer ")
    assert claims_of(bearer)["aud"] == "mcp-docs" and bearer != harness.idp_token


async def test_unreachable_connector_is_unavailable(harness: Harness) -> None:
    harness.control_plane.bundle["connectors"][0]["url"] = "http://unreachable.invalid/mcp"
    assert harness.mcp is not None
    harness.gateway.rpc._mcp = type(harness.gateway.rpc._mcp)()  # noqa: SLF001 - real transport
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["error"]["code"] == "unavailable"


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


async def test_build_gateway_without_database(tmp_path: Any) -> None:
    settings = load_settings(
        _env(
            PAPAIA_STUDIO_STS_KEYS_DIR=str(tmp_path),
            PAPAIA_STUDIO_ENTRA_GROUP_OVERAGE="true",
            PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT="http://otel.test:4318",
            PAPAIA_STUDIO_CLAIM_QUALIFICATION="group:^ty-q(\\d)$",
        )
    )
    gateway = await build_gateway(settings)
    try:
        assert gateway.graph is not None
        assert gateway.otlp is not None
        assert gateway.egress is not None
        assert gateway.config.suite is False  # standalone unless the stack says so
        assert list(tmp_path.glob("*.pem"))
        app = create_app(gateway)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=PUBLIC_URL
        ) as client:
            assert (await client.get("/healthz")).status_code == 200
    finally:
        for closer in gateway.closers:
            await closer()


async def test_build_gateway_in_the_papaia_stack(tmp_path: Any) -> None:
    """``PAPAIA_STUDIO_MODE=suite`` reaches the request path (PLT-64-A1)."""
    settings = load_settings(
        _env(PAPAIA_STUDIO_STS_KEYS_DIR=str(tmp_path), PAPAIA_STUDIO_MODE="suite")
    )
    assert settings.mode == "suite"
    gateway = await build_gateway(settings)
    try:
        assert gateway.config.suite is True
    finally:
        for closer in gateway.closers:
            await closer()
    with pytest.raises(ConfigError):
        load_settings(_env(PAPAIA_STUDIO_MODE="stack"))


async def test_build_gateway_with_database_and_redis(postgres_dsn: str, redis_url: str) -> None:
    settings = load_settings(
        _env(PAPAIA_STUDIO_DATABASE_URL=postgres_dsn, PAPAIA_STUDIO_REDIS_URL=redis_url)
    )
    gateway = await build_gateway(settings)
    try:
        assert gateway.store is not None and gateway.pool is not None
    finally:
        for closer in gateway.closers:
            await closer()


def test_main_reports_configuration_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(os, "environ", {})
    assert entry.main() == 2
    assert "invalid configuration" in capsys.readouterr().err


def test_main_serves(monkeypatch: pytest.MonkeyPatch) -> None:
    served: list[Any] = []

    async def fake_serve(self: Any) -> None:
        served.append(self.config)

    monkeypatch.setattr(os, "environ", _env(PAPAIA_STUDIO_LISTEN_PORT="9999"))
    monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
    assert entry.main() == 0
    assert served[0].port == 9999 and served[0].server_header is False


def test_claim_mapping_from_settings() -> None:
    settings = load_settings(
        _env(
            PAPAIA_STUDIO_CLAIM_ATTRIBUTES="cost_center,site",
            PAPAIA_STUDIO_CLAIM_ROLES="realm_access.roles",
        )
    )
    mapping = claim_mapping(settings)
    assert mapping.attributes == ("cost_center", "site")
    assert mapping.roles == "realm_access.roles"


# ---------------------------------------------------------------------------
# Claim mapping
# ---------------------------------------------------------------------------


def test_claim_mapping_details() -> None:
    mapping = ClaimMapping(
        roles="realm_access.roles",
        qualification="group:^ty-q(\\d)$",
        tenant="org",
        person_id="employee_id",
        account_type="acct",
        attributes=("cost_center", "contractor"),
    )
    identity = map_claims(
        mapping,
        {
            "sub": "u1",
            "org": "acme",
            "groups": ["ty-q1", "ty-q3", "x" * 300, 5, " padded"],
            "realm_access": {"roles": ["employee"]},
            "employee_id": 42,
            "acct": "robot",
            "cost_center": "4711",
            "contractor": True,
            "preferred_username": "user1",
            "locale": "de_AT",
        },
    )
    assert identity.tenant == "acme"
    assert identity.groups == frozenset({"ty-q1", "ty-q3"})
    assert identity.roles == frozenset({"employee"})
    assert identity.qualification is QualificationLevel.Q3
    assert identity.qualification_source is EvidenceSource.IDP_GROUP
    assert identity.person_id == "42"
    assert identity.account_type.value == "shared"  # unknown kinds are never personal
    assert identity.attributes == {"cost_center": "4711", "contractor": "true"}
    assert identity.display_name == "user1"
    assert identity.locale == "de-AT"
    assert Identity.from_json(identity.to_json()) == identity
    assert identity.qualification_claims() == [{"level": 3, "source": "idp_group"}]
    claim_level = map_claims(ClaimMapping(), {"sub": "u", "ty_qual": "Q2", "locale": "<x>"})
    # UX-04: an unknown locale is "unknown", not English; the console falls
    # back to the browser and the deployment default.
    assert claim_level.qualification is QualificationLevel.Q2 and claim_level.locale == ""
    assert map_claims(ClaimMapping(), {"sub": "u", "ty_qual": "bad"}).qualification is None
    with pytest.raises(ClaimMappingError):
        map_claims(ClaimMapping(), {"sub": ""})
    with pytest.raises(ClaimMappingError):
        map_claims(ClaimMapping(tenant="org"), {"sub": "u", "org": "Bad Tenant!"})
    with pytest.raises(ValueError, match="capture group"):
        map_claims(ClaimMapping(qualification="group:^ty$"), {"sub": "u"})


def test_person_id_is_the_suite_user_id_and_never_a_service() -> None:
    """CORE-P01: person_id is checked and refused next to client_id."""
    mapping = ClaimMapping(person_id="person_id")
    user_id = "2f6c1b7e-0d7a-4a43-9a8f-5d1d3c1c9e10"
    person = map_claims(mapping, {"sub": user_id, "person_id": user_id})
    assert person.person_id == user_id
    # Absent: the person is still signed in; separation of duties falls back to sub.
    assert map_claims(mapping, {"sub": "u"}).person_id is None
    # Not configured: a client_id next to a stray person_id claim is not inspected.
    unmapped = map_claims(ClaimMapping(), {"sub": "u", "person_id": "x", "client_id": "c"})
    assert unmapped.person_id is None
    with pytest.raises(ClaimMappingError, match="both a person and a service"):
        map_claims(mapping, {"sub": "svc", "person_id": user_id, "client_id": "papaia-flow"})
    for bad in ("", "with space", 'qu"ote', "x" * 256, True, ["a"], {"id": "a"}):
        with pytest.raises(ClaimMappingError, match="invalid person id"):
            map_claims(mapping, {"sub": "u", "person_id": bad})


# ---------------------------------------------------------------------------
# Store compilation and view parameters (no database needed)
# ---------------------------------------------------------------------------

TABLE = StoreTable.model_validate(
    {
        "name": "t",
        "columns": [
            {"name": "title", "type": "text"},
            {"name": "n", "type": "integer"},
            {"name": "d", "type": "date"},
            {"name": "at", "type": "datetime"},
            {"name": "j", "type": "json"},
        ],
    }
)


@pytest.mark.parametrize(
    "where",
    [
        {"nope": 1},
        {"n": {"between": [1, 2]}},
        {"n": {"in": "x"}},
        {"n": {"in": list(range(2000))}},
        {"n": {"is_null": "yes"}},
        {"title": {"contains": 5}},
        {"n": {"eq": [1]}},
        {"n": {"lt": None}},
        [1],
        {1: 2},
    ],
)
def test_compile_where_rejects_malformed_filters(where: Any) -> None:
    with pytest.raises(StoreParamError):
        compile_where(TABLE, where, [])


def test_compile_where_and_order() -> None:
    params: list[Any] = []
    clause = compile_where(
        TABLE,
        {
            "title": {"contains": "a%_"},
            "n": {"in": [1, 2]},
            "d": {"is_null": True},
            "id": "x",
            "at": {"gte": "2026-01-01T00:00:00+00:00"},
        },
        params,
    )
    assert isinstance(clause, sql.Composable)
    assert params[0] == "%a\\%\\_%"
    assert compile_where(TABLE, {"n": {"in": []}}, []) is not None
    with pytest.raises(StoreParamError):
        compile_where(TABLE, None, [], required=True)
    assert isinstance(compile_order(TABLE, [{"column": "n", "direction": "desc"}]), sql.Composable)
    for bad in (
        [{"column": "nope"}],
        [{"column": "n", "direction": "up"}],
        "n",
        [1],
        [{"column": "n"}] * 20,
    ):
        with pytest.raises(StoreParamError):
            compile_order(TABLE, bad)


def test_a_page_token_can_name_the_row_the_next_page_starts_behind() -> None:
    last = "0b9f0000-0000-4000-8000-000000000001"
    token = encode_page_token(100, "t", {"a": 1}, None, after=last)
    assert str(page_after(token, "t", {"a": 1}, None)) == last
    assert page_after(encode_page_token(100, "t", {}, None), "t", {}, None) is None
    assert page_after(None, "t", {}, None) is None
    for bad in ("x' OR true", 7):
        forged = encode_page_token(1, "t", {}, None, after=bad)  # type: ignore[arg-type]
        with pytest.raises(StoreParamError):
            page_after(forged, "t", {}, None)
    with pytest.raises(StoreParamError):
        page_after(token, "t", {"a": 2}, None)


def test_page_tokens_are_bound_to_their_query() -> None:
    token = encode_page_token(100, "t", {"a": 1}, None)
    assert decode_page_token(token, "t", {"a": 1}, None) == 100
    for bad in (token[:-2], "!!", encode_page_token(1, "t", {"a": 2}, None)):
        with pytest.raises(StoreParamError):
            decode_page_token(bad, "t", {"a": 1}, None)
    assert schema_name("0b9f-4c") == "app_0b9f_4c"
    for bad in ("App", "a_b", "", "x" * 80):
        with pytest.raises(ValueError):
            schema_name(bad)


def test_view_parameter_validation() -> None:
    view = ViewConfig.model_validate(
        {
            "name": "v",
            "data_class": "internal",
            "source": "s",
            "query": "q",
            "params": {
                "s": {"type": "string", "max_length": 3, "enum": ["a", "b"]},
                "i": {"type": "integer", "required": True},
                "f": {"type": "number"},
                "b": {"type": "boolean"},
                "d": {"type": "date"},
            },
        }
    )
    ok = validate_view_params(view, {"i": 1, "f": 1.5, "b": True, "d": "2026-01-02"}, {"s": "a"})
    assert ok == {"s": "a", "i": 1, "f": 1.5, "b": True, "d": date(2026, 1, 2)}
    for supplied in (
        {"i": True},
        {"i": 1, "s": "zz"},
        {"i": 1, "d": "x"},
        {},
        {"i": 1, "x": 1},
        {"i": 1, "f": "1"},
        {"i": 1, "b": 1},
    ):
        with pytest.raises(ViewParamError):
            validate_view_params(view, supplied, {})
    with pytest.raises(ViewError):
        validate_view_params(view, {"i": 1}, {"region": "x"})


async def test_forwarded_client_addresses_are_believed_only_from_named_proxies() -> None:
    """SR-05: behind a proxy, per-client rate limits need the real client address."""
    from starlette.requests import Request  # noqa: PLC0415 - test-local imports
    from starlette.responses import PlainTextResponse  # noqa: PLC0415
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware  # noqa: PLC0415

    async def echo(scope: Any, receive: Any, send: Any) -> None:
        request = Request(scope, receive)
        host = request.client.host if request.client else "?"
        await PlainTextResponse(host)(scope, receive, send)

    async def seen(options: dict[str, Any], forwarded: str) -> str:
        app: Any = ProxyHeadersMiddleware(echo, trusted_hosts=options["forwarded_allow_ips"])
        transport = httpx.ASGITransport(app=app, client=("172.18.0.5", 4000))
        async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
            response = await client.get("/", headers={"X-Forwarded-For": forwarded})
            return response.text

    default = entry.server_options({})
    assert default["proxy_headers"] is True
    # The default believes only a proxy on the same host: a proxy container
    # would make every client look the same (one shared bucket).
    assert await seen(default, "203.0.113.7") == "172.18.0.5"
    behind = entry.server_options({"PAPAIA_STUDIO_FORWARDED_ALLOW_IPS": "172.18.0.0/16"})
    assert await seen(behind, "203.0.113.7") == "203.0.113.7"
    assert await seen(behind, "198.51.100.9") == "198.51.100.9"


def test_only_a_verified_email_names_the_person() -> None:
    """RT-11: an unverified (user-editable) address never reaches a user-context source."""
    base = {"sub": "u-1", "email": "ceo@acme.example", "preferred_username": "mallory"}
    assert map_claims(ClaimMapping(), base).email is None
    assert map_claims(ClaimMapping(), {**base, "email_verified": False}).email is None
    assert map_claims(ClaimMapping(), {**base, "email_verified": "true"}).email is None
    verified = map_claims(ClaimMapping(), {**base, "email_verified": True})
    assert verified.email == "ceo@acme.example"


def test_user_context_defaults_to_the_immutable_subject() -> None:
    """RT-11: without a ``user_context`` block the person is named by ``sub``."""
    from papaia_studio_gateway.controlplane import UserContextConfig  # noqa: PLC0415

    assert UserContextConfig().user_claim == "sub"
