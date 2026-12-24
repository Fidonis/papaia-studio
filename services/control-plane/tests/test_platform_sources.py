"""Connections offered by the platform catalog (S-03): sync, connect, two approvals, missing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from papaia_kit.catalog import content_hash
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from papaia_studio_control_plane.api.schemas import ConnectorOrigin
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.jobs import CATALOG_JOBS, JOBS
from papaia_studio_control_plane.models import Connector, Notification, OfferedSource, TrailEvent
from papaia_studio_control_plane.services import platform_sources
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.platform_services import parse_origin

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "docs" / "contracts" / "examples" / "platform-services.example.json"
ISSUER = "https://auth.example.test/realms/papaia"
CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",)}
OWNERS = {"groups": ("paperless-admin",)}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    """The shared settings plus an issuer and a catalogue file for tenant ``acme``."""
    return settings.model_copy(
        update={
            "oidc_issuer": ISSUER,
            "platform_services_file": tmp_path / "services.json",
            "platform_services_tenant": "acme",
        }
    )


PAPERLESS = "paperless.documents"
ORIGIN = "platform:paperless/paperless.documents@0.2.0"
DMS_OWNER = "group:paperless-admin"


def _probe(entry_id: str) -> dict[str, Any]:
    """A probe add-on no part of Studio knows (PLT-49-A1): fresh id, read, write and delete."""
    operations = []
    for name, effect, data_class in (
        ("probe_read", "read", "internal"),
        ("probe_write", "write", "personal"),
        ("probe_delete", "delete", "personal"),
    ):
        operation: dict[str, Any] = {
            "name": name,
            "version": 1,
            "title": {"de": name, "en": name},
            "via": "tools",
            "effect": effect,
            "retry": "safe" if effect == "read" else "at_most_once",
            "input_schema": {"type": "object"},
            "output_schema": {"type": "object"},
            "data_class_max": data_class,
            "rights_check": "server",
        }
        if effect != "read":
            operation["resource"] = {"type": "item", "id_field": "item_id"}
        operations.append(operation)
    entry: dict[str, Any] = {
        "id": entry_id,
        "provider": "probe",
        "version": "0.1.0",
        "kind": "mcp",
        "state": "running",
        "trust": "addon",
        "title": {"de": "Probe-Anbindung", "en": "Probe connection"},
        "address": "http://probe-mcp:8000/mcp",
        "audience": "mcp-probe",
        "identity": ["person"],
        "operations": operations,
    }
    entry["content_hash"] = content_hash(entry)
    return entry


def _catalogue(
    *, without: tuple[str, ...] = (), extra: tuple[dict[str, Any], ...] = ()
) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["services"] = [s for s in data["services"] if s["id"] not in without] + list(extra)
    return data


def _write(ctx: AppContext, document: dict[str, Any] | str) -> None:
    path = ctx.settings.platform_services_file
    assert path is not None
    text = document if isinstance(document, str) else json.dumps(document)
    path.write_text(text, encoding="utf-8")


async def _sync(ctx: AppContext) -> int:
    async with ctx.db.session() as session:
        return await platform_sources.run_sync(ctx, session, ctx.clock())


async def _listed(api: Any) -> dict[str, dict[str, Any]]:
    response = await api.request("GET", "/api/v1/platform-sources", "u-cadm", claims=CADMIN)
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()}


async def _connect(api: Any, source: str, **body: Any) -> Any:
    return await api.request(
        "POST",
        f"/api/v1/platform-sources/{source}:connect",
        "u-cadm",
        claims=CADMIN,
        json={"name": "dms", "data_owner": DMS_OWNER, **body},
    )


async def _bundle(api: Any) -> dict[str, Any]:
    response = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def test_without_a_catalogue_nothing_happens(api: Any, ctx: AppContext) -> None:
    assert await _sync(ctx) == 0
    assert await _listed(api) == {}
    _write(ctx, "{not json")
    assert await _sync(ctx) == 0
    _write(ctx, {"format": "papaia.platform-services/2", "generated_at": "x", "services": []})
    assert await _sync(ctx) == 0
    stale = _catalogue()
    stale["services"][0]["title"] = {"de": "Anders", "en": "Other"}  # hash no longer matches
    _write(ctx, stale)
    assert await _sync(ctx) == 0
    assert await _listed(api) == {}


async def test_catalog_is_polled_every_30_seconds(ctx: AppContext) -> None:
    """S-03: a new entry is visible within 60 s, so the catalog has its own fast loop."""
    assert [name for name, _ in CATALOG_JOBS] == ["platform_catalog_sync"]
    assert "platform_catalog_sync" not in [name for name, _ in JOBS]
    assert Settings.model_fields["platform_services_poll_seconds"].default == 30
    assert ctx.settings.platform_services_poll_seconds <= 30


async def test_probe_addon_appears_and_disappears_without_studio_change(
    api: Any, ctx: AppContext
) -> None:
    """STU-01-A3/A4, PLT-49-A1: install and remove a probe add-on Studio has never seen."""
    _write(ctx, _catalogue())
    await _sync(ctx)
    assert "probe-4711.items" not in await _listed(api)

    _write(ctx, _catalogue(extra=(_probe("probe-4711.items"),)))
    assert await _sync(ctx) == 1
    probe = (await _listed(api))["probe-4711.items"]
    assert probe["state"] == "offered"
    assert probe["connectable"] is True
    assert probe["provider"] == "probe"
    assert probe["origin"] == "platform:probe/probe-4711.items@0.1.0"
    assert probe["title"] == {"de": "Probe-Anbindung", "en": "Probe connection"}
    assert [(f["name"], f["effect"], f["data_class"]) for f in probe["functions"]] == [
        ("probe_read", "read", "internal"),
        ("probe_write", "write", "personal"),
        ("probe_delete", "delete", "personal"),
    ]
    async with ctx.db.session() as session:
        assert (await session.execute(select(Connector.id))).first() is None, "offered, not active"

    _write(ctx, _catalogue())
    assert await _sync(ctx) == 1
    gone = (await _listed(api))["probe-4711.items"]
    assert gone["state"] == "missing"
    assert gone["connectable"] is False
    async with ctx.db.session() as session:
        bodies = (await session.execute(select(TrailEvent.body))).scalars().all()
    changes = [b["data"] for b in bodies if b["type"] == "platform.sources_changed"]
    assert {"added": ["probe-4711.items"], "changed": [], "missing": [], "returned": []} in changes
    assert {"added": [], "changed": [], "missing": ["probe-4711.items"], "returned": []} in changes


async def test_a_changed_declaration_is_recorded_and_announced(api: Any, ctx: AppContext) -> None:
    """A new content_hash (kit: ``changed``) is one trail event and a notice, never silent."""
    _write(ctx, _catalogue(extra=(_probe("probe-4711.items"),)))
    await _sync(ctx)
    assert await _sync(ctx) == 0, "same hash, no change"

    widened = _probe("probe-4711.items")
    widened["operations"][0]["effect"] = "write"  # read becomes write
    widened["operations"][0]["retry"] = "at_most_once"
    widened["operations"][0]["resource"] = {"type": "item", "id_field": "item_id"}
    widened["content_hash"] = content_hash(widened)
    _write(ctx, _catalogue(extra=(widened,)))
    assert await _sync(ctx) == 1
    probe = (await _listed(api))["probe-4711.items"]
    assert probe["functions"][0]["effect"] == "write"
    async with ctx.db.session() as session:
        bodies = (await session.execute(select(TrailEvent.body))).scalars().all()
        kinds = (
            await session.execute(
                select(Notification.kind, Notification.recipient_role, Notification.data)
            )
        ).all()
    changes = [b for b in bodies if b["type"] == "platform.sources_changed"]
    assert changes[-1]["data"] == {
        "added": [],
        "changed": ["probe-4711.items"],
        "missing": [],
        "returned": [],
    }
    assert changes[-1]["subject"] == {"sources": ["probe-4711.items"]}
    assert (
        "platform.source_changed",
        "connector_admin",
        {"sources": ["probe-4711.items"]},
    ) in kinds


@pytest.mark.parametrize(
    "operating", [{"state": "stopped"}, {"azp": ["papaia-work"]}], ids=["stopped", "callers"]
)
async def test_a_stop_or_an_approved_caller_is_no_change(
    api: Any, ctx: AppContext, operating: dict[str, Any]
) -> None:
    """The core moves ``content_hash`` with both; an administrator decided on neither."""
    entry = _probe("probe-4711.items")
    _write(ctx, _catalogue(extra=(entry,)))
    await _sync(ctx)
    moved = {**entry, **operating}
    moved["content_hash"] = content_hash(moved)
    assert moved["content_hash"] != entry["content_hash"]

    async def reports() -> tuple[int, int]:
        async with ctx.db.session() as session:
            bodies = (await session.execute(select(TrailEvent.body))).scalars().all()
            notices = (await session.execute(select(Notification.kind))).scalars().all()
        return (
            sum(b["type"] == "platform.sources_changed" for b in bodies),
            sum(kind == "platform.source_changed" for kind in notices),
        )

    before = await reports()
    for document in (moved, entry):  # there and back
        _write(ctx, _catalogue(extra=(document,)))
        assert await _sync(ctx) == 0
        listed = (await _listed(api))["probe-4711.items"]
        assert listed["connectable"] is (document.get("state") != "stopped")
    assert await reports() == before


async def test_offers_grant_nothing_and_only_admins_see_them(api: Any, ctx: AppContext) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    listed = await _listed(api)
    paperless = listed[PAPERLESS]
    assert paperless["connectable"] is True
    assert paperless["kind"] == "mcp"
    assert paperless["max_class"] == "confidential"
    # Every declared operation with its effect and data class (PLT-45-A1, STU-01-A1).
    assert [(f["name"], f["effect"], f["data_class"]) for f in paperless["functions"]] == [
        ("search_documents", "read", "confidential"),
        ("add_note", "write", "confidential"),
        ("delete_note", "delete", "internal"),
    ]
    assert listed["qdrant.collections"]["provider"] == "core:rag"
    assert listed["flow.runs"]["connectable"] is False
    assert listed["flow.runs"]["reason"]
    async with ctx.db.session() as session:
        assert (await session.execute(select(Connector.id))).first() is None
    user = await api.request(
        "GET", "/api/v1/platform-sources", "u-user", claims={"groups": ("staff",)}
    )
    assert user.status_code == 403


async def test_connect_creates_a_proposal_never_an_active_connector(
    api: Any, ctx: AppContext
) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    proposed = await _connect(api, PAPERLESS)
    assert proposed.status_code == 202, proposed.text
    body = proposed.json()
    assert body["state"] == "pending_creation"
    assert body["enabled"] is False
    assert body["origin"] == ORIGIN
    assert body["data_owner"] == "group:paperless-admin"
    assert body["config"]["token_exchange"]["token_endpoint"] == (
        f"{ISSUER}/protocol/openid-connect/token"
    )
    # Writing functions carry their confirmation texts; none is released by this (S-04).
    assert body["config"]["write_actions"]["delete_note"]["effect"] == "delete"
    assert body["config"]["write_actions"]["add_note"]["effect"] == "write"
    assert "connectors" not in (await _bundle(api)) or not [
        c for c in (await _bundle(api))["connectors"] if c["id"] == "dms"
    ]
    assert (await _listed(api))[PAPERLESS]["connectors"] == ["dms"]
    # Same name again, a source that cannot be connected, an unknown source.
    assert (await _connect(api, PAPERLESS)).json()["code"] == "name_taken"
    refused = await _connect(api, "flow.runs", name="flow")
    assert refused.status_code == 422
    assert refused.json()["code"] == "not_connectable"
    assert (await _connect(api, "nothing.here", name="x")).status_code == 404
    # Only connector or platform administrators connect.
    owner = await api.request(
        "POST",
        "/api/v1/platform-sources/qdrant.collections:connect",
        "u-dms",
        claims=OWNERS,
        json={"name": "rag"},
    )
    assert owner.status_code == 403
    # Without a suggested owner the administrator must name one.
    missing_owner = await _connect(api, "qdrant.collections", name="rag", data_owner=None)
    assert missing_owner.status_code == 422
    assert missing_owner.json()["code"] == "data_owner_required"


async def test_second_admin_and_data_owner_both_approve(api: Any, ctx: AppContext) -> None:
    # Two people are needed while the platform four-eyes setting is on (E-18);
    # the default ``off`` is covered in test_platform_four_eyes.py.
    _write(ctx, {**_catalogue(), "approvals": {"four_eyes": "on"}})
    await _sync(ctx)
    change = (await _connect(api, PAPERLESS)).json()["pending_change_id"]
    approve = f"/api/v1/config-changes/{change}:approve"
    # The proposer never approves, in any capacity.
    own = await api.request("POST", approve, "u-cadm", claims={**CADMIN, **OWNERS})
    assert own.status_code == 403
    # Someone who is neither approver nor data owner cannot.
    stranger = await api.request("POST", approve, "u-x", claims={"groups": ("staff",)})
    assert stranger.status_code == 403
    # The data owner first: recorded, not applied.
    first = await api.request("POST", approve, "u-dms", claims=OWNERS)
    assert first.status_code == 202, first.text
    assert first.json()["waiting_for"] == ["admin"]
    assert first.json()["status"] == "pending"
    # The same person cannot also give the second approval.
    again = await api.request("POST", approve, "u-dms", claims={**OWNERS, **PADMIN})
    assert again.status_code == 409
    assert again.json()["code"] == "already_approved"
    # Another data-owner member is not an administrator: still waiting for one.
    other_owner = await api.request("POST", approve, "u-dms2", claims=OWNERS)
    assert other_owner.status_code == 403
    second = await api.request("POST", approve, "u-approver", claims=PADMIN)
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "approved"
    connector = next(c for c in (await _bundle(api))["connectors"] if c["id"] == "dms")
    assert connector["origin"] == ORIGIN
    assert "source_missing" not in connector


async def test_a_platform_connection_keeps_the_exchanged_token(api: Any, ctx: AppContext) -> None:
    """No edit turns a platform connection into a minted or passed-through token (STU-02)."""
    _write(ctx, _catalogue())
    await _sync(ctx)
    proposed = (await _connect(api, PAPERLESS)).json()
    change = proposed["pending_change_id"]
    for sub, claims in (("u-dms", OWNERS), ("u-approver", PADMIN)):
        approved = await api.request(
            "POST", f"/api/v1/config-changes/{change}:approve", sub, claims=claims
        )
        assert approved.status_code in (200, 202), approved.text
    body = {
        key: proposed[key]
        for key in ("name", "url", "audience", "location", "processor_agreement", "origin")
    }
    exchange = proposed["config"]["token_exchange"]
    weakened = (
        {"auth_mode": "legacy_passthrough"},
        {"auth_mode": "gateway_sts"},
        {"auth_mode": "token_exchange", "token_exchange": {**exchange, "kind": "entra_obo"}},
        # Leaving the origin out does not shed the rule: the stored origin counts.
        {"auth_mode": "gateway_sts", "origin": None},
    )
    for change_body in weakened:
        refused = await api.request(
            "PUT",
            "/api/v1/connectors/dms",
            "u-cadm",
            claims=CADMIN,
            json={**body, "data_owner": DMS_OWNER, **change_body},
        )
        assert refused.status_code == 422, (change_body, refused.text)
        assert refused.json()["code"] == "platform_connection_needs_exchange"
    connector = next(c for c in (await _bundle(api))["connectors"] if c["id"] == "dms")
    assert connector["auth_mode"] == "token_exchange"


async def test_data_owner_may_reject(api: Any, ctx: AppContext) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    change = (await _connect(api, PAPERLESS)).json()["pending_change_id"]
    rejected = await api.request(
        "POST", f"/api/v1/config-changes/{change}:reject", "u-dms", claims=OWNERS
    )
    assert rejected.status_code == 200, rejected.text
    async with ctx.db.session() as session:
        assert (await session.execute(select(Connector.id))).first() is None


async def test_missing_source_marks_connectors_and_comes_back(api: Any, ctx: AppContext) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    change = (await _connect(api, PAPERLESS)).json()["pending_change_id"]
    approve = f"/api/v1/config-changes/{change}:approve"
    await api.request("POST", approve, "u-dms", claims=OWNERS)
    await api.request("POST", approve, "u-approver", claims=PADMIN)
    version = (await _bundle(api))["version"]

    _write(ctx, _catalogue(without=(PAPERLESS,)))
    assert await _sync(ctx) == 1
    assert await _sync(ctx) == 0, "no change, no event"
    listed = await _listed(api)
    assert listed[PAPERLESS]["state"] == "missing"
    assert listed[PAPERLESS]["connectable"] is False
    bundle = await _bundle(api)
    assert bundle["version"] > version, "gateways refetch the bundle"
    (connector,) = [c for c in bundle["connectors"] if c["id"] == "dms"]
    assert connector["source_missing"] is True
    assert (await _connect(api, PAPERLESS, name="dms2")).json()["code"] == "source_missing"
    async with ctx.db.session() as session:
        events = (await session.execute(select(TrailEvent.event_type))).scalars().all()
    assert "platform.sources_changed" in events

    _write(ctx, _catalogue())
    assert await _sync(ctx) == 1
    (connector,) = [c for c in (await _bundle(api))["connectors"] if c["id"] == "dms"]
    assert "source_missing" not in connector


async def test_source_kill_switch_targets_are_checked(api: Any) -> None:
    claims = {"roles": ("killswitch",)}
    preview = await api.request(
        "POST",
        "/api/v1/killswitches:preview",
        "u-kill",
        claims=claims,
        json={"level": "source", "target": "platform:paperless"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["total_apps"] == 0
    refused = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-kill",
        claims=claims,
        json={"level": "source", "target": "paperless", "reason": "test the target check"},
    )
    assert refused.status_code == 422, refused.text
    accepted = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-kill",
        claims=claims,
        json={"level": "source", "target": "platform:paperless", "reason": "stop the dms now"},
    )
    assert accepted.status_code == 201, accepted.text


# -- connections of the core (``platform:core:<profile>/<id>``) ---------------------------

#: What an origin may look like and what not; both patterns must agree on every line.
ORIGINS = (
    "platform:paperless/paperless.documents@0.2.0",
    "platform:paperless/paperless.documents",
    "platform:core:rag/qdrant.collections@0.5.0",
    "platform:core:knowledge-map/map@1.0.0+build.7",
    "platform:core/rag.qdrant",
    "platform:core:/x",
    "platform:core:rag",
    "platform:core:core:rag/x",
    "platform:addon:rag/x",
    "platform:Core:rag/x",
    "platform:core:Rag/x",
    "platform:paperless/",
    "platform:paperless/x@",
    "platform:paperless/x@1 2",
    "platform:paperless/x@" + "1" * 41,
    "platform:" + "a" * 65 + "/x",
    "platform:core:" + "a" * 64 + "/" + "b" * 128 + "@" + "1" * 40,
    "platform:core:rag/x\n",
    "registry:x",
    "",
)


@pytest.mark.parametrize("origin", ORIGINS)
def test_the_api_and_the_core_agree_on_what_an_origin_is(origin: str) -> None:
    try:
        TypeAdapter(ConnectorOrigin).validate_python(origin)
    except ValidationError:
        accepted = False
    else:
        accepted = True
    assert accepted is (parse_origin(origin) is not None)


async def test_every_connectable_entry_of_the_example_can_be_proposed(
    api: Any, ctx: AppContext
) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    listed = await _listed(api)
    connectable = sorted(key for key, item in listed.items() if item["connectable"])
    assert connectable == [PAPERLESS, "qdrant.collections"]
    for number, source in enumerate(connectable):
        proposed = await _connect(api, source, name=f"source-{number}")
        assert proposed.status_code == 202, (source, proposed.text)
        assert proposed.json()["origin"] == listed[source]["origin"]
    listed = await _listed(api)
    assert listed["qdrant.collections"]["connectors"] == ["source-1"]
    # The others say why, as a sentence and as a code the console translates.
    reasons = {key: item["reason_code"] for key, item in listed.items() if item["reason_code"]}
    assert reasons == {"flow.runs": "not_mcp", "studio": "own_entry"}
    assert listed[PAPERLESS]["reason"] is None and listed[PAPERLESS]["reason_code"] is None


async def test_an_entry_that_does_not_fit_a_connector_is_refused_not_an_error(
    api: Any, ctx: AppContext
) -> None:
    """The catalog may accept what a connector does not take: 422, never 500."""
    _write(ctx, _catalogue())
    await _sync(ctx)
    async with ctx.db.session() as session:
        row = (
            await session.execute(select(OfferedSource).where(OfferedSource.source_id == PAPERLESS))
        ).scalar_one()
        row.entry = {**row.entry, "audience": "not-shown-" * 30}
        await session.commit()
    refused = await _connect(api, PAPERLESS)
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "not_connectable"
    assert "audience" in refused.text
    assert "not-shown" not in refused.text
    async with ctx.db.session() as session:
        assert (await session.execute(select(Connector.id))).first() is None


async def test_a_core_source_goes_missing_and_is_stopped_like_any_other(
    api: Any, ctx: AppContext
) -> None:
    _write(ctx, _catalogue())
    await _sync(ctx)
    change = (await _connect(api, "qdrant.collections", name="rag")).json()["pending_change_id"]
    approve = f"/api/v1/config-changes/{change}:approve"
    await api.request("POST", approve, "u-dms", claims=OWNERS)
    await api.request("POST", approve, "u-approver", claims=PADMIN)
    (connector,) = [c for c in (await _bundle(api))["connectors"] if c["id"] == "rag"]
    assert connector["origin"] == "platform:core:rag/qdrant.collections@0.5.0"
    assert "source_missing" not in connector

    _write(ctx, _catalogue(without=("qdrant.collections",)))
    await _sync(ctx)
    (connector,) = [c for c in (await _bundle(api))["connectors"] if c["id"] == "rag"]
    assert connector["source_missing"] is True

    for target in ("platform:core:rag", "platform:core:rag/qdrant.collections"):
        accepted = await api.request(
            "POST",
            "/api/v1/killswitches",
            "u-kill",
            claims={"roles": ("killswitch",)},
            json={"level": "source", "target": target, "reason": "stop the search now"},
        )
        assert accepted.status_code == 201, accepted.text
