"""Platform services catalogue (ADR-0070): contract, origins, proposals, source kill, missing."""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from papaia_kit.catalog import SERVICES_FORMAT, content_hash

from papaia_studio_core.catalog import CatalogView, ConnectorEntry, ToolEntry
from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.manifest import Manifest
from papaia_studio_core.platform_services import (
    FORMAT,
    REASONS,
    connector_proposal,
    is_source_target,
    load_catalogue,
    origin_matches,
    parse_origin,
    platform_auth_problem,
    service_from_entry,
)
from papaia_studio_core.policy import CallRequest, KillLevel, KillSwitch, KillSwitchSet, evaluate
from papaia_studio_core.presets import load_preset
from papaia_studio_core.scopes import parse_scope

from .test_policy import PERMS, SEARCH, STORE, _call, _release, _user

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "docs" / "contracts" / "examples" / "platform-services.example.json"
OLD_SCHEMA = ROOT / "packages" / "core" / "src" / "papaia_studio_core" / "schema"
OLD_SCHEMA = OLD_SCHEMA / "platform-services.v1.json"
ORIGIN = "platform:paperless/paperless.documents@0.2.0"


def _example() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    return data


def _load(document: dict[str, Any]) -> Any:
    return load_catalogue(json.dumps(document).encode("utf-8"))


def _rehash(entry: dict[str, Any]) -> dict[str, Any]:
    entry["content_hash"] = content_hash(entry)
    return entry


def probe_entry(entry_id: str) -> dict[str, Any]:
    """A probe connection no module knows: one read, write and delete operation, one event."""

    def operation(name: str, effect: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "name": name,
            "version": 1,
            "title": {"de": name, "en": name},
            "via": "tools",
            "effect": effect,
            "retry": "safe" if effect == "read" else "at_most_once",
            "input_schema": {"type": "object"},
            "output_schema": {"type": "object"},
            "data_class_max": "internal" if effect == "read" else "personal",
            "rights_check": "server",
        }
        if effect != "read":
            body["resource"] = {"type": "item", "id_field": "item_id"}
            body["rights_check"] = "server_and_check_access"
        return body

    return _rehash(
        {
            "id": entry_id,
            "provider": "probe",
            "version": "0.1.0",
            "kind": "mcp",
            "state": "running",
            "trust": "addon",
            "title": {"de": "Probe-Anbindung", "en": "Probe connection"},
            "address": "http://probe-mcp:8000/mcp",
            "audience": "mcp-probe-" + entry_id.replace(".", "-")[:40],
            "identity": ["person"],
            "operations": [
                operation("probe_read", "read"),
                operation("probe_write", "write"),
                operation("probe_delete", "delete"),
            ],
            "events": [
                {
                    "name": "probe.changed",
                    "version": 1,
                    "title": {"de": "Geändert", "en": "Changed"},
                    "payload_schema": {"type": "object"},
                    "data_class_max": "internal",
                }
            ],
        }
    )


def test_studio_keeps_no_schema_of_its_own() -> None:
    """V-10 step 8: the schema lives in the kit; Studio reads with the kit's reader."""
    assert not OLD_SCHEMA.exists()
    assert FORMAT == SERVICES_FORMAT


def test_example_catalogue_is_valid() -> None:
    catalogue = _load(_example())
    by_id = {s.id: s for s in catalogue.services}
    assert _example()["format"] == FORMAT
    assert {"paperless.documents", "qdrant.collections", "flow.runs", "studio"} == set(by_id)
    paperless = by_id["paperless.documents"]
    assert paperless.connectable
    assert paperless.origin == ORIGIN
    assert paperless.provider == "paperless"
    assert paperless.content_hash == _example()["services"][0]["content_hash"]
    assert paperless.max_class is DataClass.CONFIDENTIAL
    # Every declared operation with its effect and data class (PLT-45-A1, STU-01-A1).
    assert [(o.name, o.effect, o.data_class) for o in paperless.operations] == [
        ("search_documents", "read", DataClass.CONFIDENTIAL),
        ("add_note", "write", DataClass.CONFIDENTIAL),
        ("delete_note", "delete", DataClass.INTERNAL),
    ]
    assert [e.name for e in paperless.events] == ["document.added"]
    # The core profile keeps its provider in the origin.
    assert by_id["qdrant.collections"].origin == "platform:core:rag/qdrant.collections@0.5.0"
    # REST APIs and user interfaces are listed but never become connectors.
    for name in ("flow.runs", "studio"):
        assert not by_id[name].connectable, name
        assert by_id[name].reason, name


def test_a_new_entry_needs_no_studio_change() -> None:
    """PLT-49-A1: an id no module knows is read like every other entry."""
    document = _example()
    document["services"].append(probe_entry("probe-7f3a.items"))
    probe = next(s for s in _load(document).services if s.id == "probe-7f3a.items")
    assert probe.connectable
    assert probe.origin == "platform:probe/probe-7f3a.items@0.1.0"
    assert {o.effect for o in probe.operations} == {"read", "write", "delete"}
    assert probe.max_class is DataClass.PERSONAL


def test_a_stopped_entry_is_listed_but_not_connectable() -> None:
    document = _example()
    document["services"][0] = _rehash({**document["services"][0], "state": "stopped"})
    paperless = _load(document).services[0]
    assert not paperless.connectable
    assert paperless.reason


def test_studios_own_builder_entry_is_listed_but_never_offered() -> None:
    """The add-on's entry studio.builder describes Studio; it is no source of its apps."""
    document = _example()
    own = probe_entry("studio.builder") | {
        "provider": "papaia-studio",
        "audience": "papaia-studio-builder-mcp",
        "address": "http://papaia-studio-builder-mcp:8090/mcp",
    }
    document["services"].append(_rehash(own))
    builder = next(s for s in _load(document).services if s.id == "studio.builder")
    assert not builder.connectable
    assert builder.reason == "Studio's own entry; it is no source for Studio's apps."
    # The same entry from any other provider would be offered.
    assert dataclasses.replace(builder, provider="probe").connectable


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(format="papaia.platform-services/2"),
        lambda d: d["services"][0].update(title={"de": "Anders", "en": "Other"}),  # stale hash
        lambda d: d["services"][0].update(extra=True),
        lambda d: _rehash(d["services"][0]).pop("audience"),  # mcp needs an audience
        lambda d: d["services"].append(dict(d["services"][0])),  # duplicate id
        lambda d: d.update(addon="paperless"),  # unknown field of the earlier draft
    ],
)
def test_invalid_catalogues_are_refused(mutate: Any) -> None:
    document = _example()
    mutate(document)
    with pytest.raises(ValueError):
        _load(document)


def test_unreadable_and_oversized_files_are_refused() -> None:
    with pytest.raises(ValueError, match="not JSON"):
        load_catalogue(b"{")
    with pytest.raises(ValueError, match="larger than"):
        load_catalogue(b" " * (1024 * 1024 + 1))


def test_origin_notation() -> None:
    assert parse_origin(ORIGIN) == ("paperless", "paperless.documents", "0.2.0")
    assert parse_origin("platform:core:rag/qdrant.collections") == (
        "core:rag",
        "qdrant.collections",
        None,
    )
    bad_origins = ("registry:x", "platform:Paper/x", "platform:a/b@ver sion", "platform:x:y/z")
    for bad in (None, "", *bad_origins):
        assert parse_origin(bad) is None
    assert origin_matches("platform:paperless", ORIGIN)
    assert origin_matches("platform:paperless/paperless.documents", ORIGIN)
    assert not origin_matches("platform:paperless/other", ORIGIN)
    assert not origin_matches("platform:paper", ORIGIN)
    assert not origin_matches("platform:paperless/paperless.documents@0.2.0", ORIGIN)
    assert not origin_matches("platform:paperless", None)
    assert origin_matches("platform:core:rag", "platform:core:rag/qdrant.collections@0.5.0")


@pytest.mark.parametrize(
    ("origin", "auth_mode", "kind", "problem"),
    [
        ("platform:paperless/paperless.documents@0.2.0", "token_exchange", "rfc8693", None),
        ("platform:paperless/paperless.documents", "gateway_sts", None, "auth_mode"),
        ("platform:paperless/paperless.documents", "legacy_passthrough", None, "auth_mode"),
        ("platform:paperless/paperless.documents", "service_view", None, "auth_mode"),
        (
            "platform:paperless/paperless.documents",
            "token_exchange",
            "entra_obo",
            "token_exchange.kind",
        ),
        ("platform:paperless/paperless.documents", "token_exchange", None, "token_exchange.kind"),
        # Hand-registered connectors keep every mode (with the policy's own limits).
        (None, "legacy_passthrough", None, None),
        ("", "gateway_sts", None, None),
        ("manual:paperless", "gateway_sts", None, None),
    ],
)
def test_platform_connections_read_only_with_the_exchanged_token(
    origin: str | None, auth_mode: str, kind: str | None, problem: str | None
) -> None:
    assert platform_auth_problem(origin, auth_mode, kind) == problem


def test_connector_proposal_carries_no_tools_and_names_the_owner() -> None:
    service = next(s for s in _load(_example()).services if s.id == "paperless.documents")
    body = connector_proposal(
        service,
        name="paperless",
        token_endpoint="https://auth.example.test/realms/p/protocol/openid-connect/token",
        client_id="papaia-studio-gateway",
        client_secret_ref="env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
        data_owner="group:paperless-admin",
    )
    assert "tools" not in body
    assert body["url"] == "http://paperless-mcp:8000/mcp"
    assert body["auth_mode"] == "token_exchange"
    assert body["audience"] == body["token_exchange"]["audience"] == "mcp-paperless"
    assert body["origin"] == ORIGIN
    assert body["data_owner"] == "group:paperless-admin"
    assert body["knowledge_source"] == "paperless.documents"
    assert body["context_assertion"] == "send"
    flow = next(s for s in _load(_example()).services if s.id == "flow.runs")
    with pytest.raises(ValueError):
        connector_proposal(
            flow, name="f", token_endpoint="t", client_id="c", client_secret_ref="r", data_owner="x"
        )


def _catalog(origin: str | None, *, missing: bool = False) -> CatalogView:
    tools = [ToolEntry("search_documents", DataClass.INTERNAL)]
    connector = ConnectorEntry.of("paperless", tools, origin=origin, source_missing=missing)
    return CatalogView.of([connector], [], [])


def _decide(
    manifest: Manifest, catalog: CatalogView, now: datetime, kills: KillSwitchSet
) -> ReasonCode:
    call: CallRequest = _call(SEARCH, arguments={"tag": "purchasing", "limit": 10})
    decision = evaluate(
        _user(), _release(manifest), catalog, call, load_preset(), now=now, kill_switches=kills
    )
    return decision.reason_code


def test_source_kill_switch_stops_connectors_of_that_origin(
    make_manifest: Any, now: datetime
) -> None:
    manifest = make_manifest(
        PERMS, reach="team", spec={"store": STORE}, metadata={"retention_days": 30}
    )
    for target, killed in (
        ("platform:paperless", True),
        ("platform:paperless/paperless.documents", True),
        ("platform:qdrant", False),
    ):
        kills = KillSwitchSet.of([KillSwitch("acme", KillLevel.SOURCE, target)])
        reason = _decide(manifest, _catalog(ORIGIN), now, kills)
        assert (reason is ReasonCode.KILLED) is killed, target
    # A connector registered by hand has no origin and is never hit by a source switch.
    kills = KillSwitchSet.of([KillSwitch("acme", KillLevel.SOURCE, "platform:paperless")])
    assert _decide(manifest, _catalog(None), now, kills) is not ReasonCode.KILLED
    assert (
        kills.match(tenant="acme", app_id="a", release_id="r", owners=(), scope=parse_scope(SEARCH))
        is None
    )


def test_missing_source_refuses_every_call(make_manifest: Any, now: datetime) -> None:
    manifest = make_manifest(
        PERMS, reach="team", spec={"store": STORE}, metadata={"retention_days": 30}
    )
    reason = _decide(manifest, _catalog(ORIGIN, missing=True), now, KillSwitchSet())
    assert reason is ReasonCode.SOURCE_MISSING
    assert _decide(manifest, _catalog(ORIGIN), now, KillSwitchSet()) is ReasonCode.OK


def test_entry_fields_default_to_no_origin() -> None:
    entry = ConnectorEntry.of("x", [])
    assert entry.origin is None and entry.source_missing is False
    assert dataclasses.replace(entry, source_missing=True).source_missing


def test_a_source_of_the_core_is_named_and_stopped_like_one_of_an_add_on() -> None:
    qdrant = next(s for s in _load(_example()).services if s.id == "qdrant.collections")
    assert qdrant.connectable
    assert qdrant.origin == "platform:core:rag/qdrant.collections@0.5.0"
    assert parse_origin(qdrant.origin) == ("core:rag", "qdrant.collections", "0.5.0")
    for target in ("platform:core:rag", "platform:core:rag/qdrant.collections"):
        assert is_source_target(target)
        assert origin_matches(target, qdrant.origin)
    for target in ("platform:core", "platform:rag", "platform:core:knowledge-map"):
        assert not origin_matches(target, qdrant.origin)
    assert not is_source_target("platform:core:")


def test_every_reason_has_a_code_and_a_sentence() -> None:
    entry = _example()["services"][0]

    def code(**changes: Any) -> str | None:
        service = service_from_entry({**entry, **changes})
        reason = service.reason_code
        assert service.reason == (None if reason is None else REASONS[reason])
        assert service.connectable is (reason is None)
        return reason

    assert code() is None
    assert {
        code(provider="papaia-studio"),
        code(kind="rest"),
        code(state="stopped"),
        code(identity=["service"]),
        code(address=None),
    } == set(REASONS)
