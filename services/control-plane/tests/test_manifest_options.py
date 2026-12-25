"""``GET /api/v1/builder/manifest-options``: what an author may pick in the manifest form."""

from __future__ import annotations

from typing import Any

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import DataView
from papaia_studio_control_plane.services import configdocs
from papaia_studio_control_plane.services.manifest_options import _view_columns

PATH = "/api/v1/builder/manifest-options"
CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",), "person": "p-admin"}
PADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}

OUTPUT: dict[str, Any] = {
    "type": "object",
    "$defs": {
        "Row": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "since": {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]},
                "net": {"anyOf": [{"type": "number"}, {"type": "string"}]},
                "kind": {"type": "string", "enum": ["person", "company"]},
                "active": {"type": "boolean"},
                "extra": {"type": "object"},
            },
        }
    },
    "properties": {
        "items": {"type": "array", "items": {"$ref": "#/$defs/Row"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "broken": {"$ref": "#/$defs/Missing"},
        "next_page_token": {"type": "string"},
        "more": {
            "type": "object",
            "properties": {
                "hits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"at": {"type": "string", "format": "date-time"}},
                    },
                }
            },
        },
    },
}


async def _catalog(flow: Any) -> None:
    """A public and an HR-only view, a connector with three tools, a model and an egress target."""
    api = flow.api
    await flow.register_view()
    hr_view = await api.create_catalog_entry(
        "/api/v1/views/salaries",
        flow.ADMIN,
        CADMIN,
        {
            "name": "salaries",
            "source": "erp",
            "query": "SELECT name, band FROM salaries",
            "columns": ["name", "band"],
            "data_class": "personal",
            "required_groups": ["hr"],
            "owner": flow.ADMIN,
            "purpose": "Salary bands",
        },
    )
    assert hr_view.status_code == 200, hr_view.text
    connector = await api.create_catalog_entry(
        "/api/v1/connectors/crm",
        "u-cadm",
        CADMIN,
        {
            "name": "crm",
            "url": "https://crm.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "crm",
        },
    )
    assert connector.status_code == 200, connector.text
    pinned = await api.pin_tools(
        "crm",
        "u-cadm",
        CADMIN,
        [
            {
                "name": "search",
                "data_class": "internal",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Words to look for"},
                        "limit": {"type": "integer", "maximum": 100, "examples": [10]},
                        "kind": {"type": "string", "enum": ["person", "company"]},
                    },
                    "required": ["query"],
                },
                "output_schema": OUTPUT,
            },
            {"name": "update_contact", "data_class": "partner_contact", "access": "write"},
            {"name": "payroll", "data_class": "employee", "required_groups": ["hr"]},
        ],
    )
    assert pinned.status_code == 200, pinned.text
    model = await api.create_catalog_entry(
        "/api/v1/llm-models/assist",
        "u-padm",
        PADMIN,
        {
            "alias": "assist",
            "backends": [
                {
                    "id": "local-1",
                    "base_url": "https://llm.example.test/v1",
                    "model": "m",
                    "location": "local",
                    "max_class": "confidential",
                }
            ],
        },
    )
    assert model.status_code == 200, model.text
    target = await api.request(
        "PUT",
        "/api/v1/config/egress-targets/hook",
        "u-padm",
        claims=PADMIN,
        json={
            "apiVersion": "papaia-studio/v1",
            "kind": "X",
            "metadata": {"name": "hook"},
            "spec": {
                "channel": "workflow",
                "target": "hook",
                "url": "https://flows.example.test/hook",
                "max_class": "internal",
            },
        },
    )
    assert target.status_code in {200, 202}, target.text
    change = target.json().get("change_id")
    if change:
        approved = await api.request(
            "POST", f"/api/v1/config-changes/{change}:approve", "u-padm2", claims=PADMIN2
        )
        assert approved.status_code == 200, approved.text


async def test_options_are_scoped_to_the_author(flow: Any) -> None:
    await _catalog(flow)
    claims = flow.author_claims(qual="Q2")
    response = await flow.api.request("GET", PATH, flow.AUTHOR, claims=claims)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["author"]["level"] == "Q2"
    assert [t["name"] for t in body["teams"]] == ["controlling"]

    # Group-restricted entries are not disclosed to people without the group.
    views = {v["name"]: v for v in body["views"]}
    assert set(views) == {"open-orders"}
    assert views["open-orders"]["data_class"] == "internal"
    assert views["open-orders"]["decision"] == {
        "allowed": True,
        "reason_code": "ok",
        "required_level": "Q2",
        "tier": "G",
    }
    crm = next(c for c in body["connectors"] if c["name"] == "crm")
    tools = {t["name"]: t for t in crm["tools"]}
    assert set(tools) == {"search", "update_contact"}
    assert tools["search"]["arguments"] == ["kind", "limit", "query"]
    # Where the answer holds its entries, so that the builder can offer their fields.
    assert tools["search"]["output_lists"] == [
        {
            "path": "items",
            "fields": [
                {"name": "active", "type": "boolean", "options": None},
                {"name": "extra", "type": None, "options": None},
                {"name": "kind", "type": "text", "options": ["person", "company"]},
                {"name": "name", "type": "text", "options": None},
                {"name": "net", "type": "number", "options": None},
                {"name": "since", "type": "date", "options": None},
            ],
        },
        {
            "path": "more.hits",
            "fields": [{"name": "at", "type": "datetime", "options": None}],
        },
    ]
    assert tools["update_contact"]["output_lists"] == []
    # Typed arguments for the builder; examples (possibly real values) are dropped.
    assert tools["search"]["input_schema"] == {
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["person", "company"],
                "description": None,
                "maximum": None,
            },
            "limit": {"type": "integer", "enum": None, "description": None, "maximum": 100},
            "query": {
                "type": "string",
                "enum": None,
                "description": "Words to look for",
                "maximum": None,
            },
        },
        "required": ["query"],
    }
    assert tools["update_contact"]["input_schema"] == {"properties": {}, "required": []}
    # Result columns; no type is declared through the API, so the builder infers it.
    assert views["open-orders"]["columns"] == [
        {"name": "id", "type": None, "data_class": None},
        {"name": "amount", "type": None, "data_class": None},
    ]
    assert [a["access"] for a in tools["search"]["access"]] == ["read"]
    # Write access needs Q3 (author ceiling) and raises the review to tier H.
    write = next(a for a in tools["update_contact"]["access"] if a["access"] == "write")
    assert write == {
        "access": "write",
        "allowed": False,
        "reason_code": "qualification_required",
        "required_level": "Q3",
        "tier": "H",
    }
    read = next(a for a in tools["update_contact"]["access"] if a["access"] == "read")
    assert read["allowed"] is True and read["tier"] == "T"

    (model,) = body["llm_models"]
    assert model["alias"] == "assist" and model["max_class"] == "confidential"
    assert model["decision"]["allowed"] is True
    assert model["with_data"]["allowed"] is False and model["with_data"]["tier"] == "H"
    assert model["images"] is False
    assert "backends" not in model and "base_url" not in str(model)

    formats = {f["format"]: f for f in body["export_formats"]}
    assert set(formats) == {"xlsx", "csv", "pdf"} and formats["csv"]["allowed"] is True
    (target,) = body["egress_targets"]
    assert target["channel"] == "workflow" and target["target"] == "hook"
    assert target["allowed"] is False and target["tier"] == "H"
    assert "url" not in target

    preset = body["preset"]
    assert preset["export_rules"]["public"] in {"allow", "aggregate_only", "deny"}
    assert [r["tier"] for r in preset["review"]] == ["G", "T", "H", "K"]


async def test_teams_leave_out_qualification_and_role_groups(flow: Any, ctx: AppContext) -> None:
    """``papaia-studio-q3`` or a role group is not a team (it would reach a whole level)."""
    async with ctx.db.session() as session:
        await configdocs.store_document(
            ctx,
            session,
            "acme",
            "role-mappings",
            "reviewers",
            {"idp_groups": ["tooling-reviewers"], "roles": ["team_reviewer"]},
            "u-admin",
        )
    groups = ("controlling", "papaia-studio-q3", "tooling-reviewers", "purchasing")
    response = await flow.api.request(
        "GET", PATH, flow.AUTHOR, claims=flow.author_claims(groups=groups)
    )
    assert response.status_code == 200, response.text
    assert [t["name"] for t in response.json()["teams"]] == ["controlling", "purchasing"]


async def test_group_members_see_restricted_entries_and_admins_get_no_more(flow: Any) -> None:
    await _catalog(flow)
    hr = await flow.api.request(
        "GET", PATH, flow.AUTHOR, claims=flow.author_claims(groups=("controlling", "hr"))
    )
    body = hr.json()
    salaries = next(v for v in body["views"] if v["name"] == "salaries")
    assert salaries["data_class"] == "personal" and salaries["decision"]["tier"] == "H"
    payroll = next(t for c in body["connectors"] for t in c["tools"] if t["name"] == "payroll")
    assert payroll["data_class"] == "employee"

    # A platform administrator without the group is an author like anyone else here.
    admin = await flow.api.request("GET", PATH, "u-padm", claims=PADMIN)
    assert admin.status_code == 200, admin.text
    assert {v["name"] for v in admin.json()["views"]} == {"open-orders"}
    names = {t["name"] for c in admin.json()["connectors"] for t in c["tools"]}
    assert "payroll" not in names


async def test_options_need_a_signed_in_person(api: Any) -> None:
    response = await api.request("GET", PATH)
    assert response.status_code == 401


def test_view_columns_carry_declared_types_and_classes() -> None:
    row = DataView(
        definition={"columns": ["region", "total"], "column_classes": {"region": "public"}},
        result_schema=[{"name": "region", "type": "text"}, {"name": "total", "type": "decimal"}],
    )
    assert _view_columns(row) == [
        {"name": "region", "type": "text", "data_class": "public"},
        {"name": "total", "type": "decimal", "data_class": None},
    ]
    files = DataView(definition={"file_view": {"columns": ["a"]}}, result_schema={})
    assert _view_columns(files) == [{"name": "a", "type": None, "data_class": None}]


async def test_writing_functions_are_offered_only_as_released_for_apps(flow: Any) -> None:
    """STU-03-A5: a deleting function stays locked until the administration releases it."""
    api = flow.api
    actions = {
        "add_note": {
            "effect": "write",
            "title": {"de": "Notiz anlegen"},
            "resource": "document_id",
        },
        "purge": {"effect": "delete", "resource": "document_id"},
        "archive": {"effect": "delete", "resource": "document_id"},
    }
    connector = await api.create_catalog_entry(
        "/api/v1/connectors/dms",
        "u-cadm",
        CADMIN,
        {
            "name": "dms",
            "url": "https://dms.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "dms",
            "write_actions": actions,
        },
    )
    assert connector.status_code == 200, connector.text
    assert connector.json()["config"]["write_actions"]["purge"] == {
        "effect": "delete",
        "resource": "document_id",
    }
    pinned = await api.pin_tools(
        "dms",
        "u-cadm",
        CADMIN,
        [
            {"name": "add_note", "data_class": "internal", "access": "write"},
            # Pinned without access: the default keeps the delete locked.
            {"name": "purge", "data_class": "internal"},
            {"name": "archive", "data_class": "internal", "access": "delete"},
        ],
    )
    assert pinned.status_code == 200, pinned.text
    claims = flow.author_claims(qual="Q3")
    response = await api.request("GET", PATH, flow.AUTHOR, claims=claims)
    assert response.status_code == 200, response.text
    dms = next(c for c in response.json()["connectors"] if c["name"] == "dms")
    tools = {t["name"]: [a["access"] for a in t["access"]] for t in dms["tools"]}
    assert tools == {"add_note": ["write"], "archive": ["delete"]}
    bundle = await api.client.get(
        "/internal/v1/policy-bundle",
        params={"tenant": "acme"},
        headers={"Authorization": "Bearer " + "i" * 40},
    )
    assert bundle.status_code == 200, bundle.text
    (doc,) = [c for c in bundle.json()["connectors"] if c["id"] == "dms"]
    assert doc["write_actions"]["add_note"]["title"] == {"de": "Notiz anlegen"}


async def test_write_actions_are_checked_at_the_boundary(flow: Any) -> None:
    for actions in (
        {"x": {"effect": "write", "unknown": True}},
        {"x": {"effect": "erase"}},
        {"x": {"effect": "delete", "undo": "restore"}},
        {"bad name!": {"effect": "write"}},
    ):
        refused = await flow.api.request(
            "PUT",
            "/api/v1/connectors/dms",
            "u-cadm",
            claims=CADMIN,
            json={
                "name": "dms",
                "url": "https://dms.example.test/mcp",
                "auth_mode": "gateway_sts",
                "audience": "dms",
                "write_actions": actions,
            },
        )
        assert refused.status_code == 422, (actions, refused.text)
