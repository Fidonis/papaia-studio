"""SCIM pass-through (M6, ADR-0050 item 5): reachable for the IdP, useless for anything else."""

from __future__ import annotations

import pytest
from gateway_testkit import Harness

from papaia_studio_gateway.routes_scim import upstream_scim_path
from papaia_studio_gateway.web import SESSION_COOKIE

BEARER = {"Authorization": "Bearer " + "s" * 40}


async def test_forwards_the_bearer_and_body_without_identity_headers(harness: Harness) -> None:
    """The control plane checks the SCIM token; the gateway adds no principal."""
    response = await harness.client.patch(
        "/scim/v2/Users/u-1",
        content=b'{"Operations":[{"op":"replace","path":"active","value":false}]}',
        headers={**BEARER, "Content-Type": "application/scim+json", "X-Extra": "1"},
    )
    assert response.status_code == 201, response.text
    sent = harness.control_plane.proxied[-1]
    assert sent.method == "PATCH"
    assert sent.url.path == "/scim/v2/Users/u-1"
    assert sent.headers["authorization"] == BEARER["Authorization"]
    assert "x-papaia-studio-principal" not in sent.headers
    assert "x-extra" not in sent.headers
    assert b'"active"' in sent.content
    # Only content headers come back; no cookies from upstream.
    assert "set-cookie" not in response.headers
    assert "x-internal" not in response.headers
    assert response.headers["content-type"] == "application/scim+json"
    assert response.headers["cache-control"] == "no-store"


async def test_query_parameters_are_forwarded(harness: Harness) -> None:
    """``filter`` lookups of SCIM clients reach the control plane unchanged."""
    response = await harness.client.get(
        "/scim/v2/Users", params={"filter": 'userName eq "bob"'}, headers=BEARER
    )
    assert response.status_code == 201
    assert harness.control_plane.proxied[-1].url.params["filter"] == 'userName eq "bob"'


async def test_requires_a_bearer_token(harness: Harness) -> None:
    """No token: refused at the gateway, nothing forwarded."""
    before = len(harness.control_plane.proxied)
    response = await harness.client.get("/scim/v2/Users")
    assert response.status_code == 401
    assert response.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert len(harness.control_plane.proxied) == before


async def test_never_rides_on_a_browser_session(harness: Harness) -> None:
    """A session cookie or a cross-site browser request is refused (no ambient authority)."""
    before = len(harness.control_plane.proxied)
    harness.client.cookies.set(SESSION_COOKIE, "abc")
    with_cookie = await harness.client.get("/scim/v2/Users", headers=BEARER)
    harness.client.cookies.clear()
    cross_site = await harness.client.get(
        "/scim/v2/Users", headers={**BEARER, "Sec-Fetch-Site": "cross-site"}
    )
    assert with_cookie.status_code == 403
    assert cross_site.status_code == 403
    assert len(harness.control_plane.proxied) == before


async def test_upstream_errors_pass_through(harness: Harness) -> None:
    """A control-plane error status reaches the SCIM client unchanged."""
    harness.control_plane.fail = True
    response = await harness.client.get("/scim/v2/Users", headers=BEARER)
    harness.control_plane.fail = False
    assert response.status_code == 503


async def test_body_limit(harness: Harness) -> None:
    """More than 1 MiB is refused before anything is forwarded."""
    response = await harness.client.post(
        "/scim/v2/Users", content=b"x" * (1024 * 1024 + 1), headers=BEARER
    )
    assert response.status_code == 413


@pytest.mark.parametrize(
    "path",
    ["", "../internal/v1/revocations", "Users/../../internal", "a//b", "a/%2e%2e", "a\\b", "a\x00"],
)
def test_paths_that_could_leave_scim_are_refused(path: str) -> None:
    """Dot segments, empty segments, encodings and control characters never pass."""
    assert upstream_scim_path(path) is None


def test_segments_are_reencoded() -> None:
    """A segment cannot introduce a separator upstream."""
    assert upstream_scim_path("Users/a b:c") == "/scim/v2/Users/a%20b:c"
    assert upstream_scim_path("x" * 600) is None


async def test_encoded_traversal_from_the_wire_is_refused(harness: Harness) -> None:
    """``%2e%2e`` arrives decoded as ``..`` and is refused before forwarding."""
    before = len(harness.control_plane.proxied)
    response = await harness.client.get("/scim/v2/Users/%2e%2e/%2e%2e/internal", headers=BEARER)
    assert response.status_code == 404
    assert len(harness.control_plane.proxied) == before
