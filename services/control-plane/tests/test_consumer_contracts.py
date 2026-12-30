"""Responses validate against the gateway's and app-host's closed client models.

The consumers live in other workspace members; these tests import their wire
models when installed (a full workspace environment) and are skipped in a
control-plane-only environment. The pin-hash test always runs against a
fixed vector so both implementations stay byte-compatible.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from papaia_studio_control_plane.services.catalog import schema_hash

INTERNAL = {"Authorization": "Bearer " + "i" * 40}
ADMIN = {"roles": ("connector_admin", "platform_admin")}


def test_pin_hash_vector() -> None:
    # sha256 of {"description":null,"inputSchema":{},"name":"t","outputSchema":null}
    canonical = b'{"description":null,"inputSchema":{},"name":"t","outputSchema":null}'
    assert schema_hash("t", {}) == "sha256:" + hashlib.sha256(canonical).hexdigest()


def test_pin_hash_matches_gateway() -> None:
    mcp_client = pytest.importorskip("papaia_studio_gateway.mcp_client")
    input_schema: dict[str, Any] = {"type": "object", "properties": {"q": {"type": "string"}}}
    tool: dict[str, Any] = {
        "name": "customers",
        "description": "Kunden suchen",
        "inputSchema": input_schema,
        "outputSchema": None,
        "annotations": {"readOnlyHint": True},
    }
    expected = mcp_client.tool_schema_hash(tool)
    assert (
        schema_hash("customers", input_schema, description="Kunden suchen", output_schema=None)
        == expected
    )


async def _catalog(api: Any) -> None:
    await api.create_catalog_entry(
        "/api/v1/data-sources/erp",
        "u-adm",
        ADMIN,
        {"name": "erp", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_ERP_DSN"},
    )
    await api.create_catalog_entry(
        "/api/v1/views/headcount",
        "u-adm",
        ADMIN,
        {
            "name": "headcount",
            "source": "erp",
            "query": "SELECT dept, count(*) AS n FROM staff GROUP BY dept",
            "columns": ["dept", "n"],
            "params": {"dept": {"type": "string"}},
            "data_class": "employee",
            "owner": "u-adm",
            "purpose": "Headcount per department",
            "aggregating": True,
            "k_min": 5,
        },
    )
    await api.create_catalog_entry(
        "/api/v1/connectors/crm",
        "u-adm",
        ADMIN,
        {
            "name": "crm",
            "url": "https://crm.example.test/mcp",
            "auth_mode": "token_exchange",
            "audience": "crm",
            "timeout_seconds": 20,
            "token_exchange": {
                "kind": "rfc8693",
                "token_endpoint": "https://idp.example.test/token",
                "client_id": "papaia-studio",
                "client_secret_ref": "file:/run/secrets/papaia-studio/crm",
            },
        },
    )
    await api.pin_tools(
        "crm", "u-adm", ADMIN, [{"name": "customers", "data_class": "personal", "access": "write"}]
    )
    response = await api.create_catalog_entry(
        "/api/v1/llm-models/default",
        "u-adm",
        ADMIN,
        {
            "alias": "default",
            "backends": [
                {
                    "id": "local-1",
                    "base_url": "http://llm.internal:8000/v1",
                    "model": "m",
                    "location": "local",
                    "max_class": "confidential",
                },
            ],
        },
    )
    assert response.status_code == 200, response.text


async def test_policy_bundle_matches_gateway_model(api: Any) -> None:
    await _catalog(api)
    response = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tenant"] == "acme"
    assert [v["name"] for v in body["views"]] == ["headcount"]
    assert (
        body["connectors"][0]["token_exchange"]["client_secret_ref"]
        == "file:/run/secrets/papaia-studio/crm"
    )
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    bundle = controlplane.PolicyBundle.model_validate(body)
    bundle.parsed_preset()
    assert bundle.catalog() is not None


async def test_versions_and_kill_list_match_consumers(flow: Any) -> None:
    app = await flow.create_app("calc")
    release = (await flow.request_release(app["id"])).json()
    await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims={"roles": ("killswitch",)},
        json={"level": "app", "target": app["id"], "reason": "Incident drill"},
    )
    version = await flow.api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)
    switches = await flow.api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    kill_list = await flow.api.client.get("/internal/v1/killswitch/releases", headers=INTERNAL)
    assert kill_list.json()["releases"] == [{"tenant": "acme", "digest": release["digest"]}]
    assert kill_list.json()["version"] == version.json()["version"]
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    controlplane.VersionInfo.model_validate(version.json())
    controlplane.KillSwitchDocument.model_validate(switches.json()).to_core()
    killlist = pytest.importorskip("papaia_studio_app_host.killlist")
    parsed = killlist.parse_kill_list(kill_list.json())
    assert parsed.is_killed("acme", release["digest"])


async def test_release_document_matches_gateway_model(flow: Any) -> None:
    app = await flow.create_app("calc")
    release = (await flow.request_release(app["id"])).json()
    params = {"tenant": "acme", "slug": "calc", "release": release["id"]}
    owner = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert owner.status_code == 200, owner.text
    assert owner.json()["status"] == "draft"
    stranger = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_("u-stranger")},
    )
    assert stranger.status_code == 404  # private apps resolve for their owners only
    unknown = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={**params, "release": "not-a-release"},
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert unknown.status_code == 404
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    document = controlplane.ReleaseDocument.model_validate(owner.json())
    document.parsed_manifest()
    assert document.author.to_core().sub == flow.AUTHOR
    # A Flow step names the lowest release number that may serve it (S-18).
    assert document.number == 1


async def test_a_workflow_run_resolves_the_release_in_force(flow: Any) -> None:
    """``current`` names the app's release in force, with the same visibility (ADR-0113)."""
    app = await flow.create_app("calc")
    release = (await flow.request_release(app["id"])).json()
    params = {"tenant": "acme", "slug": "calc", "release": "current"}
    owner = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert owner.status_code == 200, owner.text
    assert owner.json()["release_id"] == release["id"]
    stranger = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_("u-stranger")},
    )
    assert stranger.status_code == 404
    unknown = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={**params, "slug": "nothing-here"},
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert unknown.status_code == 404


async def test_resolve_answers_killed_only_to_people_who_see_the_app(flow: Any) -> None:
    """A killed app answers 423 ``killed`` so the shell can say "paused".

    Callers who could not see the app still get 404: the kill state of an
    app is no way to learn that it exists.
    """
    app = await flow.create_app("calc")
    release = (await flow.request_release(app["id"])).json()
    await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims={"roles": ("killswitch",)},
        json={"level": "app", "target": app["id"], "reason": "Incident drill"},
    )
    params = {"tenant": "acme", "slug": "calc", "release": release["id"]}
    owner = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert owner.status_code == 423, owner.text
    assert owner.json()["code"] == "killed"
    stranger = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params=params,
        headers={**INTERNAL, **flow.api.as_("u-stranger")},
    )
    assert stranger.status_code == 404
