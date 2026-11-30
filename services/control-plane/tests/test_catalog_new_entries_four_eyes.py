"""Four eyes for new views and new tool pins (RT-04, third review round).

Attack: one platform administrator defines a new view over an approved HR
source and labels it ``public`` (or pins a new tool of an approved connector
as ``public``). Tier G has no reviewer, so an author's app reading it could go
live without anybody looking, and the frame label would stay ``public`` all
the way to external mail and model routing. These tests show that a new view
only proposes and stays out of the policy bundle, and that a new tool starts
at the strictest protection until a data owner confirms the requested one.
"""

from __future__ import annotations

from typing import Any

from papaia_studio_core.classes import DataClass

CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",)}
OWNER = {"roles": ("data_owner",)}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
VIEW: dict[str, Any] = {
    "name": "salaries",
    "source": "hris",
    "query": "SELECT team, avg(salary) AS s FROM salaries GROUP BY team",
    "columns": ["team", "s"],
    "data_class": "public",
    "owner": "u-padm",
    "purpose": "Salary overview",
}


async def _bundle(api: Any) -> dict[str, Any]:
    response = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_a_new_view_waits_for_a_second_person(api: Any) -> None:
    source = await api.create_catalog_entry(
        "/api/v1/data-sources/hris",
        "u-padm",
        PADMIN,
        {"name": "hris", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_HR"},
    )
    assert source.status_code == 200, source.text
    proposed = await api.request(
        "PUT", "/api/v1/views/salaries", "u-padm", claims=PADMIN, json=VIEW
    )
    assert proposed.status_code == 202, proposed.text
    change_id = proposed.json()["pending_change_id"]
    assert change_id
    assert proposed.json()["enabled"] is False
    # Nothing is in force: not in the listing, not in the gateway's bundle.
    listed = await api.request("GET", "/api/v1/views", "u-padm", claims=PADMIN)
    assert [v["name"] for v in listed.json()] == []
    assert (await _bundle(api))["views"] == []
    # The proposer cannot approve the own creation.
    own = await api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", "u-padm", claims=PADMIN
    )
    assert own.status_code == 403
    approved = await api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", "u-owner", claims=OWNER
    )
    assert approved.status_code == 200, approved.text
    views = (await _bundle(api))["views"]
    assert [v["name"] for v in views] == ["salaries"]


async def test_a_new_tool_starts_at_the_strictest_protection(api: Any) -> None:
    connector = await api.create_catalog_entry(
        "/api/v1/connectors/hr",
        "u-cadm",
        CADMIN,
        {
            "name": "hr",
            "url": "https://hr.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "hr",
        },
    )
    assert connector.status_code == 200, connector.text
    tool = {"name": "salaries", "data_class": "public", "access": "write"}
    pinned = await api.request(
        "PUT", "/api/v1/connectors/hr/tools", "u-cadm", claims=CADMIN, json={"tools": [tool]}
    )
    assert pinned.status_code == 200, pinned.text
    (row,) = pinned.json()
    assert row["data_class"] == DataClass.highest().value
    assert row["access"] == "read"
    assert row["pending_change"] == {
        "access": "write",
        "data_class": "public",
        "required_groups": [],
    }
    (bundled,) = (await _bundle(api))["connectors"][0]["tools"]
    assert bundled["data_class"] == DataClass.highest().value
    assert bundled["max_access"] == "read"
    path = "/api/v1/connectors/hr/tools/salaries:approve-change"
    approved = await api.request("POST", path, "u-owner", claims=OWNER)
    assert approved.status_code == 200, approved.text
    assert approved.json()["data_class"] == "public"


async def test_a_new_tool_at_the_highest_class_needs_nobody(api: Any) -> None:
    await api.create_catalog_entry(
        "/api/v1/connectors/vault",
        "u-cadm",
        CADMIN,
        {
            "name": "vault",
            "url": "https://vault.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "vault",
        },
    )
    tool = {"name": "files", "data_class": DataClass.highest().value}
    pinned = await api.request(
        "PUT", "/api/v1/connectors/vault/tools", "u-cadm", claims=CADMIN, json={"tools": [tool]}
    )
    assert pinned.json()[0]["pending_change"] is None


async def test_tool_approval_compares_persons_not_accounts(api: Any) -> None:
    """RT-12: an administrator's second account (same person) cannot approve."""
    admin = {**CADMIN, "person": "p-7"}
    await api.create_catalog_entry(
        "/api/v1/connectors/crm",
        "u-cadm",
        admin,
        {
            "name": "crm",
            "url": "https://crm.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "crm",
        },
    )
    assert (await api.request("GET", "/api/v1/me", "u-cadm", claims=admin)).status_code == 200
    await api.request(
        "PUT",
        "/api/v1/connectors/crm/tools",
        "u-cadm",
        claims=admin,
        json={"tools": [{"name": "customers", "data_class": "internal"}]},
    )
    path = "/api/v1/connectors/crm/tools/customers:approve-change"
    twin = {**OWNER, "person": "p-7"}
    same_person = await api.request("POST", path, "u-cadm-owner", claims=twin)
    assert same_person.status_code == 403, same_person.text
    assert same_person.json()["code"] == "four_eyes_required"
    other = await api.request("POST", path, "u-owner", claims=OWNER)
    assert other.status_code == 200, other.text
