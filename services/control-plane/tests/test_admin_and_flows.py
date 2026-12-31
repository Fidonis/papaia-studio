"""Administration, information flows, security events, config as code and operations (ADR-0023)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import yaml
from sqlalchemy import text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.services.catalog import schema_hash
from papaia_studio_control_plane.services.qualifications import quiz_module
from papaia_studio_control_plane.services.subjects import store_schema_name

TEAM = "controlling"
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
ADMIN = "u-admin"
ADMIN_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2 = "u-admin2"
ADMIN2_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin2"}
REVIEWER_CLAIMS: dict[str, Any] = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
PRIVACY = {"roles": ("privacy_coordinator",)}


def manifest(slug: str, permissions: list[dict[str, Any]], **spec: Any) -> str:
    """Team-reach manifest with the given permissions."""
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": slug,
                "name": slug.title(),
                "team": TEAM,
                "purpose": "KPIs",
                "retention_days": 30,
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": [TEAM]},
                "permissions": permissions,
                **spec,
            },
        },
        sort_keys=False,
    )


async def _approve_all(flow: Any, release: dict[str, Any]) -> None:
    if release["status"] != "pending_review":
        return
    for index, role in enumerate(release["risk"]["required_approver_roles"]):
        sub = f"u-approver-{index}"
        claims = {"roles": (role,), "qual": "Q4", "person": f"p-approver-{index}"}
        await flow.touch(sub, **claims)
        review = await flow.review_of(release["id"], sub, **claims)
        response = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:approve",
            sub,
            claims=claims,
            json={"role": role},
        )
        assert response.status_code == 200, response.text


async def _llm_model(flow: Any) -> None:
    response = await flow.api.create_catalog_entry(
        "/api/v1/llm-models/assist",
        ADMIN,
        ADMIN_CLAIMS,
        {
            "alias": "assist",
            "backends": [
                {
                    "id": "local-1",
                    "base_url": "https://llm.example.test/v1",
                    "model": "m",
                    "location": "local",
                    "max_class": "internal",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text


async def released(flow: Any, slug: str, permissions: list[dict[str, Any]], **spec: Any) -> str:
    """Create, release and approve an app; returns the app id."""
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest(slug, permissions, **spec)})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    await _approve_all(flow, response.json())
    return str(app["id"])


async def test_data_flows_simulator_and_rbac(flow: Any) -> None:  # noqa: PLR0915 (one scenario)
    await flow.register_view()
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await _llm_model(flow)
    app_id = await released(
        flow,
        "kpi-board",
        [
            {"kind": "view", "view": "open-orders"},
            {"kind": "llm", "models": ["assist"], "with_data": True},
            {"kind": "export", "formats": ["csv"]},
        ],
    )
    flows = await flow.api.request("GET", "/api/v1/admin/data-flows", ADMIN, claims=ADMIN_CLAIMS)
    assert flows.status_code == 200, flows.text
    item = flows.json()[0]
    assert item["label_ceiling"] == "internal"
    sinks = {s["sink"]: s for s in item["sinks"]}
    assert sinks["llm"]["allowed"] is True
    assert sinks["export"]["obligations"][0] == "watermark"
    assert sinks["share"]["obligations"] == ["viewer_rights_only"]
    # Views run with the data source's service credential, and the register says so.
    assert item["sources"] == [
        {
            "scope": "view:open-orders",
            "kind": "view",
            "data_class": "internal",
            "auth_mode": "service_view",
            "downstream_identity": "service",
        }
    ]

    # observed flows (above policy -> violation) come from the gateway
    observed = await flow.api.client.post(
        "/internal/v1/tenants/acme/flow-observations",
        headers=INTERNAL,
        json={
            "observations": [
                {
                    "app_id": app_id,
                    "day": dt.date.today().isoformat(),
                    "source_class": "special",
                    "sink": "llm",
                    "target": "assist",
                    "allowed": 3,
                    "denied": 1,
                },
                {
                    "app_id": str(uuid.uuid4()),
                    "day": dt.date.today().isoformat(),
                    "source_class": "public",
                    "sink": "export",
                    "allowed": 1,
                    "denied": 0,
                },
            ]
        },
    )
    assert observed.json() == {"accepted": 1}
    bad_class = await flow.api.client.post(
        "/internal/v1/tenants/acme/flow-observations",
        headers=INTERNAL,
        json={
            "observations": [
                {
                    "app_id": app_id,
                    "day": dt.date.today().isoformat(),
                    "source_class": "nonsense",
                    "sink": "llm",
                    "target": "assist",
                    "allowed": 1,
                    "denied": 0,
                }
            ]
        },
    )
    assert bad_class.json() == {"accepted": 1}  # unknown class counts as the highest
    issues = await flow.api.request(
        "GET",
        "/api/v1/admin/data-flows",
        ADMIN,
        claims=ADMIN_CLAIMS,
        params={"only_issues": "true"},
    )
    llm = next(s for s in issues.json()[0]["sinks"] if s["sink"] == "llm")
    assert llm["status"] == "violation"
    assert llm["observed"] == {
        "allowed": 4,
        "denied": 1,
        "max_class": "professional_secret",
        "last_day": dt.date.today().isoformat(),
    }
    owner_view = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/data-flows", flow.AUTHOR, claims=flow.author_claims()
    )
    assert owner_view.status_code == 200
    stranger = await flow.api.request("GET", f"/api/v1/apps/{app_id}/data-flows", "u-x", claims={})
    assert stranger.status_code == 403

    # access simulator: a team member, an outsider, explicit scopes
    viewer = {"groups": (TEAM,), "person": "p-viewer"}
    await flow.touch("u-viewer", **viewer)
    await flow.touch("u-out", groups=("sales",))
    sim = await flow.api.request(
        "POST",
        "/api/v1/admin/access-simulations",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"sub": "u-viewer", "app_id": app_id},
    )
    assert sim.status_code == 200, sim.text
    body = sim.json()
    assert body["visible"] is True and body["visibility_reason"] == "group_member"
    decisions = {d["scope"]: d for d in body["decisions"]}
    assert decisions["view:open-orders"]["outcome"] == "granted"
    assert decisions["view:open-orders"]["trace"][0] == {"rule": "tenant", "result": "pass"}
    assert {s["sink"] for s in body["sinks"]} == {"llm", "export"}
    outsider = await flow.api.request(
        "POST",
        "/api/v1/admin/access-simulations",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"sub": "u-out", "app_id": app_id, "scopes": ["view:open-orders", "export:csv"]},
    )
    assert outsider.json()["visible"] is False
    assert outsider.json()["visibility_reason"] == "not_in_groups"
    bad_scope = await flow.api.request(
        "POST",
        "/api/v1/admin/access-simulations",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"sub": "u-out", "app_id": app_id, "scopes": ["nonsense"]},
    )
    assert bad_scope.status_code == 422
    unknown = await flow.api.request(
        "POST",
        "/api/v1/admin/access-simulations",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"sub": "u-nobody", "app_id": app_id},
    )
    assert unknown.status_code == 404
    forbidden = await flow.api.request(
        "POST",
        "/api/v1/admin/access-simulations",
        "u-viewer",
        claims=viewer,
        json={"sub": "u-out", "app_id": app_id},
    )
    assert forbidden.status_code == 403

    # Group mode (usability review): what a member of a group may do in every app, and why.
    async def groups(body: dict[str, object], sub: str = ADMIN, claims: object = None) -> Any:
        return await flow.api.request(
            "POST",
            "/api/v1/admin/group-simulations",
            sub,
            claims=ADMIN_CLAIMS if claims is None else claims,
            json=body,
        )

    team = await groups({"groups": [TEAM]})
    assert team.status_code == 200, team.text
    (board,) = [a for a in team.json()["apps"] if a["app_id"] == app_id]
    assert (board["visible"], board["visibility_reason"]) == (True, "group_member")
    granted = {d["scope"]: d["outcome"] for d in board["decisions"]}
    assert granted["view:open-orders"] == "granted"
    assert board["granted"] >= 1
    sales = await groups({"groups": ["sales"], "app_ids": [app_id]})
    (closed,) = sales.json()["apps"]
    assert (closed["visible"], closed["visibility_reason"]) == (False, "not_in_groups")
    assert (await groups({"groups": []})).status_code == 422
    assert (await groups({"groups": [TEAM]}, "u-viewer", viewer)).status_code == 403

    rbac = await flow.api.request("GET", "/api/v1/admin/rbac", ADMIN, claims=ADMIN_CLAIMS)
    assert rbac.status_code == 200, rbac.text
    apps = {a["slug"]: a for a in rbac.json()["apps"]}
    assert apps["kpi-board"]["required_groups"] == {"view:open-orders": []}
    # Every declared scope, not only those with a group requirement (usability review).
    assert "view:open-orders" in apps["kpi-board"]["scopes"]
    assert len(apps["kpi-board"]["scopes"]) > len(apps["kpi-board"]["required_groups"])
    assert apps["kpi-board"]["author_level"] == "Q3"

    # An inventory row leads to the app for the platform administration:
    # metadata, releases and owners, never drafts or history (usability review).
    for path in ("", "/releases", "/owners"):
        seen = await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}{path}", ADMIN, claims=ADMIN_CLAIMS
        )
        assert seen.status_code == 200, (path, seen.text)
    for path in ("/drafts", "/commits"):
        hidden = await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}{path}", ADMIN, claims=ADMIN_CLAIMS
        )
        assert hidden.status_code == 404, (path, hidden.text)

    # The review names each model once, with where it runs (usability review).
    auditor = {"roles": ("auditor",), "person": "p-aud"}
    reviews = await flow.api.request(
        "GET", "/api/v1/reviews", "u-aud", claims=auditor, params={"status": "approved"}
    )
    review_id = reviews.json()["items"][0]["id"]
    diff = await flow.api.request(
        "GET", f"/api/v1/reviews/{review_id}/diff", "u-aud", claims=auditor
    )
    assert diff.status_code == 200, diff.text
    assert diff.json()["models"] == [
        {
            "alias": "assist",
            "with_data": True,
            "locations": ["local"],
            "hosts": ["llm.example.test"],
            "max_class": "internal",
        }
    ]
    roles = {r["role"]: r for r in rbac.json()["roles"]}
    assert roles["platform_admin"]["holders"] >= 1

    dashboard = await flow.api.request("GET", "/api/v1/admin/dashboard", ADMIN, claims=ADMIN_CLAIMS)
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["apps_total"] == 1
    assert dashboard.json()["top_data_classes"][0]["data_class"] == "internal"

    user = await flow.api.request("GET", "/api/v1/admin/users/u-viewer", ADMIN, claims=ADMIN_CLAIMS)
    assert user.status_code == 200, user.text
    assert user.json()["apps"][0]["slug"] == "kpi-board"
    users = await flow.api.request(
        "GET", "/api/v1/admin/users", ADMIN, claims=ADMIN_CLAIMS, params={"q": "viewer"}
    )
    assert [u["sub"] for u in users.json()["items"]] == ["u-viewer"]
    inactive = await flow.api.request(
        "GET", "/api/v1/admin/users", ADMIN, claims=ADMIN_CLAIMS, params={"active": "false"}
    )
    assert inactive.json()["items"] == []
    # Filter by platform role ("who can approve tier K?", F13).
    admins = await flow.api.request(
        "GET", "/api/v1/admin/users", ADMIN, claims=ADMIN_CLAIMS, params={"role": "platform_admin"}
    )
    assert admins.status_code == 200, admins.text
    assert ADMIN in [u["sub"] for u in admins.json()["items"]]
    assert "u-viewer" not in [u["sub"] for u in admins.json()["items"]]
    bad = await flow.api.request(
        "GET", "/api/v1/admin/users", ADMIN, claims=ADMIN_CLAIMS, params={"role": "x' or 1=1"}
    )
    assert bad.status_code == 422
    nobody = await flow.api.request(
        "GET", "/api/v1/admin/users/u-nobody", ADMIN, claims=ADMIN_CLAIMS
    )
    assert nobody.status_code == 404


async def test_security_events_and_anomaly_response(flow: Any) -> None:  # noqa: PLR0915 - one story
    await flow.register_view()
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    app_id = await released(flow, "kpi-board", [{"kind": "view", "view": "open-orders"}])
    now = dt.datetime.now(dt.UTC).isoformat()

    async def report(kind: str, severity: str) -> Any:
        return await flow.api.client.post(
            "/internal/v1/tenants/acme/security-events",
            headers=INTERNAL,
            json={
                "events": [
                    {
                        "occurred_at": now,
                        "kind": kind,
                        "severity": severity,
                        "reason_code": "ifc_llm_label",
                        "app_id": app_id,
                        "sink": "llm",
                        "actor_pseudonym": "a" * 64,
                        "details": {"rows": 12},
                    }
                ]
            },
        )

    assert (await report("denial.sink", "warn")).json() == {"accepted": 1}
    # default response: notify only
    first = await report("anomaly.volume_spike", "high")
    assert first.status_code == 200
    events = await flow.api.request(
        "GET",
        "/api/v1/admin/security-events",
        ADMIN,
        claims=ADMIN_CLAIMS,
        params={"kind": "anomaly.*", "severity": "high", "acknowledged": "false"},
    )
    assert events.status_code == 200
    assert events.json()["items"][0]["response"] == "notify"

    # switch the tenant to freeze, then to kill
    settings = await flow.api.request(
        "PUT",
        "/api/v1/admin/settings",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"anomaly_response": "freeze"},
    )
    assert settings.status_code == 200, settings.text
    assert settings.json()["settings"]["anomaly_response"] == "freeze"
    await report("anomaly.unusual_hours", "critical")
    app = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert app.json()["state"] == "frozen"
    await flow.api.request(
        "PUT",
        "/api/v1/admin/settings",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"anomaly_response": "kill"},
    )
    await report("anomaly.denial_burst", "critical")
    switches = await flow.api.request(
        "GET", "/api/v1/killswitches", ADMIN, claims=ADMIN_CLAIMS, params={"active": "true"}
    )
    assert switches.json()["items"][0]["target"] == app_id

    anomalies = await flow.api.request("GET", "/api/v1/admin/anomalies", ADMIN, claims=ADMIN_CLAIMS)
    responses = sorted(e["response"] for e in anomalies.json()["items"])
    assert responses == ["freeze", "kill", "notify"]
    event_id = anomalies.json()["items"][0]["id"]
    ack = await flow.api.request(
        "POST",
        f"/api/v1/admin/security-events/{event_id}:acknowledge",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"note": "checked"},
    )
    assert ack.status_code == 200 and ack.json()["ack_note"] == "checked"
    again = await flow.api.request(
        "POST",
        f"/api/v1/admin/security-events/{event_id}:acknowledge",
        ADMIN,
        claims=ADMIN_CLAIMS,
    )
    assert again.status_code == 409
    missing = await flow.api.request(
        "POST",
        f"/api/v1/admin/security-events/{uuid.uuid4()}:acknowledge",
        ADMIN,
        claims=ADMIN_CLAIMS,
    )
    assert missing.status_code == 404
    by_app = await flow.api.request(
        "GET",
        "/api/v1/admin/security-events",
        ADMIN,
        claims=ADMIN_CLAIMS,
        params={"app_id": app_id, "kind": "denial.sink", "since": "2020-01-01T00:00:00Z"},
    )
    assert len(by_app.json()["items"]) == 1
    acked = await flow.api.request(
        "GET",
        "/api/v1/admin/security-events",
        ADMIN,
        claims=ADMIN_CLAIMS,
        params={"acknowledged": "true"},
    )
    assert len(acked.json()["items"]) == 1

    # Bulk: one note for several events, each recorded on its own; done ones are skipped.
    open_ids = [e["id"] for e in anomalies.json()["items"][1:]]
    bulk_body = {"ids": [*open_ids, event_id, str(uuid.uuid4())], "note": "known test traffic"}
    reader = await flow.api.request(
        "POST",
        "/api/v1/admin/security-events:acknowledge",
        "u-aud",
        claims={"roles": ("auditor",)},
        json=bulk_body,
    )
    assert reader.status_code == 403
    short = await flow.api.request(
        "POST",
        "/api/v1/admin/security-events:acknowledge",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"ids": open_ids, "note": ""},
    )
    assert short.status_code == 422
    bulk = await flow.api.request(
        "POST",
        "/api/v1/admin/security-events:acknowledge",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json=bulk_body,
    )
    assert bulk.status_code == 200, bulk.text
    assert sorted(bulk.json()["acknowledged"]) == sorted(open_ids)
    assert bulk.json()["skipped"] == 2
    trail = await flow.api.request(
        "GET",
        "/api/v1/trail",
        "u-aud",
        claims={"roles": ("auditor",)},
        params={"event_type": "security_event.acknowledged"},
    )
    assert trail.status_code == 200, trail.text
    assert len(trail.json()["items"]) == 1 + len(open_ids)
    dashboard = await flow.api.request("GET", "/api/v1/admin/dashboard", ADMIN, claims=ADMIN_CLAIMS)
    assert dashboard.json()["killed_apps"] == 1
    assert dashboard.json()["unconfirmed_kill_switches"] == 1


async def test_settings_preset_and_qualification_admin(flow: Any) -> None:
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    current = await flow.api.request("GET", "/api/v1/admin/settings", ADMIN, claims=ADMIN_CLAIMS)
    assert current.status_code == 200
    assert current.json()["settings"]["anomaly_response"] == "notify"
    assert current.json()["version"] is None
    builtin = current.json()["builtin_presets"]
    other = next(p for p in builtin if p != current.json()["active_preset"])
    proposed = await flow.api.request(
        "POST", "/api/v1/admin/settings/preset", ADMIN, claims=ADMIN_CLAIMS, json={"preset": other}
    )
    assert proposed.status_code == 201, proposed.text
    assert proposed.json()["status"] == "proposed"
    unknown = await flow.api.request(
        "POST", "/api/v1/admin/settings/preset", ADMIN, claims=ADMIN_CLAIMS, json={"preset": "x"}
    )
    assert unknown.status_code == 422

    qadmin = {"roles": ("qualification_admin",), "person": "p-qa"}
    await flow.touch("u-qa", **qadmin)
    await flow.touch("u-bea")
    granted = await flow.api.request(
        "POST",
        "/api/v1/admin/users/u-bea/qualifications",
        "u-qa",
        claims=qadmin,
        json={"level": "Q3", "note": "Data builder course"},
    )
    assert granted.status_code == 201, granted.text
    assert granted.json()["qualification"] == "Q3"
    evidence = granted.json()["evidence"][0]
    assert evidence["signature_valid"] is True
    revoked = await flow.api.request(
        "POST",
        f"/api/v1/admin/users/u-bea/qualifications/{evidence['id']}:revoke",
        "u-qa",
        claims=qadmin,
        json={"reason": "Granted by mistake"},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["qualification"] in {"Q0", "Q1"}
    twice = await flow.api.request(
        "POST",
        f"/api/v1/admin/users/u-bea/qualifications/{evidence['id']}:revoke",
        "u-qa",
        claims=qadmin,
        json={"reason": "again"},
    )
    assert twice.status_code == 409
    none = await flow.api.request(
        "POST",
        f"/api/v1/admin/users/u-bea/qualifications/{uuid.uuid4()}:revoke",
        "u-qa",
        claims=qadmin,
        json={"reason": "missing"},
    )
    assert none.status_code == 404


async def test_config_apply_typed_and_documents(flow: Any) -> None:  # noqa: PLR0915 (one scenario)
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await flow.touch(ADMIN2, **ADMIN2_CLAIMS)
    source = {"kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_ERP_DSN"}

    async def put(collection: str, name: str, spec: dict[str, Any], **params: Any) -> Any:
        return await flow.api.request(
            "PUT",
            f"/api/v1/config/{collection}/{name}",
            ADMIN,
            claims=ADMIN_CLAIMS,
            params=params,
            json={
                "apiVersion": "papaia-studio/v1",
                "kind": "X",
                "metadata": {"name": name},
                "spec": spec,
            },
        )

    dry = await put("data-sources", "erp", source, dry_run="true")
    assert dry.status_code == 200, dry.text
    assert dry.json()["status"] == "dry_run" and "+kind: postgres" in dry.json()["diff"]

    async def approve(response: Any) -> None:
        # Creating an entry with an endpoint or a view waits for a second person
        # (ADR-0035, RT-04).
        assert response.json()["status"] == "pending_confirmation", response.text
        change = response.json()["change_id"]
        done = await flow.api.request(
            "POST", f"/api/v1/config-changes/{change}:approve", ADMIN2, claims=ADMIN2_CLAIMS
        )
        assert done.status_code == 200, done.text

    await approve(await put("data-sources", "erp", source))
    same = await put("data-sources", "erp", source)
    assert same.json() == {**same.json(), "status": "unchanged", "changed": False, "diff": ""}
    changed = await put("data-sources", "erp", {**source, "pool_max_size": 8})
    assert "+pool_max_size: 8" in changed.json()["diff"]

    view = {
        "source": "erp",
        "query": "SELECT 1 AS n",
        "columns": ["n"],
        "data_class": "internal",
        "owner": ADMIN,
        "purpose": "Testing views",
    }
    # A new view also waits for a second person (RT-04, third review round).
    await approve(await put("views", "v1", view))
    assert (await put("views", "v1", view)).json()["status"] == "unchanged"
    connector = {
        "url": "https://crm.example.test/mcp",
        "auth_mode": "gateway_sts",
        "audience": "crm",
    }
    await approve(await put("connectors", "crm", connector))
    assert (await put("connectors", "crm", connector)).json()["status"] == "unchanged"
    model = {
        "backends": [
            {
                "id": "b1",
                "base_url": "https://llm.example.test/v1",
                "model": "m",
                "location": "eu",
                "max_class": "internal",
            }
        ]
    }
    await approve(await put("llm-models", "assist", model))
    assert (await put("llm-models", "assist", model)).json()["status"] == "unchanged"
    invalid = await put("views", "v2", {"source": "erp"})
    assert invalid.status_code == 422 and invalid.json()["code"] == "invalid_document"
    mismatch = await flow.api.request(
        "PUT",
        "/api/v1/config/views/v3",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"metadata": {"name": "other"}, "spec": view},
    )
    assert mismatch.status_code == 422

    exported = await flow.api.request("GET", "/api/v1/config/views", ADMIN, claims=ADMIN_CLAIMS)
    assert exported.json()[0]["spec"]["query"] == "SELECT 1 AS n"
    for collection in ("connectors", "data-sources", "llm-models"):
        listed = await flow.api.request(
            "GET", f"/api/v1/config/{collection}", ADMIN, claims=ADMIN_CLAIMS
        )
        assert len(listed.json()) == 1, collection

    # four-eyes document collection
    mapping = {"idp_groups": ["it-admins"], "roles": ["platform_admin"]}
    pending = await put("role-mappings", "it", mapping)
    assert pending.status_code == 202, pending.text
    change_id = pending.json()["change_id"]
    bad_role = await put("role-mappings", "x", {"idp_groups": ["g"], "roles": ["god"]})
    assert bad_role.status_code == 422
    listing = await flow.api.request("GET", "/api/v1/config-changes", ADMIN, claims=ADMIN_CLAIMS)
    assert listing.json()["items"][0]["is_own"] is True
    own = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", ADMIN, claims=ADMIN_CLAIMS
    )
    assert own.status_code == 403
    ok = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", ADMIN2, claims=ADMIN2_CLAIMS
    )
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    late = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change_id}:reject", ADMIN2, claims=ADMIN2_CLAIMS
    )
    assert late.status_code == 409
    assert (await put("role-mappings", "it", mapping)).json()["status"] == "unchanged"
    internal = await flow.api.client.get(
        "/internal/v1/tenants/acme/role-mappings", headers=INTERNAL
    )
    assert internal.json()["mappings"][0]["roles"] == ["platform_admin"]

    client = await put("builder-clients", "ide-plugin", {"name": "IDE plugin"})
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/config-changes/{client.json()['change_id']}:reject",
        ADMIN2,
        claims=ADMIN2_CLAIMS,
        json={"reason": "not needed"},
    )
    assert rejected.json()["status"] == "rejected"
    # The requester sees who rejected her proposal and why; the list names the proposer.
    decided = await flow.api.request(
        "GET",
        "/api/v1/config-changes",
        ADMIN,
        claims=ADMIN_CLAIMS,
        params={"pending": "false", "collection": "builder-clients"},
    )
    row = decided.json()["items"][0]
    assert row["status"] == "rejected" and row["is_own"] is True
    assert row["decision_reason"] == "not needed"
    assert row["decided_by_name"] and row["proposed_by_name"]
    assert row["decided_by_name"] != row["proposed_by_name"]
    client = await put("builder-clients", "ide-plugin", {"name": "IDE plugin"})
    await flow.api.request(
        "POST",
        f"/api/v1/config-changes/{client.json()['change_id']}:approve",
        ADMIN2,
        claims=ADMIN2_CLAIMS,
        json={"reason": "needed after all"},
    )
    # The reason of an approval lands in the trail as that of a rejection does.
    trail = await flow.api.request(
        "GET", "/api/v1/trail", ADMIN, claims=ADMIN_CLAIMS, params={"limit": 200}
    )
    approved = [
        e["body"]
        for e in trail.json()["items"]
        if e["event_type"] == "config.approved" and e["body"]["subject"].get("name") == "ide-plugin"
    ]
    assert approved and approved[-1]["data"]["reason"] == "needed after all"
    target = await put(
        "egress-targets",
        "hook",
        {
            "channel": "workflow",
            "target": "hook",
            "max_class": "internal",
            "audience_groups": ["x"],
        },
    )
    await flow.api.request(
        "POST",
        f"/api/v1/config-changes/{target.json()['change_id']}:approve",
        ADMIN2,
        claims=ADMIN2_CLAIMS,
    )
    clearance = await put("clearances", "hr", {"groups": ["hr"], "max_class": "employee"})
    await flow.api.request(
        "POST",
        f"/api/v1/config-changes/{clearance.json()['change_id']}:approve",
        ADMIN2,
        claims=ADMIN2_CLAIMS,
    )
    bundle = await flow.api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert "builder_clients" not in bundle.json()
    clients = await flow.api.client.get(
        "/internal/v1/tenants/acme/builder-clients", headers=INTERNAL
    )
    assert clients.json()["clients"] == [
        {
            "client_id": "ide-plugin",
            "name": "IDE plugin",
            "class_ceiling": "internal",
            "enabled": True,
        }
    ]
    assert bundle.json()["egress_targets"][0] == {
        "channel": "workflow",
        "target": "hook",
        "max_class": "internal",
        "audience_groups": ["x"],
    }
    assert bundle.json()["clearances"] == [{"groups": ["hr"], "max_class": "employee"}]

    # tenant settings and courses apply directly
    wrong_name = await put("tenant-settings", "other", {"anomaly_response": "freeze"})
    assert wrong_name.status_code == 422
    assert (await put("tenant-settings", "default", {"anomaly_response": "freeze"})).json()[
        "status"
    ] == "applied"
    docs = await flow.api.request(
        "GET", "/api/v1/config/tenant-settings", ADMIN, claims=ADMIN_CLAIMS
    )
    assert docs.json()[0]["spec"]["anomaly_response"] == "freeze"

    # presets become a policy proposal
    preset = await flow.api.request("GET", "/api/v1/config/presets", ADMIN, claims=ADMIN_CLAIMS)
    content = preset.json()[0]["spec"]["content"]
    name = preset.json()[0]["name"]
    unchanged = await put("presets", name, {"content": content})
    assert unchanged.json()["status"] == "unchanged"
    edited = content.replace("k_min: 5", "k_min: 7")
    assert edited != content
    dry_preset = await put("presets", name, {"content": edited}, dry_run="true")
    assert "+k_min: 7" in dry_preset.json()["diff"]
    proposal = await put("presets", name, {"content": edited})
    assert proposal.status_code == 202
    wrong = await put("presets", "other-name", {"content": edited})
    assert wrong.status_code == 422
    broken = await put("presets", name, {"content": "k_min: [1"})
    assert broken.status_code == 422


async def test_quotas_usage_and_bundle(flow: Any) -> None:
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    app = await flow.create_app("kpi-board")
    usage = await flow.api.client.post(
        "/internal/v1/tenants/acme/usage",
        headers=INTERNAL,
        json={
            "entries": [
                {
                    "app_id": app["id"],
                    "day": dt.date.today().isoformat(),
                    "calls": 3,
                    "distinct_users": 1,
                    "llm_tokens": 1200,
                }
            ]
        },
    )
    assert usage.status_code == 200, usage.text
    listed = await flow.api.request("GET", "/api/v1/quotas", ADMIN, claims=ADMIN_CLAIMS)
    assert listed.status_code == 200
    by_id = {q["id"]: q for q in listed.json()}
    assert by_id[f"app:{app['id']}"]["used"] == 1200
    assert by_id[f"team:{TEAM}"]["used"] == 1200
    for quota_id, limit in (
        ("default_app", 50_000),
        (f"app:{app['id']}", 1000),
        (f"team:{TEAM}", 9000),
    ):
        response = await flow.api.request(
            "PUT", f"/api/v1/quotas/{quota_id}", ADMIN, claims=ADMIN_CLAIMS, json={"limit": limit}
        )
        assert response.status_code == 200, response.text
        assert response.json()["limit"] == limit
    removed = await flow.api.request(
        "PUT", "/api/v1/quotas/default_app", ADMIN, claims=ADMIN_CLAIMS, json={"limit": None}
    )
    assert removed.json()["limit"] is None
    for bad in ("nonsense", f"app:{uuid.uuid4()}", "app:not-a-uuid"):
        missing = await flow.api.request(
            "PUT", f"/api/v1/quotas/{bad}", ADMIN, claims=ADMIN_CLAIMS, json={"limit": 1}
        )
        assert missing.status_code == 404, bad
    denied = await flow.api.request(
        "PUT",
        "/api/v1/quotas/default_app",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"limit": 1},
    )
    assert denied.status_code == 403
    bundle = await flow.api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert bundle.json()["budgets"] == {
        "app_monthly_tokens": None,
        "team_monthly_tokens": None,
        "apps": {app["id"]: 1000},
        "teams": {TEAM: 9000},
    }


async def test_storage_budgets_usage_and_bundle(flow: Any) -> None:
    """Rows and file bytes per app (ADR-0118): defaults, overrides, use and bundle."""
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    app = await flow.create_app("receipts")
    other = str(uuid.uuid4())
    reported = await flow.api.client.put(
        "/internal/v1/tenants/acme/storage-usage",
        headers=INTERNAL,
        json={
            "apps": [
                {"app_id": app["id"], "store_rows": 120, "file_bytes": 5_000_000, "later": 1},
                {"app_id": other, "store_rows": 1, "file_bytes": 1},
                {"app_id": "app-1", "store_rows": 1, "file_bytes": 1},
            ]
        },
    )
    assert reported.json() == {"accepted": 1}
    again = await flow.api.client.put(
        "/internal/v1/tenants/acme/storage-usage",
        headers=INTERNAL,
        json={"apps": [{"app_id": app["id"], "store_rows": 130, "file_bytes": 6_000_000}]},
    )
    assert again.json() == {"accepted": 1}

    listed = await flow.api.request("GET", "/api/v1/quotas", ADMIN, claims=ADMIN_CLAIMS)
    by_id = {q["id"]: q for q in listed.json()}
    rows = by_id[f"store_rows:app:{app['id']}"]
    assert (rows["used"], rows["limit"], rows["effective_limit"]) == (130, None, 1_000_000)
    assert rows["kind"] == "store_rows" and rows["period"] == "total"
    files = by_id[f"file_bytes:app:{app['id']}"]
    assert (files["used"], files["effective_limit"]) == (6_000_000, 1 << 30)
    assert by_id["store_rows:default_app"]["effective_limit"] == 1_000_000

    bundle = await flow.api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    # Nothing set: the bundle stays as before (no storage keys at all).
    assert "store_rows" not in bundle.json()["budgets"]
    assert "app_store_rows" not in bundle.json()["budgets"]

    for quota_id, limit in (
        ("file_bytes:default_app", 2 << 30),
        (f"store_rows:app:{app['id']}", 500),
        ("store_rows:default_app", 1_000_000),  # the platform default: not in the bundle
    ):
        response = await flow.api.request(
            "PUT", f"/api/v1/quotas/{quota_id}", ADMIN, claims=ADMIN_CLAIMS, json={"limit": limit}
        )
        assert response.status_code == 200, response.text
        assert response.json()["limit"] == limit
    for bad in ("store_rows:team:x", "store_rows:default_team", "file_bytes:app:nope"):
        missing = await flow.api.request(
            "PUT", f"/api/v1/quotas/{bad}", ADMIN, claims=ADMIN_CLAIMS, json={"limit": 1}
        )
        assert missing.status_code == 404, bad
    denied = await flow.api.request(
        "PUT",
        "/api/v1/quotas/store_rows:default_app",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"limit": 1},
    )
    assert denied.status_code == 403
    bundle = await flow.api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    budgets = bundle.json()["budgets"]
    assert budgets["app_file_bytes"] == 2 << 30
    assert budgets["store_rows"] == {app["id"]: 500}
    assert "app_store_rows" not in budgets and "file_bytes" not in budgets
    listed = await flow.api.request("GET", "/api/v1/quotas", ADMIN, claims=ADMIN_CLAIMS)
    by_id = {q["id"]: q for q in listed.json()}
    assert by_id[f"file_bytes:app:{app['id']}"]["effective_limit"] == 2 << 30
    assert by_id[f"store_rows:app:{app['id']}"]["effective_limit"] == 500
    # The LLM budget of the same app is a different quota.
    assert (
        by_id.get(f"app:{app['id']}") is None or by_id[f"app:{app['id']}"]["kind"] == "llm_tokens"
    )
    # Back to the default: the app's own limit goes, the default applies again.
    own = f"store_rows:app:{app['id']}"
    refused = await flow.api.request(
        "DELETE", f"/api/v1/quotas/{own}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert refused.status_code == 403
    for _ in range(2):  # removing it again is no error
        removed = await flow.api.request(
            "DELETE", f"/api/v1/quotas/{own}", ADMIN, claims=ADMIN_CLAIMS
        )
        assert removed.status_code == 204, removed.text
    listed = await flow.api.request("GET", "/api/v1/quotas", ADMIN, claims=ADMIN_CLAIMS)
    by_id = {q["id"]: q for q in listed.json()}
    assert (by_id[own]["limit"], by_id[own]["effective_limit"]) == (None, 1_000_000)
    bundle = await flow.api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert "store_rows" not in bundle.json()["budgets"]
    trail = await flow.api.request(
        "GET", "/api/v1/trail", ADMIN, claims=ADMIN_CLAIMS, params={"limit": 200}
    )
    removals = [
        e["body"]["data"]
        for e in trail.json()["items"]
        if e["event_type"] == "quota.changed" and e["body"]["data"].get("removed") is True
    ]
    assert removals == [{"before": 500, "after": None, "kind": "store_rows", "removed": True}]


async def test_a_clearance_is_removed_only_after_a_second_approval(flow: Any) -> None:
    """Removing a clearance can widen access (without rules the gateway derives clearances
    from the catalog), so it waits for another administrator like any power-granting change."""
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await flow.touch(ADMIN2, **ADMIN2_CLAIMS)

    async def as_admin(method: str, path: str, who: str = ADMIN, **kw: Any) -> Any:
        claims = ADMIN_CLAIMS if who == ADMIN else ADMIN2_CLAIMS
        return await flow.api.request(method, path, who, claims=claims, **kw)

    async def bundle() -> dict[str, Any]:
        answer = await flow.api.client.get(
            "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
        )
        return dict(answer.json())

    for name, groups, cls in (("hr", ["hr"], "employee"), ("lab", ["lab"], "personal")):
        put = await as_admin(
            "PUT",
            f"/api/v1/config/clearances/{name}",
            json={"spec": {"groups": groups, "max_class": cls}},
        )
        await as_admin("POST", f"/api/v1/config-changes/{put.json()['change_id']}:approve", ADMIN2)
    assert len((await bundle())["clearances"]) == 2

    missing = await as_admin("DELETE", "/api/v1/config/clearances/nobody")
    assert missing.status_code == 404
    other = await as_admin("DELETE", "/api/v1/config/role-mappings/hr")
    assert other.status_code == 422
    assert other.json()["code"] == "removal_not_supported"
    refused = await flow.api.request(
        "DELETE", "/api/v1/config/clearances/hr", "u-bea", claims={"roles": ["helpdesk"]}
    )
    assert refused.status_code == 403

    removal = await as_admin("DELETE", "/api/v1/config/clearances/hr")
    assert removal.status_code == 202, removal.text
    body = removal.json()
    assert body["status"] == "pending_confirmation"
    assert "-max_class: employee" in body["diff"] and "(removed)" in body["diff"]
    # Still in force while it waits.
    assert len((await bundle())["clearances"]) == 2
    listed = await as_admin("GET", "/api/v1/config-changes", params={"collection": "clearances"})
    (waiting,) = listed.json()["items"]
    assert waiting["removal"] is True and waiting["is_own"] is True
    none = await as_admin("GET", "/api/v1/config-changes", params={"collection": "role-mappings"})
    assert none.json()["items"] == []
    # Four eyes: the proposer may not decide it herself.
    own = await as_admin("POST", f"/api/v1/config-changes/{body['change_id']}:approve")
    assert own.status_code == 403
    approved = await as_admin("POST", f"/api/v1/config-changes/{body['change_id']}:approve", ADMIN2)
    assert approved.status_code == 200, approved.text
    assert approved.json()["removal"] is True
    assert (await bundle())["clearances"] == [{"groups": ["lab"], "max_class": "personal"}]
    docs = await as_admin("GET", "/api/v1/config/clearances")
    assert [d["name"] for d in docs.json()] == ["lab"]

    # The last one goes: the bundle names no clearances, the gateways derive them again.
    last = await as_admin("DELETE", "/api/v1/config/clearances/lab")
    rejected = await as_admin(
        "POST",
        f"/api/v1/config-changes/{last.json()['change_id']}:reject",
        ADMIN2,
        json={"reason": "still needed"},
    )
    assert rejected.json()["status"] == "rejected"
    assert len((await bundle())["clearances"]) == 1
    last = await as_admin("DELETE", "/api/v1/config/clearances/lab")
    await as_admin("POST", f"/api/v1/config-changes/{last.json()['change_id']}:approve", ADMIN2)
    assert "clearances" not in await bundle()
    trail = await as_admin("GET", "/api/v1/trail", params={"limit": 200})
    approvals = [e["body"] for e in trail.json()["items"] if e["event_type"] == "config.approved"]
    removed = [b["subject"]["name"] for b in approvals if b["data"].get("removed") is True]
    # One event per removal: the trail append is what makes the gateways read the bundle again.
    assert sorted(removed) == ["hr", "lab"]


async def test_only_delete_proposes_a_removal(flow: Any) -> None:
    """The removal marker cannot come in a document, and a repeated removal does not fail."""
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await flow.touch(ADMIN2, **ADMIN2_CLAIMS)

    async def as_admin(method: str, path: str, who: str = ADMIN, **kw: Any) -> Any:
        claims = ADMIN_CLAIMS if who == ADMIN else ADMIN2_CLAIMS
        return await flow.api.request(method, path, who, claims=claims, **kw)

    for collection in ("clearances", "role-mappings"):
        marker = await as_admin(
            "PUT", f"/api/v1/config/{collection}/qa", json={"spec": {"$remove": True}}
        )
        assert marker.status_code == 422, marker.text
        assert marker.json()["code"] == "reserved_key"
    put = await as_admin(
        "PUT",
        "/api/v1/config/clearances/qa",
        json={"spec": {"groups": ["qa"], "max_class": "internal"}},
    )
    await as_admin("POST", f"/api/v1/config-changes/{put.json()['change_id']}:approve", ADMIN2)
    proposals = [await as_admin("DELETE", "/api/v1/config/clearances/qa") for _ in range(2)]
    assert all(p.status_code == 202 for p in proposals)
    # A newer proposal for the same document replaces the waiting one; deciding the old one
    # is a conflict, never a server error.
    decided = [
        await as_admin("POST", f"/api/v1/config-changes/{p.json()['change_id']}:approve", ADMIN2)
        for p in proposals
    ]
    assert {d.status_code for d in decided} <= {200, 409}
    assert any(d.status_code == 200 for d in decided)
    docs = await as_admin("GET", "/api/v1/config/clearances")
    assert docs.json() == []


async def test_operations_works_council_trail_and_quiz(flow: Any) -> None:
    hr = {"roles": ("connector_admin",)}
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    source = await flow.api.create_catalog_entry(
        "/api/v1/data-sources/hris",
        ADMIN,
        hr,
        {"name": "hris", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_HR_DSN"},
    )
    assert source.status_code == 200
    view = await flow.api.create_catalog_entry(
        "/api/v1/views/absence-stats",
        ADMIN,
        hr,
        {
            "name": "absence-stats",
            "source": "hris",
            "query": "SELECT team, count(*) AS n FROM absences GROUP BY team",
            "columns": ["team", "n"],
            "data_class": "employee",
            "owner": ADMIN,
            "purpose": "Absence statistics per team",
            "aggregating": True,
            "k_min": 5,
        },
    )
    assert view.status_code == 200, view.text
    app = await flow.create_app("absence-board", sub=flow.AUTHOR)
    await flow.set_owners(app["id"])
    body = yaml.safe_load(manifest("absence-board", [{"kind": "view", "view": "absence-stats"}]))
    body["metadata"]["purpose_category"] = "workforce_planning"
    await flow.commit(app["id"], {"papaia-studio.yaml": yaml.safe_dump(body)})
    await flow.request_release(app["id"])
    council = {"roles": ("works_council_reader",)}
    items = await flow.api.request(
        "GET", "/api/v1/compliance/works-council", "u-wc", claims=council
    )
    assert items.status_code == 200, items.text
    if items.json():
        assert items.json()[0]["app"]["slug"] == "absence-board"
        assert items.json()[0]["active_users"] is None
    denied = await flow.api.request(
        "GET", "/api/v1/compliance/works-council", flow.AUTHOR, claims=flow.author_claims()
    )
    assert denied.status_code == 403

    auditor = {"roles": ("auditor",)}
    verify = await flow.api.request(
        "GET", "/api/v1/trail/verify", "u-aud", claims=auditor, params={"from_anchor": "true"}
    )
    assert verify.status_code == 200 and verify.json()["ok"] is True

    module = quiz_module("team-builder")
    answers = {q.id: list(q.correct) for q in module.questions}
    result = await flow.api.request(
        "POST", "/api/v1/quiz/team-builder/answers", "u-dan", json={"answers": answers}
    )
    assert result.status_code == 200, result.text
    assert result.json() == {**result.json(), "passed": True, "level_name": "Q2"}
    me = await flow.api.request("GET", "/api/v1/qualifications/self", "u-dan")
    assert me.status_code == 200
    assert me.json()["level_name"] == "Q2"
    assert me.json()["source"] == "quiz"
    assert any(m["completed_at"] for m in me.json()["modules"])

    # a tenant course replaces the built-in module
    course = module.model_dump(mode="json")
    course["title"] = {"en": "Our builder course", "de": "Unser Kurs"}
    applied = await flow.api.request(
        "PUT",
        "/api/v1/config/qualification-courses/team-builder",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"spec": course},
    )
    assert applied.json()["status"] == "applied", applied.text
    shown = await flow.api.request("GET", "/api/v1/quiz/team-builder", "u-dan")
    assert shown.json()["title"] == "Our builder course"
    listed = await flow.api.request("GET", "/api/v1/quiz", "u-dan")
    assert any(q["title"] == "Our builder course" for q in listed.json())


async def test_subject_requests_with_labels(flow: Any, ctx: AppContext) -> None:
    store_manifest = yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": "contacts",
                "name": "Contacts",
                "team": TEAM,
                "purpose": "Contact list",
                "retention_days": 365,
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "private"},
                "permissions": [],
                "store": {
                    "tables": [
                        {
                            "name": "people",
                            "class": "personal",
                            "columns": [{"name": "email", "type": "text", "personal": True}],
                        }
                    ]
                },
            },
        }
    )
    app = await flow.create_app("contacts")
    await flow.commit(app["id"], {"papaia-studio.yaml": store_manifest})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    await _approve_all(flow, response.json())
    schema = store_schema_name(uuid.UUID(app["id"]))
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        await session.execute(
            text(
                f'CREATE TABLE "{schema}".people (id text primary key, email text, '
                "_tenant text, _created_by text, _label text, _readers jsonb)"
            )
        )
        await session.execute(
            text(
                f'INSERT INTO "{schema}".people VALUES '  # noqa: S608
                "('r1', 'jane@example.test', 'acme', 'p-writer', 'special', '[[\"hr\"]]'), "
                "('r2', 'jane@example.test', 'acme', 'p-writer', NULL, NULL)"
            )
        )
    found = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-L1", "identifiers": ["jane@example.test"]},
    )
    assert found.status_code == 201, found.text
    assert found.json()["results"][0]["data_class"] == "special"
    assert found.json()["kind"] == "access"
    request_id = found.json()["id"]
    listing = await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv1", claims=PRIVACY)
    item = listing.json()[0]
    assert item["state"] == "awaiting_second_person"
    assert item["matches"][0]["rows"] == 2 and item["is_own"] is True
    own = await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{request_id}:approve", "u-priv1", claims=PRIVACY
    )
    assert own.status_code == 403
    approved = await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{request_id}:approve", "u-priv2", claims=PRIVACY
    )
    assert approved.json()["state"] == "approved"
    exported = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{request_id}/export", "u-priv1", claims=PRIVACY
    )
    assert exported.status_code == 200, exported.text
    table = exported.json()[0]
    assert table["data_class"] == "special"
    assert [row["email"] for row in table["rows"]] == ["jane@example.test"] * 2
    for row in table["rows"]:
        assert not {"_label", "_readers", "_tenant", "_created_by"} & set(row), row
    nothing = await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{request_id}:approve", "u-priv2", claims=PRIVACY
    )
    assert nothing.status_code == 409

    erasure = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-L2", "identifiers": ["jane@example.test"], "kind": "erasure"},
    )
    assert erasure.json()["status"] == "erasure_pending"
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{erasure.json()['id']}:reject",
        "u-priv2",
        claims=PRIVACY,
        json={"reason": "Identity not verified"},
    )
    assert rejected.json()["state"] == "rejected"
    erasure2 = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-L3", "identifiers": ["jane@example.test"], "kind": "erasure"},
    )
    erased = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{erasure2.json()['id']}:approve",
        "u-priv2",
        claims=PRIVACY,
    )
    assert erased.json()["state"] == "completed"
    late = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{erasure2.json()['id']}:reject",
        "u-priv2",
        claims=PRIVACY,
    )
    assert late.status_code == 409
    dpo = await flow.api.request(
        "GET", "/api/v1/subjects/requests", "u-dpo", claims={"roles": ("dpo_reader",)}
    )
    assert len(dpo.json()) == 3


async def test_pin_observed_tool_definition(api: Any) -> None:
    admin = {"roles": ("connector_admin",)}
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
    schema = {"type": "object", "properties": {"q": {"type": "string"}}}
    pinned = await api.pin_tools(
        "crm",
        "u-cadm",
        admin,
        [{"name": "customers", "data_class": "personal", "input_schema": schema}],
    )
    pin = pinned.json()[0]["schema_hash"]
    not_drifted = await api.request(
        "POST", "/api/v1/connectors/crm/tools/customers:pin", "u-cadm", claims=admin
    )
    assert not_drifted.status_code == 409
    changed = {"type": "object", "properties": {"q": {"type": "string"}, "n": {"type": "integer"}}}
    observed = schema_hash("customers", changed, description="Find customers")
    report = await api.client.post(
        "/internal/v1/drift-reports",
        headers=INTERNAL,
        json={
            "tenant": "acme",
            "connector": "crm",
            "tool": "customers",
            "pinned_hash": pin,
            "observed_hash": observed,
            "observed_definition": {"description": "Find customers", "inputSchema": changed},
        },
    )
    assert report.status_code == 200, report.text
    repinned = await api.request(
        "POST", "/api/v1/connectors/crm/tools/customers:pin", "u-cadm", claims=admin
    )
    assert repinned.status_code == 200, repinned.text
    assert repinned.json()["schema_hash"] == observed
    assert repinned.json()["drift"] is False
    for path in ("crm/tools/nope:pin", "nope/tools/customers:pin"):
        missing = await api.request("POST", f"/api/v1/connectors/{path}", "u-cadm", claims=admin)
        assert missing.status_code == 404


async def test_a_clearance_names_a_known_data_class(flow: Any) -> None:
    """A clearance up to a class nobody knows would be read by the gateway in a way nobody chose."""
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    refused = await flow.api.request(
        "PUT",
        "/api/v1/config/clearances/typo",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"spec": {"groups": ["hr"], "max_class": "persnal"}},
    )
    assert refused.status_code == 422
