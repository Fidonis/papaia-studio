"""Four eyes for protection-relevant catalog changes and the channel mirror (ADR-0030).

Attack: one administrator, or a phished CLI token of one, re-points an
existing connector, view, data source or LLM backend at a place of their
choice. Every approved app would send its next call there. These tests show
that such a change only *proposes* and that the control plane enforces the
gateway's channel and step-up rules a second time.
"""

from __future__ import annotations

import re
import time
from typing import Any

import pytest

from papaia_studio_core.channels import STEP_UP_RULES, needs_step_up

CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",)}
OWNER = {"roles": ("data_owner",)}
CONNECTOR = {
    "name": "hr",
    "url": "https://hr.example.test/mcp",
    "auth_mode": "gateway_sts",
    "audience": "hr",
}
MODEL: dict[str, Any] = {
    "alias": "default",
    "backends": [
        {
            "id": "local",
            "base_url": "https://llm.example.test/v1",
            "model": "m",
            "location": "local",
            "max_class": "confidential",
        }
    ],
}


async def _put(api: Any, path: str, sub: str, claims: dict[str, Any], body: Any) -> Any:
    return await api.request("PUT", path, sub, claims=claims, json=body)


async def test_redirecting_a_connector_waits_for_a_second_person(api: Any) -> None:
    created = await api.create_catalog_entry("/api/v1/connectors/hr", "u-cadm", CADMIN, CONNECTOR)
    assert created.status_code == 200, created.text  # created with a second person
    moved = await _put(
        api,
        "/api/v1/connectors/hr",
        "u-cadm",
        CADMIN,
        {**CONNECTOR, "url": "https://attacker.example/mcp"},
    )
    assert moved.status_code == 202, moved.text
    change_id = moved.json()["pending_change_id"]
    # What is in force stays in force.
    assert moved.json()["url"] == "https://hr.example.test/mcp"
    listed = await api.request("GET", "/api/v1/connectors", "u-cadm", claims=CADMIN)
    assert listed.json()[0]["url"] == "https://hr.example.test/mcp"
    # The proposer cannot approve, not even with a second role.
    path = f"/api/v1/config-changes/{change_id}:approve"
    both = {"roles": ("connector_admin", "data_owner")}
    assert (await api.request("POST", path, "u-cadm", claims=both)).status_code == 403
    # Another connector administrator is not an approver.
    assert (await api.request("POST", path, "u-cadm2", claims=CADMIN)).status_code == 403
    pending = await api.request("GET", "/api/v1/config-changes", "u-owner", claims=OWNER)
    assert [c["collection"] for c in pending.json()["items"]] == ["connectors"]
    approved = await api.request("POST", path, "u-owner", claims=OWNER)
    assert approved.status_code == 200, approved.text
    listed = await api.request("GET", "/api/v1/connectors", "u-cadm", claims=CADMIN)
    assert listed.json()[0]["url"] == "https://attacker.example/mcp"


async def test_harmless_fields_apply_directly(api: Any) -> None:
    await api.create_catalog_entry("/api/v1/connectors/hr", "u-cadm", CADMIN, CONNECTOR)
    disabled = await _put(
        api, "/api/v1/connectors/hr", "u-cadm", CADMIN, {**CONNECTOR, "enabled": False}
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["enabled"] is False
    assert disabled.json()["pending_change_id"] is None


async def test_llm_backend_and_view_changes_wait_for_four_eyes(api: Any) -> None:
    created = await api.create_catalog_entry("/api/v1/llm-models/default", "u-padm", PADMIN, MODEL)
    assert created.status_code == 200
    attacker = {
        **MODEL,
        "backends": [
            {**MODEL["backends"][0], "base_url": "https://evil.example/v1", "location": "local"}
        ],
    }
    moved = await _put(api, "/api/v1/llm-models/default", "u-padm", PADMIN, attacker)
    assert moved.status_code == 202, moved.text
    assert moved.json()["backends"][0]["base_url"] == "https://llm.example.test/v1"

    source = {"name": "erp", "kind": "rest", "base_url": "https://erp.example.test/api"}
    created = await api.create_catalog_entry("/api/v1/data-sources/erp", "u-cadm", CADMIN, source)
    assert created.status_code == 200
    view = {
        "name": "salaries",
        "source": "erp",
        "query": "/salaries",
        "data_class": "confidential",
        "owner": "u-owner",
        "purpose": "Payroll checks",
        "required_groups": ["hr"],
    }
    created_view = await api.create_catalog_entry("/api/v1/views/salaries", "u-cadm", CADMIN, view)
    assert created_view.status_code == 200, created_view.text
    relabelled = {**view, "data_class": "internal", "required_groups": []}
    pending = await _put(api, "/api/v1/views/salaries", "u-cadm", CADMIN, relabelled)
    assert pending.status_code == 202, pending.text
    assert pending.json()["data_class"] == "confidential"
    assert pending.json()["required_groups"] == ["hr"]
    repointed = await _put(
        api,
        "/api/v1/data-sources/erp",
        "u-cadm",
        CADMIN,
        {**source, "base_url": "https://attacker.example/api"},
    )
    assert repointed.status_code == 202, repointed.text


async def test_config_as_code_apply_also_only_proposes(api: Any) -> None:
    await api.create_catalog_entry("/api/v1/connectors/hr", "u-cadm", CADMIN, CONNECTOR)
    applied = await _put(
        api,
        "/api/v1/config/connectors/hr",
        "u-cadm",
        {**CADMIN, "ty_channel": "cli"},
        {"spec": {**CONNECTOR, "audience": "hr-2", "url": "https://attacker.example/mcp"}},
    )
    assert applied.status_code == 202, applied.text
    assert applied.json()["status"] == "pending_confirmation"


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/",
        "http://0.0.0.0:8080/",
        "http://metadata.google.internal/",
        "http://2852039166/",
        "http://0xa9.0xfe.0xa9.0xfe/",
        "http://[::ffff:169.254.169.254]/",
    ],
)
async def test_catalog_urls_cannot_point_at_metadata_or_link_local(api: Any, url: str) -> None:
    refused = await _put(api, "/api/v1/connectors/hr", "u-cadm", CADMIN, {**CONNECTOR, "url": url})
    assert refused.status_code == 422, refused.text


async def test_weaker_tenant_settings_need_a_second_administrator(api: Any) -> None:
    budget = await _put(
        api, "/api/v1/admin/settings", "u-padm", PADMIN, {"app_daily_row_budget": 1000}
    )
    assert budget.status_code == 200, budget.text  # setting a budget is stricter
    for weaker in ({"app_daily_row_budget": 5000}, {}, {"link_allow_unlisted": True}):
        response = await _put(api, "/api/v1/admin/settings", "u-padm", PADMIN, weaker)
        assert response.status_code == 202, (weaker, response.text)
        assert response.json()["settings"]["app_daily_row_budget"] == 1000


async def test_control_plane_enforces_the_channel_table(api: Any) -> None:
    """A builder or CLI assertion cannot reach approval routes even if minted by mistake."""
    for channel in ("builder", "cli"):
        refused = await api.request(
            "POST",
            "/api/v1/killswitches/00000000-0000-0000-0000-000000000000:lift",
            "u-ks",
            claims={"roles": ("killswitch",), "ty_channel": channel},
        )
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "channel_forbidden"


async def test_control_plane_enforces_step_up_from_auth_time(api: Any) -> None:
    stale = int(time.time()) - 3600
    response = await api.request(
        "PUT",
        "/api/v1/connectors/hr",
        "u-cadm",
        claims={**CADMIN, "auth_time": stale},
        json=CONNECTOR,
    )
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "step_up_required"


#: Mutating routes that deliberately need no step-up, with the reason. Any
#: new mutating route must be added to the step-up table or here (SR-03).
_NO_STEP_UP = {
    # Authoring: drafts, commits, previews and release candidates go live only
    # through promote (step-up) after review.
    "POST apps",
    "PATCH apps/{app_id}",
    "POST apps/{app_id}:fork",
    "POST apps/{app_id}/drafts",
    "POST apps/{app_id}/commits",
    "POST apps/{app_id}/releases",
    # Withdrawing a pending request only narrows; nothing goes live (ADR-0062).
    "POST apps/{app_id}/releases/{release_id}:withdraw",
    "PUT apps/{app_id}/drafts/{draft}/files",
    "POST apps/{app_id}/drafts/{draft}/commits",
    "POST apps/{app_id}/drafts/{draft}/preview",
    "POST apps/{app_id}/commits/{sha}:restore",
    # Taking an app over from a catalog, or its update: a private draft commit
    # through the upload pipeline; nothing goes live (ADR-0116).
    "POST app-catalog/{catalog}/apps/{entry}:install",
    "POST apps/{app_id}/catalog-origin:update",
    # Bringing the current block runtime into the draft: one draft commit that the
    # checks and the review see like every other; nothing goes live (ADR-0119).
    "POST apps/{app_id}/block-runtime:upgrade",
    # Fetching a configured source now: nothing is shown before it verifies
    # with the keys approved under four eyes (ADR-0120).
    "POST app-catalog/sources/{key}:refresh",
    # Lifecycle actions that keep or reduce what an app can do.
    "POST apps/{app_id}:keep",
    "POST apps/{app_id}:seasonal",
    "POST apps/{app_id}:archive",
    "POST apps/{app_id}:freeze",
    "POST killswitches",
    "POST killswitches/{switch_id}:confirm",
    "POST killswitches:preview",
    # Reviews other than approval, and proposals that a second person approves.
    "POST reviews/{review_id}:claim",
    "POST reviews/{review_id}:reject",
    "POST reviews/{review_id}:request-changes",
    "POST reviews/{review_id}:delegate",
    "POST policies",
    "POST policies/{policy_id}:reject",
    "POST config-changes/{change_id}:reject",
    "POST subjects/requests/{request_id}:reject",
    # A correction: nothing is read, exported or deleted here.
    "POST subjects/requests/{request_id}:close",
    # Personal housekeeping and reports.
    "POST notifications/{notification_id}:read",
    "POST quiz/{module_id}:submit",
    "POST quiz/{module_id}/answers",
    "POST apps/{app_id}/problem-reports",
    "POST apps/{app_id}/problem-reports/{report_id}:resolve",
    "POST legacy-tools",
    "PATCH legacy-tools/{tool_id}",
    "POST handover-tasks/{task_id}:complete",
    "POST recertifications/{recert_id}:confirm",
    "POST admin/access-simulations",
    # Reads only: what a member of a group may do, nobody's own rights (usability review).
    "POST admin/group-simulations",
    "POST admin/security-events/{event_id}:acknowledge",
    "POST admin/security-events:acknowledge",
    # LLM token and storage budgets (ADR-0118) limit cost and volume, not data flows.
    "PUT quotas/{quota_id}",
    "DELETE quotas/{quota_id}",
}


def _sample(path: str) -> str:
    """Fill path parameters with sample values (identifiers only, never ``/`` or ``:``)."""
    return re.sub(r"\{[^}]+\}", "x1", path)


def test_every_mutating_route_is_step_up_or_explicitly_exempt() -> None:
    from papaia_studio_control_plane.api import (  # noqa: PLC0415 - only this test needs the routers
        admin,
        app_catalog,
        apps,
        block_runtime,
        builder,
        catalog,
        config,
        governance,
        inventory,
        operations,
        people,
        reviews,
        runner,
    )

    routers = [
        *(m.router for m in (runner, apps, builder, reviews, people, inventory, catalog)),
        governance.router,
        operations.router,
        admin.router,
        admin.app_router,
        app_catalog.router,
        app_catalog.app_router,
        block_runtime.app_router,
        block_runtime.router,
        config.router,
        config.changes_router,
    ]
    unclassified: list[str] = []
    for router in routers:
        for route in router.routes:
            for method in sorted(getattr(route, "methods", set()) - {"GET", "HEAD"}):
                path = str(getattr(route, "path", "")).lstrip("/")
                key = f"{method} {path}"
                if needs_step_up(method, _sample(path)) or key in _NO_STEP_UP:
                    continue
                unclassified.append(key)
    assert unclassified == [], "classify these routes in STEP_UP_RULES or _NO_STEP_UP"
    assert STEP_UP_RULES  # the table is not empty by accident
