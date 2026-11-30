"""Cross-cutting API behaviour: tenant isolation, idempotency, pagination, errors, OpenAPI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from papaia_studio_control_plane.openapi import openapi_document
from papaia_studio_core.serving import drain_state

OPENAPI_FILE = Path(__file__).resolve().parents[1] / "openapi.json"


async def test_tenants_are_isolated(flow: Any) -> None:
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    other = {
        "tenant": "globex",
        "groups": ("controlling",),
        "qual": "Q4",
        "roles": ("platform_admin", "auditor", "inventory_admin"),
    }
    direct = await flow.api.request("GET", f"/api/v1/apps/{app['id']}", "u-mallory", claims=other)
    assert direct.status_code == 404
    listed = await flow.api.request("GET", "/api/v1/apps?mine=false", "u-mallory", claims=other)
    assert listed.json()["items"] == []
    inventory = await flow.api.request("GET", "/api/v1/inventory", "u-mallory", claims=other)
    assert inventory.json() == []
    trail = await flow.api.request("GET", "/api/v1/trail", "u-mallory", claims=other)
    assert trail.json()["items"] == []
    # The same slug is free in another tenant.
    created = await flow.api.request(
        "POST",
        "/api/v1/apps",
        "u-mallory",
        claims=other,
        json={"slug": "calc", "name": "Calc", "team": "controlling"},
    )
    assert created.status_code == 201, created.text
    # Internal release resolution is tenant scoped as well.
    acme_release = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app['id']}", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()["current_release_id"]
    internal = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={"tenant": "acme", "slug": "calc", "release": acme_release},
        headers={"Authorization": "Bearer " + "i" * 40, **flow.api.as_("u-mallory", **other)},
    )
    assert internal.status_code == 403


async def test_idempotency_key_replays_and_detects_reuse(flow: Any) -> None:
    headers = {"Idempotency-Key": "create-calc-1"}
    body = {"slug": "calc", "name": "Calc", "team": "controlling"}
    claims = flow.author_claims()
    first = await flow.api.request(
        "POST", "/api/v1/apps", flow.AUTHOR, claims=claims, json=body, headers=headers
    )
    assert first.status_code == 201, first.text
    second = await flow.api.request(
        "POST", "/api/v1/apps", flow.AUTHOR, claims=claims, json=body, headers=headers
    )
    assert second.status_code == 201
    assert second.headers["idempotent-replayed"] == "true"
    assert second.json()["id"] == first.json()["id"]
    reused = await flow.api.request(
        "POST",
        "/api/v1/apps",
        flow.AUTHOR,
        claims=claims,
        json={**body, "slug": "calc-two"},
        headers=headers,
    )
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"
    # Another principal may use the same key independently.
    other = await flow.api.request(
        "POST",
        "/api/v1/apps",
        "u-zed",
        claims=flow.author_claims("u-zed"),
        json={**body, "slug": "calc-zed"},
        headers=headers,
    )
    assert other.status_code == 201, other.text


async def test_failed_request_does_not_burn_the_key(flow: Any) -> None:
    headers = {"Idempotency-Key": "k-409"}
    claims = flow.author_claims()
    await flow.create_app("calc")
    clash = await flow.api.request(
        "POST",
        "/api/v1/apps",
        flow.AUTHOR,
        claims=claims,
        json={"slug": "calc", "name": "C", "team": "controlling"},
        headers=headers,
    )
    assert clash.status_code == 409
    assert clash.headers["content-type"].startswith("application/problem+json")
    assert clash.json()["type"] == "urn:papaia-studio:problem:slug_taken"


async def test_keyset_pagination(flow: Any) -> None:
    for index in range(5):
        await flow.create_app(f"app-{index}")
    seen: list[str] = []
    token = None
    while True:
        query = "/api/v1/apps?limit=2" + (f"&page_token={token}" if token else "")
        page = await flow.api.request("GET", query, flow.AUTHOR, claims=flow.author_claims())
        assert page.status_code == 200, page.text
        seen += [item["slug"] for item in page.json()["items"]]
        token = page.json()["next_page_token"]
        if token is None:
            break
    assert sorted(seen) == [f"app-{i}" for i in range(5)]
    bad = await flow.api.request(
        "GET", "/api/v1/apps?page_token=garbage", flow.AUTHOR, claims=flow.author_claims()
    )
    assert bad.status_code in {400, 422}


async def test_validation_errors_are_problem_details(flow: Any) -> None:
    response = await flow.api.request(
        "POST",
        "/api/v1/apps",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"slug": "Not A Slug"},
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "validation_failed"


async def test_security_headers_and_body_limit(api: Any) -> None:
    health = await api.client.get("/healthz")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    ready = await api.client.get("/readyz")
    assert ready.status_code == 200
    drain_state().begin()
    try:
        draining = await api.client.get("/readyz")
        assert draining.status_code == 503
        assert draining.json() == {"status": "draining"}
    finally:
        drain_state().reset()
    too_big = await api.request(
        "POST",
        "/api/v1/apps",
        "u-alice",
        content=b"x" * (26 * 1024 * 1024),
        headers={"Content-Type": "application/json"},
    )
    assert too_big.status_code == 413


async def test_expired_or_foreign_assertions_are_rejected(api: Any, token: Any) -> None:
    long_lived = token("u-alice", ttl=3600)
    response = await api.client.get("/api/v1/me", headers={"X-Papaia-Studio-Principal": long_lived})
    assert response.status_code == 401
    wrong_audience = token("u-alice", aud="gateway")
    response = await api.client.get(
        "/api/v1/me", headers={"X-Papaia-Studio-Principal": wrong_audience}
    )
    assert response.status_code == 401


async def test_downstream_tokens_are_never_principal_assertions(api: Any, signing_key: Any) -> None:
    """A connector token with aud=control-plane must not authenticate (A02/IAM-07)."""
    import time  # noqa: PLC0415

    import jwt  # noqa: PLC0415

    issuer, kid = "https://gateway.test", "test-key"  # see conftest
    now = int(time.time()) - 60
    claims = {
        "iss": issuer,
        "aud": "control-plane",
        "sub": "u-alice",
        "iat": now,
        "exp": now + 240,
        "ty_tenant": "acme",
        "ty_roles": ["platform_admin"],
    }
    plain = jwt.encode(claims, signing_key, algorithm="ES256", headers={"kid": kid, "typ": "JWT"})
    downstream = jwt.encode(
        {**claims, "act": {"sub": "app:x@1"}, "ty_scope": "tool:crm/find:read", "ty_app": "x"},
        signing_key,
        algorithm="ES256",
        headers={"kid": kid, "typ": "ty-principal+jwt"},
    )
    for forged in (plain, downstream):
        response = await api.client.get("/api/v1/me", headers={"X-Papaia-Studio-Principal": forged})
        assert response.status_code == 401


async def test_policy_changes_need_four_eyes(api: Any) -> None:
    from papaia_studio_core.presets import load_preset  # noqa: PLC0415

    admin = {"roles": ("platform_admin",)}
    content = load_preset("strict").model_dump_json()
    proposed = await api.request(
        "POST", "/api/v1/policies", "u-admin1", claims=admin, json={"content": content}
    )
    assert proposed.status_code == 201, proposed.text
    policy_id = proposed.json()["id"]
    assert proposed.json()["is_own"] is True
    seen = await api.request("GET", "/api/v1/policies", "u-admin2", claims=admin)
    assert [p["is_own"] for p in seen.json()["items"] if p["id"] == policy_id] == [False]
    detail = await api.request("GET", f"/api/v1/policies/{policy_id}", "u-admin1", claims=admin)
    assert detail.json()["is_own"] is True and detail.json()["content"]
    self_approve = await api.request(
        "POST", f"/api/v1/policies/{policy_id}:approve", "u-admin1", claims=admin
    )
    assert self_approve.status_code == 403
    approved = await api.request(
        "POST", f"/api/v1/policies/{policy_id}:approve", "u-admin2", claims=admin
    )
    assert approved.status_code == 200, approved.text
    presets = await api.request("GET", "/api/v1/presets", "u-alice")
    assert presets.json()["active_name"] == "strict"


async def test_exports_and_metrics(flow: Any) -> None:
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    auditor = {"roles": ("auditor",)}
    csv_export = await flow.api.request(
        "GET", "/api/v1/exports/inventory?format=csv", "u-aud", claims=auditor
    )
    assert csv_export.status_code == 200, csv_export.text
    assert csv_export.headers["content-type"].startswith("text/csv")
    assert "calc" in csv_export.text
    narrowed = await flow.api.request(
        "GET", "/api/v1/exports/inventory?q=CALC&kind=app", "u-aud", claims=auditor
    )
    assert [r["slug"] for r in narrowed.json()] == ["calc"]
    for query in ("q=nothing-like-this", "kind=legacy_tool", "tier=K", "recert_due=true"):
        none = await flow.api.request(
            "GET", f"/api/v1/exports/inventory?{query}", "u-aud", claims=auditor
        )
        assert none.status_code == 200, none.text
        assert none.json() == [], query
    bad = await flow.api.request(
        "GET", "/api/v1/exports/inventory?kind=secret", "u-aud", claims=auditor
    )
    assert bad.status_code == 422
    vvt = await flow.api.request("GET", "/api/v1/exports/vvt", "u-aud", claims=auditor)
    assert vvt.status_code == 200, vvt.text
    metrics = await flow.api.request("GET", "/api/v1/reports/metrics", "u-aud", claims=auditor)
    assert metrics.status_code == 200, metrics.text
    denied = await flow.api.request(
        "GET", "/api/v1/exports/inventory", flow.AUTHOR, claims=flow.author_claims()
    )
    assert denied.status_code == 403


def test_openapi_file_is_current() -> None:
    expected = json.dumps(openapi_document(), indent=2, sort_keys=True) + "\n"
    assert OPENAPI_FILE.read_text(encoding="utf-8") == expected, (
        "openapi.json is stale: run `uv run --package papaia-studio-control-plane "
        "python services/control-plane/scripts/export_openapi.py`"
    )


def test_gateway_denies_every_platform_role_by_default() -> None:
    """The gateway's built-in role deny-list must cover every control-plane role (IAM-04)."""
    from papaia_studio_control_plane.roles import Role  # noqa: PLC0415
    from papaia_studio_core.roles import PLATFORM_ROLE_NAMES  # noqa: PLC0415

    assert {role.value for role in Role} == PLATFORM_ROLE_NAMES


def test_app_host_credential_opens_only_the_kill_list(settings: Any) -> None:
    """A compromised app-host must not gain gateway-level internal access."""
    import pytest  # noqa: PLC0415
    from pydantic import SecretStr  # noqa: PLC0415

    from papaia_studio_control_plane.auth import check_internal_caller  # noqa: PLC0415
    from papaia_studio_control_plane.errors import ProblemError  # noqa: PLC0415

    configured = settings.model_copy(update={"internal_app_host_secret": SecretStr("a" * 40)})
    app_host = {"authorization": "Bearer " + "a" * 40}
    gateway = {"authorization": "Bearer " + "i" * 40}
    check_internal_caller(configured, app_host, path="/internal/v1/killswitch/releases")
    # The app-host polls the version counter before refetching the list.
    check_internal_caller(configured, app_host, path="/internal/v1/killswitch/version")
    check_internal_caller(configured, gateway, path="/internal/v1/policy-bundle")
    for path in (
        "/internal/v1/killswitch",
        "/internal/v1/policy-bundle",
        "/internal/v1/releases/resolve",
        "/internal/v1/drift-reports",
        "/internal/v1/tenants/acme/usage",
    ):
        with pytest.raises(ProblemError):
            check_internal_caller(configured, app_host, path=path)


def test_every_setting_is_documented() -> None:
    """Spec section 13: every ``PAPAIA_STUDIO_CP_*`` variable appears in configuration.md.

    Rows may group variables as ``PAPAIA_STUDIO_CP_X_Y`` / ``_Z``; a suffix then
    replaces the trailing part of the full name before it.
    """
    import re  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    from papaia_studio_control_plane.settings import ENV_PREFIX, Settings  # noqa: PLC0415

    doc = Path(__file__).parents[3] / "docs" / "operations" / "configuration.md"
    full: set[str] = set()
    grouped: list[tuple[str, str]] = []
    for line in doc.read_text(encoding="utf-8").splitlines():
        names = re.findall(r"`(PAPAIA_STUDIO_CP_[A-Z0-9_]+)`", line)
        full.update(names)
        for suffix in re.findall(r"`(_[A-Z0-9_]+)`", line):
            grouped.extend((name, suffix) for name in names)

    def documented(env: str) -> bool:
        if env in full:
            return True
        return any(
            env.endswith(suffix) and base.startswith(env[: -len(suffix)])
            for base, suffix in grouped
        )

    missing = sorted(
        env
        for env in (ENV_PREFIX + field.upper() for field in Settings.model_fields)
        if not documented(env)
    )
    assert missing == [], f"undocumented settings: {missing}"
