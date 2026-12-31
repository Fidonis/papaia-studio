"""Device sign-in, introspection, token exchange, channels and step-up (ADR-0021)."""

from __future__ import annotations

import base64
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
from gateway_testkit import BUILDER_MCP_SECRET, PUBLIC_URL, Harness, default_identity

from papaia_studio_gateway.channels import channel_allows, needs_step_up
from papaia_studio_gateway.oauth import Channel, format_user_code, normalize_user_code
from papaia_studio_gateway.web import CSRF_HEADER

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
BUILDER_RESOURCE = PUBLIC_URL + "/builder/mcp"


def _basic(client_id: str, secret: str) -> dict[str, str]:
    raw = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    return {**FORM, "Authorization": f"Basic {raw}"}


async def _post(harness: Harness, path: str, data: dict[str, str], **headers: str) -> Any:
    return await harness.client.post(path, data=data, headers={**FORM, **headers})


async def _start(harness: Harness, client_id: str = "papaia-studio-cli", **extra: str) -> Any:
    response = await _post(
        harness, "/gw/v1/oauth/device_authorization", {"client_id": client_id, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _poll(harness: Harness, device_code: str, client_id: str = "papaia-studio-cli") -> Any:
    return await _post(
        harness,
        "/gw/v1/oauth/token",
        {"grant_type": DEVICE_GRANT, "device_code": device_code, "client_id": client_id},
    )


async def _confirm(harness: Harness, user_code: str, decision: str = "approve") -> Any:
    page = await harness.client.get("/gw/v1/oauth/device", params={"user_code": user_code})
    assert page.status_code == 200, page.text
    return await harness.client.post(
        "/gw/v1/oauth/device",
        data={"csrf": harness.csrf, "user_code": user_code, "decision": decision},
        headers={**FORM, "Origin": PUBLIC_URL},
    )


async def _sign_in(harness: Harness, client_id: str = "papaia-studio-cli", **extra: str) -> Any:
    await harness.login()
    started = await _start(harness, client_id, **extra)
    await _confirm(harness, started["user_code"])
    # The CLI has no cookies: drop the shell session for the token calls.
    harness.client.cookies.clear()
    response = await _poll(harness, started["device_code"], client_id)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Metadata and device grant
# ---------------------------------------------------------------------------


async def test_metadata_lists_same_origin_endpoints(harness: Harness) -> None:
    meta = (await harness.client.get("/.well-known/oauth-authorization-server")).json()
    assert meta["issuer"] == PUBLIC_URL
    for key in ("device_authorization_endpoint", "token_endpoint", "introspection_endpoint"):
        assert meta[key].startswith(PUBLIC_URL + "/gw/v1/oauth/")
    assert DEVICE_GRANT in meta["grant_types_supported"]


async def test_device_flow_issues_cli_tokens(harness: Harness) -> None:
    await harness.login()
    started = await _start(harness)
    assert re.fullmatch(r"[B-Z]{4}-[B-Z]{4}", started["user_code"])
    assert started["verification_uri"] == PUBLIC_URL + "/gw/v1/oauth/device"
    assert started["expires_in"] == 600
    pending = await _poll(harness, started["device_code"])
    assert pending.json()["error"] == "authorization_pending"
    assert pending.headers["cache-control"] == "no-store"
    too_fast = await _poll(harness, started["device_code"])
    assert too_fast.json()["error"] == "slow_down"
    done = await _confirm(harness, started["user_code"])
    assert "Sign-in" in done.text or "Anmeldung" in done.text
    tokens = (await _poll(harness, started["device_code"])).json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["ty_channel"] == "cli"
    assert tokens["ty_class_ceiling"] == "internal"
    assert tokens["access_token"].startswith("tya_")
    assert tokens["refresh_token"].startswith("tyr_")
    # A device code works once.
    again = await _poll(harness, started["device_code"])
    assert again.json()["error"] == "invalid_grant"
    assert harness.sink.events("oauth_device_approved")


async def test_denied_and_expired_device_codes(harness: Harness) -> None:
    await harness.login()
    started = await _start(harness)
    denied = await _confirm(harness, started["user_code"], "deny")
    assert denied.status_code == 200
    assert (await _poll(harness, started["device_code"])).json()["error"] == "access_denied"
    late = await _start(harness)
    now = harness.gateway.clock()
    harness.gateway.clock = lambda: now + timedelta(minutes=11)
    assert (await _poll(harness, late["device_code"])).json()["error"] == "expired_token"
    page = await harness.client.get("/gw/v1/oauth/device", params={"user_code": late["user_code"]})
    assert page.status_code == 404


async def test_unknown_clients_and_bad_requests(harness: Harness) -> None:
    bad = await _post(harness, "/gw/v1/oauth/device_authorization", {"client_id": "evil"})
    assert bad.status_code == 401 and bad.json()["error"] == "invalid_client"
    # The confidential builder server cannot start a device sign-in for itself.
    server = await _post(
        harness, "/gw/v1/oauth/device_authorization", {"client_id": "papaia-studio-builder-mcp"}
    )
    assert server.status_code == 401
    target = await _post(
        harness,
        "/gw/v1/oauth/device_authorization",
        {"client_id": "papaia-studio-cli", "resource": "https://evil.example.com"},
    )
    assert target.json()["error"] == "invalid_target"
    repeated = await harness.client.post(
        "/gw/v1/oauth/token",
        content="grant_type=refresh_token&grant_type=" + DEVICE_GRANT,
        headers=FORM,
    )
    assert repeated.json()["error"] == "invalid_request"
    json_body = await harness.client.post("/gw/v1/oauth/token", json={"grant_type": "x"})
    assert json_body.json()["error"] == "invalid_request"
    unsupported = await _post(harness, "/gw/v1/oauth/token", {"grant_type": "password"})
    assert unsupported.json()["error"] == "unsupported_grant_type"


async def test_device_authorization_is_rate_limited(harness: Harness) -> None:
    statuses = []
    for _ in range(12):
        response = await _post(
            harness, "/gw/v1/oauth/device_authorization", {"client_id": "papaia-studio-cli"}
        )
        statuses.append(response.status_code)
    assert statuses[:10] == [200] * 10
    assert statuses[-1] == 429
    assert harness.sink.events("oauth_device_rate_limited")


# ---------------------------------------------------------------------------
# Confirmation page
# ---------------------------------------------------------------------------


async def test_confirmation_page_is_phishing_resistant(harness: Harness) -> None:
    anonymous = await harness.client.get("/gw/v1/oauth/device", params={"user_code": "BCDF-GHJK"})
    assert anonymous.status_code == 302
    assert anonymous.headers["location"].startswith("/gw/v1/auth/login?return_to=")
    await harness.login(default_identity(locale="en"))
    started = await _start(harness)
    page = await harness.client.get(
        "/gw/v1/oauth/device", params={"user_code": started["user_code"].lower()}
    )
    html = page.text
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
    # Not no-referrer: browsers would then send ``Origin: null`` on the form
    # POST and the cross-site check would refuse the person's own click.
    assert page.headers["referrer-policy"] == "same-origin"
    assert '<meta name="referrer" content="same-origin">' in html
    assert "script" not in html.lower()
    assert "papaia Studio command line" in html
    assert started["user_code"] in html
    assert "Only continue if you started this yourself just now." in html
    assert "never publish" in html.replace("can never publish", "never publish")
    # Deny comes first in reading order; approve is never pre-focused.
    assert html.index('value="deny"') < html.index('value="approve"')
    assert "autofocus" not in html
    german = await harness.login(default_identity(sub="u-dora", locale="de-DE"))
    assert german is not None
    page_de = await harness.client.get(
        "/gw/v1/oauth/device", params={"user_code": started["user_code"]}
    )
    assert "Fahren Sie nur fort" in page_de.text
    assert 'lang="de"' in page_de.text


async def test_confirmation_needs_the_form_csrf_token(harness: Harness) -> None:
    await harness.login()
    started = await _start(harness)
    forged = await harness.client.post(
        "/gw/v1/oauth/device",
        data={"csrf": "wrong", "user_code": started["user_code"], "decision": "approve"},
        headers={**FORM, "Origin": PUBLIC_URL},
    )
    assert forged.status_code == 403
    cross = await harness.client.post(
        "/gw/v1/oauth/device",
        data={"csrf": harness.csrf, "user_code": started["user_code"], "decision": "approve"},
        headers={**FORM, "Origin": "https://evil.example.com", "Sec-Fetch-Site": "cross-site"},
    )
    assert cross.status_code == 403
    assert (await _poll(harness, started["device_code"])).json()["error"] == (
        "authorization_pending"
    )


async def test_approving_a_device_needs_a_recent_sign_in(harness: Harness) -> None:
    """Security review 2026-12-30, L2: an old sign-in may deny, but not approve."""
    session = await harness.login()
    signed_in = session.created_at - timedelta(hours=2)
    await harness.sessions.create(replace(session, auth_time=signed_in))
    started = await _start(harness)
    code = started["user_code"]
    page = await harness.client.get("/gw/v1/oauth/device", params={"user_code": code})
    assert page.status_code == 303
    location = urlparse(page.headers["location"])
    assert location.path == "/gw/v1/auth/login"
    query = parse_qs(location.query)
    assert query["step_up"] == ["1"]
    assert query["return_to"] == [f"/gw/v1/oauth/device?user_code={code}"]
    form = {"csrf": harness.csrf, "user_code": code}
    approve = await harness.client.post(
        "/gw/v1/oauth/device",
        data=form | {"decision": "approve"},
        headers={**FORM, "Origin": PUBLIC_URL},
    )
    assert approve.status_code == 303
    assert approve.headers["location"].startswith("/gw/v1/auth/login?step_up=1&")
    assert harness.sink.events("step_up_required")
    assert (await _poll(harness, started["device_code"])).json()["error"] == (
        "authorization_pending"
    )
    deny = await harness.client.post(
        "/gw/v1/oauth/device",
        data=form | {"decision": "deny"},
        headers={**FORM, "Origin": PUBLIC_URL},
    )
    assert deny.status_code == 200
    assert (await _poll(harness, started["device_code"])).json()["error"] == "access_denied"
    # After a fresh sign-in the next device can be approved.
    await harness.sessions.create(replace(session, auth_time=datetime.now(UTC)))
    again = await _start(harness)
    assert (await _confirm(harness, again["user_code"])).status_code == 200
    assert (await _poll(harness, again["device_code"])).status_code == 200


async def test_enter_and_unknown_code_pages(harness: Harness) -> None:
    await harness.login()
    enter = await harness.client.get("/gw/v1/oauth/device")
    assert enter.status_code == 200 and 'name="user_code"' in enter.text
    unknown = await harness.client.get("/gw/v1/oauth/device", params={"user_code": "BCDF-GHJK"})
    assert unknown.status_code == 404
    assert harness.sink.events("oauth_device_code_unknown")
    malformed = await harness.client.get("/gw/v1/oauth/device", params={"user_code": "<script>"})
    assert "<script>" not in malformed.text


def test_user_code_format() -> None:
    assert normalize_user_code("bcdf-ghjk") == "BCDFGHJK"
    assert normalize_user_code("BCDF GHJK") == "BCDFGHJK"
    assert normalize_user_code("ABCD-EFGH") is None  # vowels are not in the alphabet
    assert normalize_user_code("BCD") is None
    assert format_user_code("BCDFGHJK") == "BCDF-GHJK"


# ---------------------------------------------------------------------------
# Refresh, revocation and own grants
# ---------------------------------------------------------------------------


async def test_refresh_rotates_and_reuse_revokes_the_grant(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    refresh = {"grant_type": "refresh_token", "client_id": "papaia-studio-cli"}
    rotated = await _post(
        harness, "/gw/v1/oauth/token", {**refresh, "refresh_token": tokens["refresh_token"]}
    )
    assert rotated.status_code == 200
    fresh = rotated.json()
    assert fresh["refresh_token"] != tokens["refresh_token"]
    stolen = await _post(
        harness, "/gw/v1/oauth/token", {**refresh, "refresh_token": tokens["refresh_token"]}
    )
    assert stolen.json()["error"] == "invalid_grant"
    assert harness.sink.events("oauth_refresh_reuse")
    # The whole grant is gone: the rotated tokens stop working too.
    api = await harness.client.get(
        "/api/v1/apps", headers={"Authorization": f"Bearer {fresh['access_token']}"}
    )
    assert api.status_code == 401


async def test_revocation_and_own_grant_management(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    await harness.login()
    grants = (await harness.client.get("/gw/v1/oauth/grants")).json()["items"]
    assert len(grants) == 1 and grants[0]["channel"] == "cli"
    no_csrf = await harness.client.delete(f"/gw/v1/oauth/grants/{grants[0]['id']}")
    assert no_csrf.status_code == 403
    gone = await harness.client.delete(
        f"/gw/v1/oauth/grants/{grants[0]['id']}",
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert gone.status_code == 204
    harness.client.cookies.clear()
    api = await harness.client.get(
        "/api/v1/apps", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert api.status_code == 401
    # RFC 7009: revoking an unknown token is not an error.
    assert (await _post(harness, "/gw/v1/oauth/revoke", {"token": "nope"})).status_code == 200


async def test_revoke_endpoint_ends_the_grant(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    await _post(harness, "/gw/v1/oauth/revoke", {"token": tokens["refresh_token"]})
    api = await harness.client.get(
        "/api/v1/apps", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert api.status_code == 401
    assert harness.sink.events("oauth_grant_revoked")


# ---------------------------------------------------------------------------
# Channels on the API proxy
# ---------------------------------------------------------------------------


async def test_cli_token_reaches_allowed_routes_with_channel_claims(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
    listed = await harness.client.get("/api/v1/apps", headers=bearer)
    assert listed.status_code == 201  # the fake control plane echoes
    assertion = harness.control_plane.proxied[-1].headers["x-papaia-studio-principal"]
    claims = jwt.decode(assertion, options={"verify_signature": False})
    assert claims["ty_channel"] == "cli"
    assert claims["ty_class_ceiling"] == "internal"
    assert claims["sub"] == "u-alice"
    # Bearer requests need no CSRF header: they carry no ambient credentials.
    commit = await harness.client.post(
        "/api/v1/apps/a1/drafts/main/commits", headers=bearer, json={}
    )
    assert commit.status_code == 201


async def test_cli_and_builder_tokens_never_publish_or_approve(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
    before = len(harness.control_plane.proxied)
    for method, path in [
        ("POST", "/api/v1/apps/a1/releases/r1:promote"),
        ("POST", "/api/v1/apps/a1/releases/r1:rollback"),
        ("POST", "/api/v1/reviews/v1:approve"),
        ("POST", "/api/v1/policies/p1:approve"),
        ("GET", "/api/v1/subjects/requests"),
        ("GET", "/api/v1/trail"),
        ("PUT", "/api/v1/apps/a1/owners"),
        ("POST", "/api/v1/apps/a1/releases/r1%3Apromote"),
        ("POST", "/api/v1/killswitches"),
    ]:
        response = await harness.client.request(method, path, headers=bearer)
        assert response.status_code in {403, 404}, (method, path, response.status_code)
    assert len(harness.control_plane.proxied) == before
    assert harness.sink.events("channel_forbidden")


async def test_builder_token_exchange_and_introspection(harness: Harness) -> None:
    tokens = await _sign_in(harness, "papaia-studio-builder", resource=BUILDER_RESOURCE)
    assert tokens["ty_channel"] == "builder"
    access = tokens["access_token"]
    # The builder token is for the MCP server, not for the API.
    api = await harness.client.get("/api/v1/apps", headers={"Authorization": f"Bearer {access}"})
    assert api.status_code == 401
    unauth = await _post(harness, "/gw/v1/oauth/introspect", {"token": access})
    assert unauth.status_code == 401
    wrong = await harness.client.post(
        "/gw/v1/oauth/introspect",
        data={"token": access},
        headers=_basic("papaia-studio-builder-mcp", "wrong"),
    )
    assert wrong.status_code == 401
    basic = _basic("papaia-studio-builder-mcp", BUILDER_MCP_SECRET)
    info = (
        await harness.client.post("/gw/v1/oauth/introspect", data={"token": access}, headers=basic)
    ).json()
    assert info["active"] is True
    assert info["aud"] == BUILDER_RESOURCE
    assert info["iss"] == PUBLIC_URL
    assert info["client_id"] == "papaia-studio-builder"
    assert info["ty_channel"] == "builder"
    assert info["ty_class_ceiling"] == "internal"
    exchanged = await harness.client.post(
        "/gw/v1/oauth/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": access,
            "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "audience": "papaia-studio-api",
        },
        headers=basic,
    )
    assert exchanged.status_code == 200, exchanged.text
    api_token = exchanged.json()
    assert "refresh_token" not in api_token
    assert api_token["issued_token_type"] == "urn:ietf:params:oauth:token-type:access_token"
    bearer = {"Authorization": f"Bearer {api_token['access_token']}"}
    assert (await harness.client.get("/api/v1/connectors", headers=bearer)).status_code == 201
    claims = jwt.decode(
        harness.control_plane.proxied[-1].headers["x-papaia-studio-principal"],
        options={"verify_signature": False},
    )
    assert claims["ty_channel"] == "builder"
    # Builder tokens cannot apply configuration (CLI only) nor publish.
    put = await harness.client.put("/api/v1/presets/midsize", headers=bearer, json={})
    assert put.status_code == 403
    promote = await harness.client.post("/api/v1/apps/a/releases/r:promote", headers=bearer)
    assert promote.status_code == 403
    # Exchanging a CLI token, or asking for another audience, fails.
    cli = await _sign_in(harness)
    for subject, audience in ((cli["access_token"], "papaia-studio-api"), (access, "evil")):
        refused = await harness.client.post(
            "/gw/v1/oauth/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": subject,
                "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "audience": audience,
            },
            headers=basic,
        )
        assert refused.status_code in {400, 401}
    # Introspection of an API token by the builder server: not its audience.
    hidden = (
        await harness.client.post(
            "/gw/v1/oauth/introspect", data={"token": cli["access_token"]}, headers=basic
        )
    ).json()
    assert hidden == {"active": False}


def test_channel_allowlist() -> None:
    assert channel_allows(Channel.SHELL, "POST", "apps/a/releases/r:promote")
    assert channel_allows(Channel.CLI, "GET", "apps")
    assert channel_allows(Channel.CLI, "HEAD", "apps/a")
    assert channel_allows(Channel.CLI, "PUT", "connectors/hr")
    assert not channel_allows(Channel.BUILDER, "PUT", "connectors/hr")
    # Config as code from the CLI: tool pins, preset proposals and the
    # control plane's config API; never for the builder, never approvals.
    assert channel_allows(Channel.CLI, "PUT", "connectors/hr/tools")
    assert channel_allows(Channel.CLI, "POST", "policies")
    assert channel_allows(Channel.CLI, "PUT", "config/connectors/hr")
    assert not channel_allows(Channel.BUILDER, "POST", "policies")
    assert not channel_allows(Channel.BUILDER, "PUT", "config/connectors/hr")
    assert not channel_allows(Channel.CLI, "POST", "policies/p:approve")
    assert not channel_allows(Channel.CLI, "POST", "config-changes/c:approve")
    assert not channel_allows(Channel.CLI, "DELETE", "apps/a")
    assert not channel_allows(Channel.CLI, "GET", "apps/a/exports")
    assert needs_step_up("POST", "apps/a/releases/r:promote")
    assert needs_step_up("POST", "subjects/requests/x:approve-erasure")
    # Second-person approvals of subject requests, config changes and the
    # tenant preset switch also need a recent sign-in.
    assert needs_step_up("POST", "subjects/requests/x:approve")
    assert needs_step_up("POST", "config-changes/c:approve")
    assert needs_step_up("POST", "admin/settings/preset")
    assert not needs_step_up("POST", "subjects/requests/x:reject")
    assert not needs_step_up("GET", "apps/a/releases/r:promote")
    assert not needs_step_up("POST", "apps/a/drafts")
    # SR-03: re-enabling apps, owners, catalog redirection and granted power
    # need a recent sign-in too; the rule is method-aware.
    for method, path in (
        ("POST", "killswitches/k:lift"),
        ("POST", "apps/a:unfreeze"),
        ("POST", "apps/a:restore"),
        ("PUT", "apps/a/owners"),
        ("PUT", "admin/settings"),
        ("PUT", "connectors/hr"),
        ("PUT", "views/v"),
        ("PUT", "llm-models/default"),
        ("PUT", "data-sources/erp"),
        ("PUT", "connectors/hr/tools"),
        ("PUT", "config/tenant-settings/default"),
        ("POST", "admin/users/u/qualifications"),
        ("POST", "admin/users/u/qualifications/e:revoke"),
    ):
        assert needs_step_up(method, path), (method, path)
    assert not needs_step_up("GET", "admin/settings")
    assert not needs_step_up("GET", "apps/a/owners")
    assert not needs_step_up("POST", "killswitches")


# ---------------------------------------------------------------------------
# Step-up for the shell
# ---------------------------------------------------------------------------


async def test_publishing_from_the_shell_needs_a_recent_sign_in(harness: Harness) -> None:
    session = await harness.login()
    headers = {CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
    fresh = await harness.client.post("/api/v1/apps/a/releases/r:promote", headers=headers)
    assert fresh.status_code == 201
    claims = jwt.decode(
        harness.control_plane.proxied[-1].headers["x-papaia-studio-principal"],
        options={"verify_signature": False},
    )
    assert claims["ty_channel"] == "shell"
    assert claims["auth_time"] == int(session.created_at.timestamp())
    now = harness.gateway.clock()
    harness.gateway.clock = lambda: now + timedelta(minutes=16)
    forwarded = len(harness.control_plane.proxied)
    stale = await harness.client.post("/api/v1/apps/a/releases/r:promote", headers=headers)
    assert stale.status_code == 401
    # An encoded colon is the same route and needs the same step-up.
    encoded = await harness.client.post("/api/v1/apps/a/releases/r%3Apromote", headers=headers)
    assert encoded.status_code == 401, encoded.text
    assert encoded.json()["code"] == "step_up_required"
    assert len(harness.control_plane.proxied) == forwarded
    body = stale.json()
    assert body["code"] == "step_up_required"
    query = parse_qs(urlparse(body["step_up_url"]).query)
    assert query == {"step_up": ["1"]}
    # Everything else keeps working with the older sign-in.
    assert (await harness.client.post("/api/v1/apps", headers=headers)).status_code == 201
    # SR-03: lifting a kill switch or redirecting a connector is a step-up action too.
    for method, path in (
        ("POST", "/api/v1/killswitches/k:lift"),
        ("PUT", "/api/v1/connectors/hr"),
    ):
        refused = await harness.client.request(method, path, headers=headers, json={})
        assert refused.status_code == 401, (method, path)
        assert refused.json()["code"] == "step_up_required"
    assert not [r for r in harness.control_plane.proxied if b":lift" in r.url.raw_path]
    assert not [r for r in harness.control_plane.proxied if r.method == "PUT"]


async def test_unknown_bearer_tokens_are_rejected(harness: Harness) -> None:
    for header in ("Bearer tya_unknown", "Bearer " + "x" * 300, "Basic abc"):
        response = await harness.client.get("/api/v1/apps", headers={"Authorization": header})
        assert response.status_code == 401
    assert harness.control_plane.proxied == []


async def test_proxy_requests_carry_no_bearer_upstream(harness: Harness) -> None:
    tokens = await _sign_in(harness)
    await harness.client.get(
        "/api/v1/apps", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    sent: httpx.Request = harness.control_plane.proxied[-1]
    assert "authorization" not in sent.headers
