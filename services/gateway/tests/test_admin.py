"""Decision log, access simulator and freeze administration (ADR-0020)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from gateway_testkit import APP_ID, PUBLIC_URL, RELEASE_ID, SLUG, TENANT, Harness, default_identity

from papaia_studio_gateway.web import CSRF_HEADER


def _headers(h: Harness) -> dict[str, str]:
    return {CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL}


async def _simulate(h: Harness, **body: Any) -> Any:
    payload = {"app_slug": SLUG, "version": RELEASE_ID, **body}
    return await h.client.post("/gw/v1/admin/simulate", json=payload, headers=_headers(h))


async def test_decision_log_is_searchable_by_pseudonym_only(harness: Harness) -> None:
    await harness.login(default_identity(sub="u-erin", roles=frozenset({"employee"})))
    await harness.rpc("store.query", {"table": "secrets"})
    forbidden = await harness.client.get("/gw/v1/admin/decisions")
    assert forbidden.status_code == 403
    assert harness.sink.events("admin_forbidden")
    await harness.login(default_identity(sub="u-ivy", roles=frozenset({"iso"})))
    response = await harness.client.get(
        "/gw/v1/admin/decisions", params={"user_sub": "u-erin", "decision": "deny"}
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["reason_codes"] == ["undeclared"]
    assert item["user"] == harness.gateway.access_log.pseudonym(TENANT, "u-erin")
    assert "u-erin" not in response.text
    assert harness.sink.events("decision_log_read")[-1]["filtered_user"] is True
    by_id = await harness.client.get("/gw/v1/admin/decisions", params={"decision_id": item["id"]})
    assert [i["id"] for i in by_id.json()["items"]] == [item["id"]]
    bad = await harness.client.get("/gw/v1/admin/decisions", params={"since": "yesterday"})
    assert bad.status_code == 400
    naive = await harness.client.get("/gw/v1/admin/decisions", params={"since": "2026-01-01T00:00"})
    assert naive.status_code == 400
    token = await harness.client.get("/gw/v1/admin/decisions", params={"page_token": "%%"})
    assert token.status_code == 400


async def test_simulator_explains_tool_access(harness: Harness) -> None:
    await harness.login()  # platform_admin
    outsider = await _simulate(
        harness, scope="tool:hr/list_staff:read", subject={"groups": ["purchasing"]}
    )
    assert outsider.status_code == 200, outsider.text
    body = outsider.json()
    assert body["allow"] is False
    assert body["reason_codes"][0] == "user_forbidden"
    assert body["app_id"] == APP_ID
    assert "class" in body["app_ceiling"]
    member = (
        await _simulate(harness, scope="tool:hr/list_staff:read", subject={"groups": ["hr"]})
    ).json()
    assert member == {**member, "allow": True, "reason_codes": ["ok"]}


async def test_simulator_explains_llm_and_clearance(harness: Harness) -> None:
    harness.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "employee"}]
    harness.reload_bundle()
    await harness.login()
    special = (
        await _simulate(
            harness, scope="llm:default:data", subject={"groups": []}, label_class="special"
        )
    ).json()
    assert special["allow"] is True  # routed to the local backend
    assert "route_llm_local_only" in " ".join(special["obligations"])
    view = (
        await _simulate(harness, scope="view:staff-list", subject={"groups": ["purchasing"]})
    ).json()
    assert view["allow"] is False
    assert "ifc_label_above_clearance" in view["reason_codes"]
    assert view["clearance"] == "internal"


async def test_simulator_input_is_validated(harness: Harness) -> None:
    await harness.login()
    assert (await _simulate(harness, scope="nonsense!", subject={})).status_code == 400
    assert (await _simulate(harness, scope="tool:a/b:read", subject={}, extra=1)).status_code == 400
    unknown = await harness.client.post(
        "/gw/v1/admin/simulate",
        json={"app_slug": "nope", "version": "r", "scope": "store:x", "subject": {}},
        headers=_headers(harness),
    )
    assert unknown.status_code == 404
    no_csrf = await harness.client.post(
        "/gw/v1/admin/simulate",
        json={"app_slug": SLUG, "version": RELEASE_ID, "scope": "store:x", "subject": {}},
    )
    assert no_csrf.status_code == 403


async def test_freeze_administration_needs_rights_and_step_up(harness: Harness) -> None:
    await harness.login(default_identity(roles=frozenset({"auditor"})))
    assert (await harness.client.get("/gw/v1/admin/freezes")).json() == {"items": []}
    lift = await harness.client.post(
        f"/gw/v1/admin/freezes/{APP_ID}:lift", headers=_headers(harness)
    )
    assert lift.status_code == 403  # auditors read, they do not act
    await harness.login()
    missing = await harness.client.post(
        f"/gw/v1/admin/freezes/{APP_ID}:lift", headers=_headers(harness)
    )
    assert missing.status_code == 404
    harness.client.cookies.clear()
    assert (await harness.client.get("/gw/v1/admin/freezes")).status_code == 401


async def test_simulator_agrees_with_real_enforcement(harness: Harness) -> None:
    """RT-8: the simulator runs the real gates, so it cannot contradict a real call."""
    for item in harness.control_plane.bundle["connectors"]:
        if item["id"] == "docs":
            item["tools"][0].update(data_class="confidential", field_classes={"id": "internal"})
        if item["id"] == "hr":
            item["tools"][0].update(data_class="personal")
    harness.control_plane.bundle["clearances"] = [
        {"groups": ["finance"], "max_class": "confidential"}
    ]
    harness.reload_bundle()
    matrix: list[tuple[str, dict[str, Any], frozenset[str]]] = [
        ("tool:docs/search_documents:read", {"query": "q"}, frozenset({"purchasing"})),
        ("tool:docs/search_documents:read", {"query": "q"}, frozenset({"finance"})),
        ("tool:hr/list_staff:read", {}, frozenset({"hr"})),
        ("tool:hr/list_staff:read", {}, frozenset({"purchasing"})),
    ]
    roles = frozenset({"employee"})
    for scope, args, groups in matrix:
        await harness.login()  # an administrator asks first
        simulated = (
            await _simulate(
                harness, scope=scope, subject={"groups": sorted(groups), "roles": sorted(roles)}
            )
        ).json()
        await harness.login(default_identity(sub="u-sim", groups=groups, roles=roles))
        connector, tool = scope.split(":")[1].split("/")
        real = (
            await harness.rpc("data.call", {"connector": connector, "tool": tool, "args": args})
        ).json()
        assert simulated["allow"] is real["ok"], (scope, groups, simulated, real)
        if real["ok"] and simulated["notes"]:
            assert "ifc_fields_masked" in simulated["notes"]


async def test_simulator_takes_an_optional_subject_and_explains_sinks(harness: Harness) -> None:
    await harness.login()
    stored = (
        await _simulate(harness, scope="store:requests", subject={"sub": "u-alice", "groups": []})
    ).json()
    assert "ifc_rows_withheld" in stored["notes"]
    tainted = (
        await _simulate(
            harness,
            scope="tool:docs/search_documents:read",
            subject={"groups": ["hr"]},
            label_class="personal",
        )
    ).json()
    assert "ifc_tool_argument_label" in tainted["notes"]


async def test_suite_refuses_the_person_filter_without_the_auditor_role(harness: Harness) -> None:
    """PLT-64-A1: in the papaia stack only ``papaia-auditor`` may filter the log by person.

    Dora (``platform_admin``, no ``auditor``) and the helpdesk get the person
    filter refused with a module code, in both spellings; the answer names
    nobody. Without a person filter the log stays readable, pseudonymous.
    """
    harness.gateway.config = replace(harness.gateway.config, suite=True)
    await harness.login(default_identity(sub="u-erin", roles=frozenset({"employee"})))
    await harness.rpc("store.query", {"table": "secrets"})
    pseudonym = harness.gateway.access_log.pseudonym(TENANT, "u-erin")
    for roles in ({"platform_admin"}, {"helpdesk"}, {"iso", "dpo"}):
        await harness.login(default_identity(sub="u-dora", roles=frozenset(roles)))
        for params in ({"user_sub": "u-erin"}, {"user": pseudonym}):
            refused = await harness.client.get("/gw/v1/admin/decisions", params=params)
            assert refused.status_code == 403, (roles, params)
            body = refused.json()
            assert body["module_code"] == "STUDIO-AUDIT-001"
            assert body["code"] == "person_filter_refused"
            assert "u-erin" not in refused.text and pseudonym not in refused.text
            assert refused.headers["cache-control"] == "no-store"
        event = harness.sink.events("person_filter_refused")[-1]
        assert "u-erin" not in str(event) and "u-dora" not in str(event)
        unfiltered = await harness.client.get("/gw/v1/admin/decisions")
        assert unfiltered.status_code == 200
        assert "u-erin" not in unfiltered.text and "u-dora" not in unfiltered.text
    await harness.login(default_identity(sub="u-emil", roles=frozenset({"auditor"})))
    allowed = await harness.client.get("/gw/v1/admin/decisions", params={"user_sub": "u-erin"})
    assert allowed.status_code == 200
    assert [i["user"] for i in allowed.json()["items"]] == [pseudonym]
    assert "u-erin" not in allowed.text


async def test_standalone_keeps_the_person_filter_for_governance_roles(harness: Harness) -> None:
    """A Studio on its own keeps its decision forensics (GE-17)."""
    assert harness.gateway.config.suite is False
    await harness.login(default_identity(sub="u-dora", roles=frozenset({"platform_admin"})))
    response = await harness.client.get("/gw/v1/admin/decisions", params={"user_sub": "u-erin"})
    assert response.status_code == 200


async def test_the_role_mapping_shows_how_the_token_is_read(harness: Harness) -> None:
    """Read-only: claim names and the translated platform roles (usability review)."""
    await harness.login(default_identity(roles=frozenset({"employee"})))
    assert (await harness.client.get("/gw/v1/admin/role-mapping")).status_code == 403
    await harness.login()  # platform_admin
    response = await harness.client.get("/gw/v1/admin/role-mapping")
    assert response.status_code == 200, response.text
    body = response.json()
    claims = harness.gateway.claims
    assert body["claims"] == {
        "roles": claims.roles,
        "groups": claims.groups,
        "qualification": claims.qualification,
    }
    translations = {t["idp_role"]: t["studio_roles"] for t in body["translations"]}
    assert translations["studio-admin"] == ["connector_admin", "inventory_admin", "platform_admin"]
    # ``reviewer`` is translated in the papaia stack only.
    assert ("reviewer" in translations) is claims.suite
    assert response.headers["cache-control"] == "no-store"


async def test_the_role_mapping_of_the_papaia_stack_names_its_level_groups(
    harness: Harness,
) -> None:
    harness.gateway.claims = replace(harness.gateway.claims, suite=True, qualification="ty_qual")
    await harness.login(default_identity(roles=frozenset({"auditor"})))
    body = (await harness.client.get("/gw/v1/admin/role-mapping")).json()
    assert body["suite"] is True
    assert "papaia-studio-q" in body["qualification_group"]
    assert {t["idp_role"] for t in body["translations"]} >= {"reviewer", "studio-reviewer"}
