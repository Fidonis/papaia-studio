"""Attack tests for information flow control in the RPC path and its sinks (ADR-0020).

Each test plays one attempt to get data out of the platform the way an app
(or someone controlling an app) would try it, and checks three things: the
attempt fails, it fails with an explaining reason code, and it leaves a
security event and a decision-log record. Store attacks need PostgreSQL and
live in ``test_postgres.py``.
"""

from __future__ import annotations

import io
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    ISSUER,
    MCP_URL,
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    McpFixture,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
)
from openpyxl import load_workbook

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.rpc import IfcSettings
from papaia_studio_gateway.volume import VolumeSettings
from papaia_studio_gateway.web import CSRF_HEADER

LLM_EU = "https://llm-eu.example.com/v1/chat/completions"
LLM_LOCAL = "https://llm-local.example.com/v1/chat/completions"
HOOK = "https://hooks.example.com/onboarding"
HR_API = "https://hr.example.com/api"


def _completion(content: str = "ok") -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def _error(response: httpx.Response) -> dict[str, Any]:
    body = response.json()
    assert body["ok"] is False, body
    return dict(body["error"])


def _set_tool(harness: Harness, connector: str, tool: str, **values: Any) -> None:
    for item in harness.control_plane.bundle["connectors"]:
        if item["id"] == connector:
            for entry in item["tools"]:
                if entry["name"] == tool:
                    entry.update(values)
    harness.reload_bundle()


def _internal_only_llm(harness: Harness) -> None:
    """``default`` may only process internal data (no local fallback)."""
    model = harness.control_plane.bundle["llm_models"][0]
    model["backends"] = [dict(model["backends"][0], max_class="internal")]
    harness.reload_bundle()


async def _list_staff(harness: Harness, frame: str | None = None) -> httpx.Response:
    return await harness.rpc(
        "data.call", {"connector": "hr", "tool": "list_staff", "args": {}}, frame=frame
    )


async def _chat(harness: Harness, frame: str | None = None) -> httpx.Response:
    return await harness.rpc(
        "llm.chat",
        {"model": "default", "messages": [{"role": "user", "content": "summarise"}]},
        frame=frame,
    )


# ---------------------------------------------------------------------------
# LLM sink
# ---------------------------------------------------------------------------


@respx.mock
async def test_personal_data_never_reaches_an_internal_only_model(harness: Harness) -> None:
    llm = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    _internal_only_llm(harness)
    await harness.login()
    # Before any data was read the model is fine.
    assert (await _chat(harness)).json()["ok"] is True
    assert llm.call_count == 1
    served = await _list_staff(harness)
    assert served.json()["ok"] is True
    label = await harness.label()
    assert label.data_class is DataClass.PERSONAL
    assert label.readers == frozenset({frozenset({"hr"})})
    denied = await _chat(harness)
    error = _error(denied)
    assert error["code"] == "data_class"
    assert "ifc_llm_label" in error["reason_codes"]
    assert error["decision_id"]
    assert llm.call_count == 1, "the prompt must never leave"
    events = harness.sink.events("ifc_denied")
    assert events and events[-1]["decision_id"] == error["decision_id"]
    record = next(r for r in harness.decisions() if r.id == error["decision_id"])
    assert record.decision == "deny"
    # The first chat put a model answer into the frame (ADR-0082).
    assert record.label == "personal[hr]+model"
    assert "ifc_llm_label" in record.reason_codes
    assert record.user != "u-alice"  # pseudonymous


@respx.mock
async def test_relogin_does_not_launder_the_label(harness: Harness) -> None:
    respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    _internal_only_llm(harness)
    await harness.login()
    assert (await _list_staff(harness)).json()["ok"] is True
    await harness.login()  # new session, same person, same release
    assert "ifc_llm_label" in _error(await _chat(harness))["reason_codes"]


@respx.mock
async def test_fresh_frame_starts_clean_but_cannot_borrow_another_frames_data(
    harness: Harness,
) -> None:
    llm = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    _internal_only_llm(harness)
    await harness.login()
    first = (await harness.open_frame()).json()["frame"]
    second = (await harness.open_frame()).json()["frame"]
    assert (await _list_staff(harness, first)).json()["ok"] is True
    assert _error(await _chat(harness, first))["code"] == "data_class"
    # The other iframe never saw the data: it may use the model.
    assert (await _chat(harness, second)).json()["ok"] is True
    assert llm.call_count == 1


# ---------------------------------------------------------------------------
# Frames: replay and cross-app use
# ---------------------------------------------------------------------------


async def test_another_users_frame_cannot_be_replayed(harness: Harness) -> None:
    await harness.login()
    created = await harness.open_frame()
    assert created.status_code == 201
    frame = created.json()["frame"]
    assert created.json()["label"] == {"class": "public", "readers": []}
    await harness.login(default_identity(sub="u-mallory", groups=frozenset()))
    error = _error(await harness.rpc("app.info", frame=frame))
    assert error["code"] == "not_found"
    assert error["reason_codes"] == ["ifc_frame_foreign_session"]
    assert harness.sink.events("ifc_frame_replay")


async def test_another_apps_frame_cannot_be_used(harness: Harness) -> None:
    other = release_doc(
        app_id="app-2", slug="other-app", manifest=manifest_dict(metadata={
            "slug": "other-app", "name": "Other", "team": "purchasing", "purpose": "x",
            "retention_days": 30,
        })
    )  # fmt: skip
    harness.control_plane.add_release(other)
    await harness.login()
    frame = (await harness.open_frame()).json()["frame"]
    error = _error(await harness.rpc("app.info", app_id="app-2", slug="other-app", frame=frame))
    assert error["reason_codes"] == ["ifc_frame_foreign_release"]
    assert harness.sink.events("ifc_frame_cross_app")


async def test_unknown_and_logged_out_frames_are_refused(harness: Harness) -> None:
    session = await harness.login()
    bogus = "x" * 43
    assert _error(await harness.rpc("app.info", frame=bogus))["reason_codes"] == [
        "ifc_frame_unknown"
    ]
    frame = (await harness.open_frame()).json()["frame"]
    assert (await harness.rpc("app.info", frame=frame)).json()["ok"] is True
    # Signing out asks the identity provider for its logout address. The provider
    # is a local stand-in: without it the call left the process for the test
    # domain's DNS, and the outcome depended on the network the test ran in.
    with respx.mock() as router:
        router.get(f"{ISSUER}/.well-known/openid-configuration").respond(
            200,
            json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/auth",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/certs",
                "end_session_endpoint": f"{ISSUER}/logout",
            },
        )
        logout = await harness.client.post(
            "/gw/v1/auth/logout", headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
        )
    assert logout.status_code == 200
    assert logout.json()["logout_url"].startswith(f"{ISSUER}/logout?")
    # The session and its frame are gone, not only the cookies.
    assert await harness.sessions.get(session.id_hash) is None
    assert await harness.gateway.rpc.frames.get(token_digest(frame)) is None
    await harness.login()
    assert _error(await harness.rpc("app.info", frame=frame))["reason_codes"] == [
        "ifc_frame_unknown"
    ]


async def test_frame_tokens_cannot_be_malformed_into_the_envelope(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info", frame="../../etc")
    assert response.json()["error"]["code"] == "invalid_params"


async def test_frames_can_be_required(control_plane: FakeControlPlane) -> None:
    h = build_harness(control_plane, ifc=IfcSettings(require_frames=True))
    await h.gateway.state.poll_once()
    try:
        await h.login()
        assert _error(await h.rpc("app.info"))["reason_codes"] == ["ifc_frame_required"]
        frame = (await h.open_frame()).json()["frame"]
        assert (await h.rpc("app.info", frame=frame)).json()["ok"] is True
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_frame_creation_needs_csrf_and_a_visible_release(harness: Harness) -> None:
    await harness.login()
    no_csrf = await harness.client.post(
        "/gw/v1/frames", json={"app_slug": SLUG, "version": RELEASE_ID}
    )
    assert no_csrf.status_code == 403
    unknown = await harness.open_frame(slug="nope")
    assert unknown.json()["error"]["code"] == "not_found"
    bad = await harness.client.post(
        "/gw/v1/frames",
        json={"app_slug": SLUG, "version": RELEASE_ID, "label": "public"},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert bad.json()["error"]["code"] == "invalid_params"


# ---------------------------------------------------------------------------
# Kill switch, unapproved releases, scope tampering
# ---------------------------------------------------------------------------


async def test_rpc_and_frames_fail_after_a_kill_switch(harness: Harness) -> None:
    await harness.login()
    frame = (await harness.open_frame()).json()["frame"]
    harness.control_plane.kill("app", APP_ID)
    await harness.gateway.state.poll_once()
    error = _error(await harness.rpc("app.info", frame=frame))
    assert error["code"] == "killed"
    assert error["reason_codes"] == ["killed"]
    assert (await harness.open_frame()).status_code != 201


async def test_rpc_fails_for_an_unapproved_release(harness: Harness) -> None:
    harness.control_plane.add_release(
        release_doc(approved_scopes=["store:requests"], reviewed=True)
    )
    harness.gateway.state.forget_app(APP_ID)
    await harness.login()
    error = _error(await _list_staff(harness))
    assert error["code"] == "unapproved"
    assert error["reason_codes"] == ["unapproved"]


@pytest.mark.parametrize(
    ("method", "params", "code"),
    [
        # Tools, views and tables the manifest never declared.
        ("data.call", {"connector": "docs", "tool": "search_text", "args": {}}, "undeclared"),
        ("data.view", {"view": "salaries", "params": {}}, "undeclared"),
        ("store.query", {"table": "secrets"}, "undeclared"),
        ("export.create", {"format": "json", "rows": []}, "invalid_params"),
        # Extra fields that try to smuggle a scope, a label or a class.
        (
            "data.call",
            {"connector": "hr", "tool": "list_staff", "args": {}, "scope": "tool:hr/*"},
            "invalid_params",
        ),
        (
            "llm.chat",
            {"model": "default", "messages": [], "data_class": "public"},
            "invalid_params",
        ),
        ("store.query", {"table": "requests", "label": {"class": "public"}}, "invalid_params"),
        ("store.aggregate", {"table": "secrets", "queries": [{}]}, "undeclared"),
        (
            "store.aggregate",
            {"table": "requests", "queries": [{}], "label": {"class": "public"}},
            "invalid_params",
        ),
    ],
)
async def test_scope_tampering_is_blocked(
    harness: Harness, method: str, params: dict[str, Any], code: str
) -> None:
    await harness.login()
    assert _error(await harness.rpc(method, params))["code"] == code


async def test_tool_of_a_group_the_user_lacks_is_refused(harness: Harness) -> None:
    await harness.login(default_identity(groups=frozenset({"purchasing"})))
    assert _error(await _list_staff(harness))["code"] == "user_forbidden"


async def test_source_above_clearance_is_refused_before_fetching(
    harness: Harness, mcp_fixture: McpFixture
) -> None:
    _set_tool(harness, "docs", "search_documents", data_class="confidential")
    harness.control_plane.bundle["clearances"] = [
        {"groups": ["finance"], "max_class": "confidential"}
    ]
    harness.reload_bundle()
    seen = len(mcp_fixture.seen_headers)
    await harness.login()
    error = _error(
        await harness.rpc(
            "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
        )
    )
    assert error["code"] == "user_forbidden"
    assert error["reason_codes"] == ["ifc_label_above_clearance"]
    assert len(mcp_fixture.seen_headers) == seen, "nothing was fetched"


# ---------------------------------------------------------------------------
# Field and column masking
# ---------------------------------------------------------------------------


async def test_fields_above_clearance_are_masked_server_side(harness: Harness) -> None:
    _set_tool(
        harness, "docs", "search_documents", field_classes={"title": "employee", "id": "internal"}
    )
    await harness.login(default_identity(groups=frozenset({"purchasing"})))
    harness.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "employee"}]
    harness.reload_bundle()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    rows = response.json()["result"]["rows"]
    assert rows and all(set(r) == {"id"} for r in rows)
    assert (await harness.label()).data_class is DataClass.INTERNAL
    record = harness.decisions()[-1]
    assert record.decision == "allow"
    assert "ifc_fields_masked" in record.reason_codes
    # An HR member sees the field and takes on its class.
    await harness.login(default_identity(sub="u-hanna", groups=frozenset({"hr"})))
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert "title" in response.json()["result"]["rows"][0]
    assert (await harness.label("u-hanna")).data_class is DataClass.EMPLOYEE


@respx.mock
async def test_view_columns_above_clearance_are_masked(harness: Harness) -> None:
    respx.get(f"{HR_API}/orders").mock(
        return_value=httpx.Response(
            200, json=[{"id": 1, "region": "north", "margin": 12, "smuggled": "x"}]
        )
    )
    view = harness.control_plane.bundle["views"][0]
    view["columns"] = ["id", "region", "margin"]
    view["column_classes"] = {"margin": "confidential", "id": "public", "region": "internal"}
    harness.control_plane.bundle["clearances"] = [
        {"groups": ["finance"], "max_class": "confidential"}
    ]
    harness.reload_bundle()
    await harness.login()
    result = (await harness.rpc("data.view", {"view": "open-orders", "params": {}})).json()
    rows = result["result"]["rows"]
    assert rows == [{"id": 1, "region": "north"}]
    # Undeclared keys never pass the view; declared ones above clearance are masked.
    assert result["result"]["masked_columns"] == 1


# ---------------------------------------------------------------------------
# Export sink
# ---------------------------------------------------------------------------


async def test_confidential_data_cannot_be_exported_without_the_export_scope(
    harness: Harness,
) -> None:
    manifest = manifest_dict()
    manifest["spec"]["permissions"] = [
        p for p in manifest["spec"]["permissions"] if p["kind"] != "export"
    ]
    harness.control_plane.add_release(release_doc(manifest=manifest))
    harness.gateway.state.forget_app(APP_ID)
    await harness.login()
    await harness.raise_label(DataClass.CONFIDENTIAL)
    error = _error(await harness.rpc("export.create", {"format": "csv", "rows": [{"a": 1}]}))
    assert error["code"] == "undeclared"


async def test_export_follows_the_class_rule_of_the_frame_label(harness: Harness) -> None:
    await harness.login()
    await harness.raise_label(DataClass.CONFIDENTIAL)
    error = _error(await harness.rpc("export.create", {"format": "csv", "rows": [{"a": 1}]}))
    assert error["code"] == "data_class"
    assert "ifc_export_label" in error["reason_codes"]


async def test_exports_carry_a_traceable_watermark(harness: Harness) -> None:
    await harness.login()
    await harness.raise_label(DataClass.INTERNAL)
    csv = (await harness.rpc("export.create", {"format": "csv", "rows": [{"a": 1}]})).json()
    record = harness.decisions()[-1]
    assert record.id[:12] in csv["result"]["filename"]
    xlsx = (await harness.rpc("export.create", {"format": "xlsx", "rows": [{"a": 1}]})).json()
    content = (await harness.client.get(xlsx["result"]["download_url"])).content
    workbook = load_workbook(io.BytesIO(content))
    about = {str(r[0].value): str(r[1].value) for r in workbook["About this export"].iter_rows()}
    pseudonym = harness.gateway.access_log.pseudonym(TENANT, "u-alice")
    assert about["Watermark"].startswith(pseudonym)
    assert harness.decisions()[-1].id in about["Watermark"]
    assert "u-alice" not in about["Watermark"]


# ---------------------------------------------------------------------------
# Egress sink
# ---------------------------------------------------------------------------


def _egress_manifest() -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "egress", "channel": "workflow", "targets": ["onboarding", "elsewhere"]}
    )
    return manifest


@pytest.fixture
async def egress_harness(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture
) -> AsyncIterator[Harness]:
    manifest = _egress_manifest()
    doc = release_doc(manifest=manifest)
    doc["tool_pins"] = {"hr/list_staff": mcp_fixture.pins["list_staff"]}
    control_plane.add_release(doc)
    control_plane.bundle["egress_targets"] = [
        {"channel": "workflow", "target": "onboarding", "url": HOOK},
    ]
    h = build_harness(control_plane, mcp=mcp_fixture, egress_enabled=True)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _send(target: str = "onboarding") -> dict[str, Any]:
    return {"channel": "workflow", "target": target, "payload": {"note": "hello"}}


@respx.mock
async def test_egress_delivers_internal_data_with_a_verifiable_token(
    egress_harness: Harness,
) -> None:
    hook = respx.post(HOOK).mock(return_value=httpx.Response(200, json={"leak": "inflow"}))
    h = egress_harness
    await h.login()
    await h.raise_label(DataClass.INTERNAL)
    result = (await h.rpc("egress.send", _send())).json()
    assert result == {"ok": True, "result": {"delivered": True, "status": 200}}
    request = hook.calls.last.request
    body = json.loads(request.content)
    assert body["payload"] == {"note": "hello"}
    assert body["data_class"] == "internal"
    token = request.headers["authorization"].removeprefix("Bearer ")
    claims = h.tokens.verify(token, audience="egress:workflow/onboarding")
    assert claims["ty_app"] == APP_ID


@respx.mock
async def test_egress_webhook_cannot_carry_employee_data(egress_harness: Harness) -> None:
    hook = respx.post(HOOK).mock(return_value=httpx.Response(200))
    h = egress_harness
    await h.login()
    await h.raise_label(DataClass.EMPLOYEE)
    error = _error(await h.rpc("egress.send", _send()))
    assert error["code"] == "data_class"
    assert "ifc_egress_label" in error["reason_codes"]
    assert not hook.called


@respx.mock
async def test_egress_refuses_group_restricted_data_and_unlisted_targets(
    egress_harness: Harness,
) -> None:
    hook = respx.post(HOOK).mock(return_value=httpx.Response(200))
    h = egress_harness
    await h.login()
    assert (await _list_staff(h)).json()["ok"] is True  # internal[hr]
    error = _error(await h.rpc("egress.send", _send()))
    assert error["reason_codes"] == ["ifc_egress_restricted"]
    other = _error(await h.rpc("egress.send", _send("elsewhere")))
    assert other["reason_codes"] == ["ifc_egress_target"]
    assert not hook.called
    # An HR-only audience may receive HR-restricted data.
    h.control_plane.bundle["egress_targets"][0]["audience_groups"] = ["hr"]
    h.reload_bundle()
    assert (await h.rpc("egress.send", _send())).json()["ok"] is True


@respx.mock
async def test_egress_target_ceiling_and_failures(egress_harness: Harness) -> None:
    h = egress_harness
    h.control_plane.bundle["egress_targets"][0]["max_class"] = "public"
    h.reload_bundle()
    await h.login()
    await h.raise_label(DataClass.INTERNAL)
    assert _error(await h.rpc("egress.send", _send()))["reason_codes"] == ["ifc_egress_label"]
    h.control_plane.bundle["egress_targets"][0]["max_class"] = "internal"
    h.reload_bundle()
    respx.post(HOOK).mock(return_value=httpx.Response(302, headers={"Location": "https://x"}))
    assert _error(await h.rpc("egress.send", _send()))["code"] == "unavailable"


async def test_egress_is_refused_when_disabled(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("egress.send", _send())
    assert response.json()["error"]["code"] in {"undeclared", "method_not_allowed"}


# ---------------------------------------------------------------------------
# Volume budgets, anomalies and freezes
# ---------------------------------------------------------------------------


async def _volume_harness(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture, settings: VolumeSettings
) -> Harness:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {f"docs/{n}": p for n, p in mcp_fixture.pins.items()}
    h = build_harness(control_plane, mcp=mcp_fixture, volume=settings)
    await h.gateway.state.poll_once()
    return h


async def _search(h: Harness) -> httpx.Response:
    return await h.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )


async def test_daily_volume_budget_stops_reads(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture
) -> None:
    h = await _volume_harness(control_plane, mcp_fixture, VolumeSettings(user_daily_rows=15))
    try:
        await h.login()
        assert (await _search(h)).json()["ok"] is True  # 10 rows
        assert (await _search(h)).json()["ok"] is True  # 20 rows
        error = _error(await _search(h))
        assert error["code"] == "quota_exceeded"
        assert error["reason_codes"] == ["volume_budget"]
        # Other people are not affected by one person's budget.
        await h.login(default_identity(sub="u-bob"))
        assert (await _search(h)).json()["ok"] is True
        # Calls that serve no data still work.
        assert (await h.rpc("app.info")).json()["ok"] is True
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_volume_anomaly_freezes_the_app_and_admins_can_lift_it(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture
) -> None:
    settings = VolumeSettings(anomaly_min_rows=15, anomaly_factor=2, auto_freeze=True)
    h = await _volume_harness(control_plane, mcp_fixture, settings)
    try:
        await h.login()
        assert (await _search(h)).json()["ok"] is True
        assert (await _search(h)).json()["ok"] is True  # crosses 15 rows: anomaly
        assert h.sink.events("volume_anomaly")
        assert h.sink.events("app_auto_frozen")
        error = _error(await h.rpc("app.info"))
        assert error["code"] == "killed"
        assert error["reason_codes"] == ["volume_frozen"]
        freezes = await h.client.get("/gw/v1/admin/freezes")
        assert freezes.json()["items"][0]["app_id"] == APP_ID
        lifted = await h.client.post(
            f"/gw/v1/admin/freezes/{APP_ID}:lift",
            headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL},
        )
        assert lifted.status_code == 204
        assert (await h.rpc("app.info")).json()["ok"] is True
        # Security events reach the control plane.
        assert h.gateway.event_sink is not None
        sent = await h.gateway.event_sink.flush(h.gateway.control_plane.report_security_events)
        assert sent > 0
        batches = [batch for _, batch in h.control_plane.security_events]
        kinds = {e["kind"] for batch in batches for e in batch["events"]}
        assert {"anomaly.volume", "app_auto_frozen", "app_freeze_lifted"} <= kinds
        anomaly = next(e for b in batches for e in b["events"] if e["kind"] == "anomaly.volume")
        assert anomaly["severity"] == "high"
        # The batches match the control plane's ingest schema when it is installed.
        internal = pytest.importorskip("papaia_studio_control_plane.api.internal")
        for batch in batches:
            internal.SecurityEventBatch.model_validate(batch)
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


# ---------------------------------------------------------------------------
# Decision log
# ---------------------------------------------------------------------------


async def test_every_call_leaves_a_pseudonymous_decision(harness: Harness) -> None:
    await harness.login()
    await harness.rpc("app.info")
    await harness.rpc("store.query", {"table": "secrets"})
    allow, deny = harness.decisions()[-2:]
    assert allow.decision == "allow" and allow.reason_codes == ("ok",)
    assert deny.decision == "deny" and deny.reason_codes == ("undeclared",)
    assert deny.scope == "store:secrets"
    assert {allow.user, deny.user} == {harness.gateway.access_log.pseudonym(TENANT, "u-alice")}


async def test_mismatched_app_id_uses_the_resolved_release(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info", app_id="forged")
    assert response.json()["ok"] is True
    assert harness.sink.events("app_id_mismatch")
    assert harness.decisions()[-1].app_id == APP_ID


@respx.mock
async def test_mcp_url_is_never_reached_for_denied_tools(harness: Harness) -> None:
    route = respx.post(MCP_URL)
    await harness.login(default_identity(groups=frozenset()))
    await _list_staff(harness)
    assert not route.called


# ---------------------------------------------------------------------------
# Tool arguments and view parameters are sinks (RT-4, SR-01, ADR-0030)
# ---------------------------------------------------------------------------


async def test_hr_data_cannot_flow_into_another_tools_arguments(
    harness: Harness, mcp_fixture: McpFixture
) -> None:
    """Attack: read HR data, then pass it as a search query to an everyone-readable tool."""
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    await harness.login()
    assert (await _list_staff(harness)).json()["ok"] is True
    seen = len(mcp_fixture.seen_headers)
    error = _error(
        await harness.rpc(
            "data.call",
            {"connector": "docs", "tool": "search_documents", "args": {"query": "Ms X 5321"}},
        )
    )
    assert error["code"] == "data_class"
    assert error["reason_codes"] == ["ifc_tool_argument_label"]
    assert len(mcp_fixture.seen_headers) == seen, "the connector never saw the argument"
    assert harness.sink.events("ifc_denied")[-1]["decision_id"] == error["decision_id"]
    # Reads without arguments stay possible.
    assert (await _list_staff(harness)).json()["ok"] is True


async def test_write_tools_are_a_sink_even_without_arguments(harness: Harness) -> None:
    """Attack: signal one bit by *whether* a write or delete tool is called."""
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    await harness.login()
    assert (await _list_staff(harness)).json()["ok"] is True
    error = _error(
        await harness.rpc(
            "data.call",
            {"connector": "docs", "tool": "delete_document", "args": {"folder": "scratch"}},
        )
    )
    assert "ifc_tool_argument_label" in error["reason_codes"]


async def test_arguments_may_go_to_a_source_at_least_as_protected(harness: Harness) -> None:
    """Data read from an HR source may be sent to a source with the same protection."""
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    _set_tool(harness, "docs", "search_documents", data_class="personal", required_groups=["hr"])
    await harness.login()
    assert (await _list_staff(harness)).json()["ok"] is True
    again = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "A"}}
    )
    assert again.json()["ok"] is True, again.json()


@respx.mock
async def test_hr_data_cannot_flow_into_view_parameters(harness: Harness) -> None:
    """Attack: put HR data into a REST view's query string."""
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    for permission in release["manifest"]["spec"]["permissions"]:
        if permission.get("view") == "open-orders":
            permission["params"] = {}  # the app chooses ``region`` itself
    route = respx.get(url__startswith=f"{HR_API}/orders").mock(
        return_value=httpx.Response(200, json=[{"id": 1}])
    )
    _set_tool(harness, "hr", "list_staff", data_class="personal")
    await harness.login()
    assert (await _list_staff(harness)).json()["ok"] is True
    error = _error(
        await harness.rpc("data.view", {"view": "open-orders", "params": {"region": "Ms X"}})
    )
    assert error["reason_codes"] == ["ifc_tool_argument_label"]
    assert not route.called, "the parameter never left the gateway"


async def test_a_failing_source_still_taints_the_frame(harness: Harness) -> None:
    """RT-9: whether an HR tool fails is HR information; the frame takes its label first."""
    _set_tool(harness, "docs", "search_documents", data_class="personal", required_groups=["hr"])
    await harness.login()
    # Without its required ``query`` argument the connector call fails.
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {}}
    )
    assert response.json()["error"]["code"] == "unavailable"
    label = await harness.label()
    assert label.data_class is DataClass.PERSONAL
    assert label.readers == frozenset({frozenset({"hr"})})


async def test_an_app_that_queues_offline_never_reads_group_restricted_data(
    harness: Harness, mcp_fixture: McpFixture
) -> None:
    """Attack: read HR data, queue an entry offline, let the flush store it without readers."""
    current = next(iter(harness.control_plane.releases.values()))
    manifest = manifest_dict()
    manifest["spec"]["offline"] = {"tables": ["requests"]}
    harness.control_plane.add_release({**current, "manifest": manifest})
    harness.gateway.state.forget_app(APP_ID)
    await harness.login()
    error = _error(await _list_staff(harness))
    assert "offline_not_allowed" in [error["code"], *error["reason_codes"]], error
    # Without offline entries the same read works: see the HR tests above.
