"""Four eyes for *creating* catalog entries with an endpoint (B-4EYES, ADR-0035).

Attack: one administrator registers a ``token_exchange`` connector whose token
endpoint is a host they control and whose client secret reference names the
gateway's own OIDC secret. Release 0.1 applied that directly; the first tool
call sent the secret and a person's IdP token to the attacker. These tests
show that a creation only proposes, that a waiting entry is invisible to the
gateway and to ordinary users, and that secret references and token
endpoints are restricted even after approval.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import Connector, DataSource, TrailEvent
from papaia_studio_control_plane.services.catalog_seed import apply_seed_dir, expand_issuer

CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",)}
OWNER = {"roles": ("data_owner",)}
USER = {"groups": ("controlling",)}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
CONNECTOR: dict[str, Any] = {
    "name": "crm",
    "url": "https://crm.example.test/mcp",
    "auth_mode": "token_exchange",
    "audience": "crm",
    "token_exchange": {
        "kind": "rfc8693",
        "token_endpoint": "https://idp.example.test/token",
        "client_id": "papaia-studio",
        "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_CRM",
    },
}


async def _bundle(api: Any) -> dict[str, Any]:
    response = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _events(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        rows = await session.execute(select(TrailEvent.event_type).order_by(TrailEvent.seq))
        return [str(r) for r in rows.scalars()]


async def test_creating_a_connector_waits_and_stays_invisible(api: Any, ctx: AppContext) -> None:
    proposed = await api.request(
        "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=CONNECTOR
    )
    assert proposed.status_code == 202, proposed.text
    body = proposed.json()
    assert body["state"] == "pending_creation"
    assert body["enabled"] is False
    change_id = body["pending_change_id"]
    # Not in the gateway's bundle, not listed for ordinary users.
    assert (await _bundle(api))["connectors"] == []
    listed = await api.request("GET", "/api/v1/connectors", "u-user", claims=USER)
    assert listed.json() == []
    readers = await api.request("GET", "/api/v1/connectors", "u-cadm", claims=CADMIN)
    assert [c["state"] for c in readers.json()] == ["pending_creation"]
    # Tools cannot be pinned on a waiting entry.
    pinned = await api.request(
        "PUT",
        "/api/v1/connectors/crm/tools",
        "u-cadm",
        claims=CADMIN,
        json={"tools": [{"name": "customers", "data_class": "internal"}]},
    )
    assert pinned.status_code == 409
    assert pinned.json()["code"] == "pending_creation"
    tools = await api.request("GET", "/api/v1/connectors/crm/tools", "u-user", claims=USER)
    assert tools.status_code == 404
    # Repeating the request while waiting proposes again rather than applying.
    again = await api.request(
        "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=CONNECTOR
    )
    assert again.status_code == 202
    change_id = again.json()["pending_change_id"]  # the newer proposal replaces the first
    # The proposer cannot approve; a second person can.
    path = f"/api/v1/config-changes/{change_id}:approve"
    assert (await api.request("POST", path, "u-cadm", claims=PADMIN)).status_code == 403
    approved = await api.request("POST", path, "u-owner", claims=OWNER)
    assert approved.status_code == 200, approved.text
    connectors = (await _bundle(api))["connectors"]
    assert [c["id"] for c in connectors] == ["crm"]
    async with ctx.db.session() as session:
        row = (await session.execute(select(Connector))).scalar_one()
        assert (row.state, row.enabled) == ("active", True)
    events = await _events(ctx)
    assert "catalog.creation_proposed" in events
    assert "catalog.creation_approved" in events


async def test_rejecting_a_creation_removes_the_placeholder(api: Any, ctx: AppContext) -> None:
    source = {"name": "erp", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_ERP"}
    proposed = await api.request(
        "PUT", "/api/v1/data-sources/erp", "u-cadm", claims=CADMIN, json=source
    )
    assert proposed.status_code == 202, proposed.text
    change_id = proposed.json()["pending_change_id"]
    rejected = await api.request(
        "POST",
        f"/api/v1/config-changes/{change_id}:reject",
        "u-owner",
        claims=OWNER,
        json={"reason": "Unknown host"},
    )
    assert rejected.status_code == 200, rejected.text
    async with ctx.db.session() as session:
        assert (await session.execute(select(DataSource))).first() is None
    assert "catalog.creation_rejected" in await _events(ctx)


async def test_model_alias_creation_waits(api: Any) -> None:
    model = {
        "alias": "assist",
        "backends": [
            {
                "id": "b1",
                "base_url": "https://llm.example.test/v1",
                "model": "m",
                "location": "eu",
                "max_class": "internal",
                "api_key_ref": "env:PAPAIA_STUDIO_SECRET_LLM",
            }
        ],
    }
    proposed = await api.request(
        "PUT", "/api/v1/llm-models/assist", "u-padm", claims=PADMIN, json=model
    )
    assert proposed.status_code == 202, proposed.text
    assert (await _bundle(api))["llm_models"] == []
    listed = await api.request("GET", "/api/v1/llm-models", "u-user", claims=USER)
    assert listed.json() == []
    created = await api.create_catalog_entry("/api/v1/llm-models/assist", "u-padm", PADMIN, model)
    assert created.status_code == 200
    assert created.json()["state"] == "active"
    assert [m["alias"] for m in (await _bundle(api))["llm_models"]] == ["assist"]


@pytest.mark.parametrize(
    "ref",
    [
        "env:HOME",
        "env:PAPAIA_STUDIO_INTERNAL_SECRET",
        "file:/etc/shadow",
        "file:/run/secrets/papaia-studio/../other",
        "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",  # only inside a token_exchange block
    ],
)
async def test_secret_references_outside_the_namespaces_are_refused(api: Any, ref: str) -> None:
    source = {"name": "erp", "kind": "postgres", "dsn_ref": ref}
    refused = await api.request(
        "PUT", "/api/v1/data-sources/erp", "u-cadm", claims=CADMIN, json=source
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] in {"secret_ref_forbidden", "invalid_request"}


async def test_platform_secret_only_with_an_allowlisted_endpoint(api: Any, ctx: AppContext) -> None:
    platform = {
        **CONNECTOR,
        "token_exchange": {
            **CONNECTOR["token_exchange"],
            "client_secret_ref": "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
        },
    }
    # Without a control-plane allowlist the gateway's list is the enforcing check.
    accepted = await api.request(
        "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=platform
    )
    assert accepted.status_code == 202, accepted.text
    ctx.settings = ctx.settings.model_copy(
        update={"token_endpoint_allowlist": ("https://idp.example.test/token",)}
    )
    elsewhere = {
        **platform,
        "name": "evil",
        "audience": "evil",
        "token_exchange": {**platform["token_exchange"], "token_endpoint": "https://evil.test/t"},
    }
    refused = await api.request(
        "PUT", "/api/v1/connectors/evil", "u-cadm", claims=CADMIN, json=elsewhere
    )
    assert refused.status_code == 422
    assert refused.json()["code"] == "token_endpoint_not_allowed"
    ok = await api.request("PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=platform)
    assert ok.status_code == 202, ok.text


async def test_seed_directory_creates_missing_entries_once(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    root = tmp_path / "seed"
    (root / "acme" / "data-sources").mkdir(parents=True)
    (root / "acme" / "views").mkdir(parents=True)
    (root / "acme" / "connectors").mkdir(parents=True)
    (root / "acme" / "data-sources" / "erp.yaml").write_text(
        "kind: postgres\ndsn_ref: env:PAPAIA_STUDIO_SECRET_ERP\n", encoding="utf-8"
    )
    (root / "acme" / "views" / "orders.yaml").write_text(
        "source: erp\nquery: SELECT id FROM orders\ncolumns: [id]\ndata_class: internal\n"
        "owner: u-owner\npurpose: Orders overview\n",
        encoding="utf-8",
    )
    (root / "acme" / "connectors" / "bad.yaml").write_text(
        "url: https://bad.example.test\nauth_mode: gateway_sts\naudience: bad\n"
        "token_exchange: {kind: rfc8693, token_endpoint: 'https://x.test/t', client_id: c, "
        "client_secret_ref: 'env:HOME'}\n",
        encoding="utf-8",
    )
    (root / "acme" / "connectors" / "broken.yaml").write_text("- not a mapping\n", "utf-8")
    # No issuer configured in the tests: a document naming it is skipped.
    (root / "acme" / "connectors" / "issuer.yaml").write_text(
        "url: https://dms.example.test/mcp\nauth_mode: token_exchange\naudience: dms\n"
        "token_exchange: {kind: rfc8693, token_endpoint: '${OIDC_ISSUER}/protocol/t', "
        "client_id: c, client_secret_ref: 'env:PAPAIA_STUDIO_SECRET_X'}\n",
        encoding="utf-8",
    )
    first = await apply_seed_dir(ctx, root)
    assert first.applied == ["acme/data-sources/erp", "acme/views/orders"]
    assert sorted(first.failed) == [
        "acme/connectors/bad",
        "acme/connectors/broken",
        "acme/connectors/issuer",
    ]
    second = await apply_seed_dir(ctx, root)
    assert second.applied == []
    assert "acme/data-sources/erp" in second.skipped
    bundle = await _bundle(api)
    assert [s["id"] for s in bundle["data_sources"]] == ["erp"]
    assert [v["name"] for v in bundle["views"]] == ["orders"]
    assert "catalog.seed_applied" in await _events(ctx)
    # Without a directory nothing happens.
    assert (await apply_seed_dir(ctx)).applied == []


async def test_connector_fields_of_release_02_reach_the_gateway(api: Any) -> None:
    """KM-4 knowledge source, S1 context assertion and S4 document classification."""
    body = {
        **CONNECTOR,
        "knowledge_source": "nextcloud.files",
        "context_assertion": "off",
        "document_classification": {
            "tools": ["search"],
            "items": "results",
            "attribute": "meta.labels",
            "rules": [{"match": "HR", "class": "special"}],
        },
    }
    created = await api.create_catalog_entry("/api/v1/connectors/crm", "u-cadm", CADMIN, body)
    assert created.status_code == 200, created.text
    assert created.json()["knowledge_source"] == "nextcloud.files"
    # The knowledge source changes no data flow and applies directly ...
    moved = await api.request(
        "PUT",
        "/api/v1/connectors/crm",
        "u-cadm",
        claims=CADMIN,
        json={**body, "knowledge_source": "nextcloud.hr"},
    )
    assert moved.status_code == 200, moved.text
    # ... dropping the classification would lower classes and waits for four eyes.
    weaker = {k: v for k, v in body.items() if k != "document_classification"}
    pending = await api.request(
        "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=weaker
    )
    assert pending.status_code == 202, pending.text
    connector = (await _bundle(api))["connectors"][0]
    assert connector["knowledge_source"] == "nextcloud.hr"
    assert connector["context_assertion"] == "off"
    assert connector["document_classification"]["rules"] == [{"match": "HR", "class": "special"}]
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    controlplane.PolicyBundle.model_validate(await _bundle(api))


async def test_connector_origin_and_data_owner(api: Any) -> None:
    """ADR-0070: origin and data owner are stored, validated and changed only with four eyes."""
    body = {
        **CONNECTOR,
        "origin": "platform:paperless/paperless.documents@0.2.0",
        "data_owner": "group:dms-owners",
    }
    proposed = await api.request(
        "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=body
    )
    assert proposed.status_code == 202, proposed.text
    change = proposed.json()["pending_change_id"]
    first = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-approver", claims=PADMIN
    )
    assert first.status_code == 202, first.text
    assert first.json()["waiting_for"] == ["data_owner"]
    owner = {"groups": ("dms-owners",)}
    second = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dms", claims=owner
    )
    assert second.status_code == 200, second.text
    created = await api.request("PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json=body)
    assert created.status_code == 200, created.text
    assert created.json()["origin"] == body["origin"]
    assert created.json()["data_owner"] == "group:dms-owners"
    for field, bad in (
        ("origin", "https://elsewhere.test"),
        ("origin", "platform:Paperless/x"),
        ("data_owner", "role:admin"),
        ("data_owner", "group:"),
    ):
        refused = await api.request(
            "PUT", "/api/v1/connectors/crm", "u-cadm", claims=CADMIN, json={**body, field: bad}
        )
        assert refused.status_code == 422, (field, bad)
    # Moving the data owner decides who approves weakenings: never one admin alone.
    moved = await api.request(
        "PUT",
        "/api/v1/connectors/crm",
        "u-cadm",
        claims=CADMIN,
        json={**body, "data_owner": "person:u-other"},
    )
    assert moved.status_code == 202, moved.text
    listed = await api.request("GET", "/api/v1/connectors", "u-cadm", claims=CADMIN)
    (row,) = [c for c in listed.json() if c["name"] == "crm"]
    assert row["data_owner"] == "group:dms-owners"


def test_seed_expands_only_the_issuer_in_the_token_endpoint() -> None:
    doc: dict[str, Any] = {
        "url": "https://dms.example.test/mcp",
        "token_exchange": {"token_endpoint": "${OIDC_ISSUER}/protocol/openid-connect/token"},
    }
    out = expand_issuer(doc, "https://auth.example.test/realms/papaia/")
    assert out["token_exchange"]["token_endpoint"] == (
        "https://auth.example.test/realms/papaia/protocol/openid-connect/token"
    )
    assert doc["token_exchange"]["token_endpoint"].startswith("${OIDC_ISSUER}")
    # Documents without the placeholder pass through unchanged.
    plain: dict[str, Any] = {"token_exchange": {"token_endpoint": "https://x.test/t"}}
    assert expand_issuer(plain, None) is plain
    with pytest.raises(ValueError, match="none is configured"):
        expand_issuer(doc, None)
    with pytest.raises(ValueError, match="must start"):
        expand_issuer({"token_exchange": {"token_endpoint": "https://x${OIDC_ISSUER}"}}, "h")
    with pytest.raises(ValueError, match="outside"):
        expand_issuer({"url": "${OIDC_ISSUER}/mcp"}, "https://auth.example.test")


async def test_marking_a_model_for_images_waits_for_a_second_person(api: Any) -> None:
    """From the mark on, apps send documents there (ADR-0103)."""
    backend = {
        "id": "b1",
        "base_url": "https://llm.example.test/v1",
        "model": "m",
        "location": "eu",
        "max_class": "internal",
    }
    model = {"alias": "assist", "backends": [backend]}
    await api.create_catalog_entry("/api/v1/llm-models/assist", "u-padm", PADMIN, model)
    (stored,) = (await _bundle(api))["llm_models"]
    # An entry without the mark stays as it was written.
    assert "images" not in stored["backends"][0]
    marked = {"alias": "assist", "backends": [{**backend, "images": True}]}
    changed = await api.request(
        "PUT", "/api/v1/llm-models/assist", "u-padm", claims=PADMIN, json=marked
    )
    assert changed.status_code == 202, changed.text
    (waiting,) = (await _bundle(api))["llm_models"]
    assert "images" not in waiting["backends"][0]
    unchanged = await api.request(
        "PUT",
        "/api/v1/llm-models/assist",
        "u-padm",
        claims=PADMIN,
        json={"alias": "assist", "backends": [{**backend, "images": False}]},
    )
    assert unchanged.status_code == 200, unchanged.text


async def test_a_seeded_mark_reaches_the_gateway(api: Any, ctx: AppContext, tmp_path: Path) -> None:
    folder = tmp_path / "seed" / "acme" / "llm-models"
    folder.mkdir(parents=True)
    (folder / "documents.yaml").write_text(
        "backends:\n  - {id: gw, base_url: 'https://llm.example.test/v1', model: m, "
        "location: local, max_class: internal, images: true}\n",
        encoding="utf-8",
    )
    assert (await apply_seed_dir(ctx, tmp_path / "seed")).failed == []
    (stored,) = (await _bundle(api))["llm_models"]
    assert stored["backends"][0]["images"] is True
