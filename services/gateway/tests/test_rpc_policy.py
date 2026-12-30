"""End-to-end RPC tests through the real application: CSRF, identity binding, policy."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import jwt
import pytest
from gateway_testkit import (
    APP_ID,
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    Harness,
    author_doc,
    build_harness,
    core_error,
    default_identity,
    manifest_dict,
    release_doc,
)

from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.web import CSRF_COOKIE


def _bearer_claims(harness: Harness, audience: str) -> dict[str, Any]:
    assert harness.mcp is not None
    auth = [h["authorization"] for h in harness.mcp.seen_headers if "authorization" in h]
    assert auth, "the connector received no token"
    token = auth[-1].removeprefix("Bearer ")
    return harness.tokens.verify(token, audience=audience)


# ---------------------------------------------------------------------------
# CSRF and session
# ---------------------------------------------------------------------------


async def test_rpc_without_session_is_session_expired(harness: Harness) -> None:
    response = await harness.rpc("app.info")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_expired"


async def test_csrf_header_is_required(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info", csrf="")
    assert response.status_code == 403
    assert response.json()["ok"] is False
    assert core_error(response) == {"code": "csrf_failed", "message_key": "gateway.csrf_failed"}
    assert harness.sink.events("csrf_failure")


async def test_csrf_header_must_match_cookie_and_session(harness: Harness) -> None:
    await harness.login()
    forged = "x" * 43
    harness.client.cookies.set(CSRF_COOKIE, forged, domain="tools.example.com")
    # Header equals cookie, but neither belongs to the session (cookie injection).
    response = await harness.rpc("app.info", csrf=forged)
    assert response.status_code == 403


async def test_cross_site_origin_is_rejected_even_with_token(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/rpc",
        json={
            "v": 1,
            "id": "1",
            "app_id": APP_ID,
            "app_slug": SLUG,
            "version": RELEASE_ID,
            "method": "app.info",
            "params": {},
        },
        headers={"X-Papaia-Studio-CSRF": harness.csrf, "Origin": "https://evil.example"},
    )
    assert response.status_code == 403


async def test_valid_call_returns_app_info(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info")
    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "result": {
            "slug": SLUG,
            "name": "Purchase requests",
            "version": RELEASE_ID,
            "status": "reviewed",
            "speech": False,
            "image_models": [],
            "assignments": True,
            # What the person may do, so that a page can be left out for others.
            "tables": {"requests": ["read", "insert", "update", "delete"]},
        },
    }
    assert response.headers["cache-control"] == "no-store"


async def test_user_me_reveals_only_display_name_and_locale(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("user.me")
    assert response.json()["result"] == {"display_name": "Alice Example", "locale": "de-DE"}


async def test_unknown_envelope_fields_and_methods_are_rejected(harness: Harness) -> None:
    await harness.login()
    body = {
        "v": 1,
        "id": "1",
        "app_id": APP_ID,
        "app_slug": SLUG,
        "version": RELEASE_ID,
        "method": "app.info",
        "params": {},
        "tenant": "other",
    }
    response = await harness.client.post(
        "/gw/v1/rpc", json=body, headers={"X-Papaia-Studio-CSRF": harness.csrf}
    )
    assert response.json()["error"]["code"] == "invalid_params"
    response = await harness.rpc("ui.copy", {"text": "x"})
    assert response.json()["error"]["code"] == "method_not_allowed"
    response = await harness.rpc("app.info", {"app_id": "other"})
    assert response.json()["error"]["code"] == "invalid_params"


async def test_duplicate_json_keys_are_rejected(harness: Harness) -> None:
    await harness.login()
    raw = (
        '{"v":1,"id":"1","app_id":"app-1","app_slug":"purchase-requests","version":"r1",'
        '"method":"app.info","params":{},"method":"user.me"}'
    )
    response = await harness.client.post(
        "/gw/v1/rpc",
        content=raw,
        headers={"X-Papaia-Studio-CSRF": harness.csrf, "Content-Type": "application/json"},
    )
    assert response.json()["error"]["code"] == "invalid_params"


async def test_oversized_body_is_413(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info", {"pad": "x" * 300_000})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


async def test_unknown_release_is_not_found(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("app.info", version="r999")
    assert core_error(response) == {"code": "not_found", "message_key": "gateway.not_found"}


# ---------------------------------------------------------------------------
# Identity binding and downstream tokens
# ---------------------------------------------------------------------------


async def test_spoofed_app_id_is_ignored(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "data.call",
        {"connector": "docs", "tool": "search_documents", "args": {"query": "x"}},
        app_id="app-of-someone-else",
    )
    assert response.json()["ok"] is True
    claims = _bearer_claims(harness, "connector:docs")
    assert claims["ty_app"] == APP_ID
    assert claims["act"] == {"sub": f"app:{APP_ID}@{RELEASE_ID}"}
    assert harness.sink.events("app_id_mismatch")


async def test_sts_token_claims_for_connector_call(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    result = response.json()["result"]
    assert len(result["rows"]) == 10
    claims = _bearer_claims(harness, "connector:docs")
    assert claims["iss"] == PUBLIC_URL
    assert claims["aud"] == "connector:docs"
    assert claims["sub"] == "u-alice"
    assert claims["ty_ver"] == RELEASE_ID
    assert claims["ty_tenant"] == TENANT
    assert claims["ty_scope"] == "tool:docs/search_documents:read"
    assert claims["exp"] - claims["iat"] <= 300
    # A token minted for one connector is useless at another audience.
    token = harness.mcp.seen_headers[-1]["authorization"].removeprefix("Bearer ")  # type: ignore[union-attr]
    with pytest.raises(jwt.InvalidAudienceError):
        harness.tokens.verify(token, audience="connector:hr")


async def test_role_denylist_never_reaches_tokens(harness: Harness) -> None:
    await harness.login()
    await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    claims = _bearer_claims(harness, "connector:docs")
    assert claims["ty_roles"] == ["employee"]
    assert "platform_admin" not in str(claims)


async def test_principal_assertion_is_sent_on_resolve(harness: Harness) -> None:
    await harness.login()
    await harness.rpc("app.info")
    assertion = harness.control_plane.resolve_assertions[-1]
    claims = harness.tokens.verify(assertion, audience="control-plane")
    assert claims["sub"] == "u-alice"
    assert claims["ty_tenant"] == TENANT
    # Administrative roles are needed by the control plane (ADR-0016).
    assert "platform_admin" in claims["ty_roles"]


# ---------------------------------------------------------------------------
# Policy rules
# ---------------------------------------------------------------------------


async def test_undeclared_scope_is_denied(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "get_secret_document", "args": {}}
    )
    assert core_error(response) == {"code": "undeclared", "message_key": "policy.undeclared"}
    assert harness.mcp is not None and not harness.mcp.seen_headers
    denies = [r for r in harness.sink.access() if r.get("decision") == "deny"]
    assert denies[-1]["reason_code"] == "undeclared"
    assert "u-alice" not in str(denies[-1])


async def test_unapproved_scope_is_denied(harness: Harness) -> None:
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["approved_scopes"] = [s for s in release["approved_scopes"] if "search" not in s]
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["error"]["code"] == "unapproved"


async def test_user_without_group_is_forbidden(harness: Harness) -> None:
    await harness.login(default_identity(groups=frozenset({"purchasing"})))
    response = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert response.json()["error"]["code"] == "user_forbidden"


async def test_author_ceiling_applies_to_unreviewed_release(harness: Harness) -> None:
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release.update(reviewed=False, status="draft", author=author_doc(groups=["purchasing"]))
    await harness.login()  # Alice is in "hr", the author is not
    response = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert core_error(response) == {
        "code": "author_ceiling",
        "message_key": "policy.author_ceiling",
    }
    # The same release, once reviewed, may use Alice's rights.
    release.update(reviewed=True, status="reviewed")
    harness.gateway.state._releases.clear()  # noqa: SLF001 - simulate cache expiry
    response = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert response.json()["ok"] is True


async def test_constraint_mismatch_is_denied(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "data.call",
        {"connector": "docs", "tool": "delete_document", "args": {"folder": "finance", "id": "1"}},
    )
    assert response.json()["error"]["code"] == "constraint"


async def test_destructive_call_needs_confirmation_channel(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "data.call",
        {"connector": "docs", "tool": "delete_document", "args": {"folder": "scratch", "id": "1"}},
    )
    assert response.json()["error"]["code"] == "confirmation_required"


async def test_schema_drift_denies_and_reports(harness: Harness) -> None:
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"]["docs/search_documents"] = "sha256:" + "0" * 64
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert core_error(response) == {
        "code": "schema_drift",
        "message_key": "policy.schema_drift",
    }
    report = harness.control_plane.drift_reports[-1]
    assert report["tool"] == "search_documents"
    assert report["observed_hash"] == harness.mcp.pins["search_documents"]  # type: ignore[union-attr]
    # The live definition travels with the report so an administrator can
    # accept it with ``:pin`` (ADR-0023); the name is the path, not material.
    observed = report["observed_definition"]
    assert set(observed) == {"description", "inputSchema", "outputSchema"}
    assert observed["inputSchema"]["properties"]["query"]
    assert harness.sink.events("schema_drift")


async def test_unpinned_tool_is_schema_drift_without_contacting_connector(
    harness: Harness,
) -> None:
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {}
    await harness.login()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["error"]["code"] == "schema_drift"
    assert harness.mcp is not None and not harness.mcp.seen_headers


async def test_rate_limit_after_policy(control_plane: Any, mcp_fixture: Any) -> None:

    h = build_harness(control_plane, mcp=mcp_fixture, user_bucket=BucketSpec(0.001, 1))
    await h.gateway.state.poll_once()
    await h.login()
    ok = await h.rpc("data.call", {"connector": "docs", "tool": "nope", "args": {}})
    assert ok.json()["error"]["code"] == "undeclared"  # denials consume no tokens
    first = await h.rpc("store.query", {"table": "requests"})
    assert first.json()["error"]["code"] == "unavailable"  # allowed by policy, no store
    second = await h.rpc("store.query", {"table": "requests"})
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"
    assert int(second.headers["retry-after"]) >= 1
    await h.client.aclose()


async def test_private_release_is_invisible_to_others(harness: Harness) -> None:
    manifest = manifest_dict()
    manifest["spec"]["visibility"] = {"reach": "private"}
    harness.control_plane.add_release(release_doc(manifest=manifest, release_id="r2"))
    await harness.login()
    response = await harness.rpc("app.info", version="r2")
    assert response.json()["error"]["code"] == "not_found"


async def test_team_reach_with_groups_admits_the_team_and_the_groups(harness: Harness) -> None:
    """Listed groups widen a team app; the team keeps access (as in the control plane)."""
    manifest = manifest_dict()
    manifest["spec"]["visibility"] = {"reach": "team", "groups": ["finance"]}
    harness.control_plane.add_release(release_doc(manifest=manifest, release_id="r3"))
    await harness.login(default_identity(sub="u-team", groups=frozenset({"purchasing"})))
    assert (await harness.rpc("app.info", version="r3")).json()["ok"] is True
    await harness.login(default_identity(sub="u-finance", groups=frozenset({"finance"})))
    assert (await harness.rpc("app.info", version="r3")).json()["ok"] is True
    await harness.login(default_identity(sub="u-sales", groups=frozenset({"sales"})))
    response = await harness.rpc("app.info", version="r3")
    assert response.json()["error"]["code"] == "not_found"


async def test_deny_burst_is_a_security_event(harness: Harness) -> None:
    await harness.login()
    for _ in range(5):
        await harness.rpc("data.call", {"connector": "docs", "tool": "nope", "args": {}})
    events = harness.sink.events("deny_burst")
    assert len(events) == 1
    assert events[0]["count"] == 5


# ---------------------------------------------------------------------------
# Kill switch
# ---------------------------------------------------------------------------


async def test_kill_switch_takes_effect_within_polling_window(harness: Harness) -> None:
    await harness.login()
    assert (await harness.rpc("app.info")).json()["ok"] is True
    harness.gateway.state.start()
    try:
        harness.control_plane.kill("app", APP_ID)
        killed_at = time.monotonic()
        while True:
            response = await harness.rpc("app.info")
            if not response.json()["ok"]:
                break
            assert time.monotonic() - killed_at < 2.0, "kill switch not effective within 2 s"
            await asyncio.sleep(0.02)
        assert core_error(response) == {
            "code": "killed",
            "message_key": "policy.killed",
            "module_code": "STUDIO-HALT-001",
        }
        assert time.monotonic() - killed_at < 2.0
        assert harness.sink.events("killswitch_applied")
    finally:
        await harness.gateway.state.stop()


async def test_scope_kill_switch_stops_only_that_scope(harness: Harness) -> None:
    await harness.login()
    harness.control_plane.kill("scope", "tool:docs/search_documents")
    await harness.gateway.state.poll_once()
    response = await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
    )
    assert response.json()["error"]["code"] == "killed"
    assert (await harness.rpc("app.info")).json()["ok"] is True


async def test_stale_kill_switch_state_fails_closed(harness: Harness) -> None:
    await harness.login()
    harness.gateway.state._last_ok = time.monotonic() - 3600  # noqa: SLF001
    response = await harness.rpc("app.info")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
    assert response.headers["retry-after"] == "2"


async def test_random_slugs_cannot_flood_the_control_plane(
    control_plane: Any, mcp_fixture: Any
) -> None:
    """SR-09: a per-session bucket sits in front of release resolution."""
    h = build_harness(control_plane, mcp=mcp_fixture, user_bucket=BucketSpec(0.001, 1))
    await h.gateway.state.poll_once()
    await h.login()
    codes = []
    for i in range(8):
        response = await h.rpc("app.info", version=f"nope-{i}")
        codes.append(response.status_code)
    assert codes[:4] == [200] * 4  # not_found envelopes
    assert set(codes[4:]) == {429}
    await h.client.aclose()
