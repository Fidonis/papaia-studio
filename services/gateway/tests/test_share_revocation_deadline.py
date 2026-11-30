"""A revoked share ends access within 60 s (STU-11-A3, spec S-13 no. 5).

The control plane answers "not visible" on the next request after a
revocation and moves the policy version. The gateway drops its cached
releases when it sees the new version (one poll, about a second) and in any
case serves a cached release for at most 15 s, so a lost poll cannot stretch
the deadline.
"""

from __future__ import annotations

import base64

import httpx
import pytest

from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.controlplane import ControlPlaneClient
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.state import MAX_RELEASE_CACHE_SECONDS, PolicyState

KEY32 = base64.b64encode(bytes(range(32))).decode()
DEADLINE = 60.0
POLL = 1.0

ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
    "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY32,
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://control-plane:8000",
    "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY32,
}

RELEASE = {
    "tenant": "acme",
    "app_id": "a1",
    "slug": "kpi-board",
    "name": "KPI board",
    "release_id": "r1",
    "status": "reviewed",
    "reviewed": True,
    "manifest": {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "kpi-board", "name": "KPI board", "team": "controlling"},
        "spec": {"runtime": "static", "entry": "index.html", "visibility": {"reach": "team"}},
    },
    "approved_scopes": [],
    "author": {"sub": "u-anna", "tenant": "acme"},
    "owners": ["u-anna"],
    "tool_pins": {},
    "system_prompts": [],
}


def test_the_release_cache_never_outlives_15_seconds() -> None:
    assert MAX_RELEASE_CACHE_SECONDS == 15.0  # noqa: PLR2004
    assert load_settings(ENV).release_cache_ttl <= MAX_RELEASE_CACHE_SECONDS
    assert load_settings(ENV | {"PAPAIA_STUDIO_RELEASE_CACHE_TTL": "15"}).release_cache_ttl == 15  # noqa: PLR2004
    with pytest.raises(ConfigError, match="RELEASE_CACHE_TTL"):
        load_settings(ENV | {"PAPAIA_STUDIO_RELEASE_CACHE_TTL": "30"})


class _ControlPlane:
    """Control plane double: the share can be revoked, which moves the policy version."""

    def __init__(self) -> None:
        self.shared = True
        self.policy_version = 1
        self.resolves = 0

    def revoke(self) -> None:
        self.shared = False
        self.policy_version += 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/killswitch/version"):
            return httpx.Response(
                200,
                json={"version": 1, "policy_version": self.policy_version, "revocation_seq": 0},
            )
        if request.url.path.endswith("/killswitch"):
            return httpx.Response(200, json={"version": 1, "switches": []})
        if request.url.path.endswith("/releases/resolve"):
            self.resolves += 1
            return httpx.Response(200, json=RELEASE) if self.shared else httpx.Response(404)
        return httpx.Response(404)


async def _opens(state: PolicyState) -> bool:
    try:
        await state.release(
            tenant="acme", slug="kpi-board", release_id="r1", sub="u-ben", assertion="a"
        )
    except RpcError as exc:
        assert exc.code is ErrorCode.NOT_FOUND
        return False
    return True


@pytest.mark.parametrize("polls", [True, False])
async def test_revocation_reaches_the_gateway_within_the_deadline(polls: bool) -> None:
    """With polling the next poll clears the cache; without, the TTL bound does."""
    cp = _ControlPlane()
    now = [0.0]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(cp.handler), base_url="http://cp"
    ) as http:
        state = PolicyState(
            ControlPlaneClient(http, internal_secret="s"),
            poll_interval=POLL,
            max_staleness=5,
            release_ttl=load_settings(ENV).release_cache_ttl,
            monotonic=lambda: now[0],
        )
        await state.poll_once()
        assert await _opens(state)
        cp.revoke()
        revoked_at = now[0]
        while await _opens(state):
            now[0] += POLL
            if polls:
                await state.poll_once()
            assert now[0] - revoked_at <= DEADLINE
        elapsed = now[0] - revoked_at
        assert elapsed <= (POLL if polls else MAX_RELEASE_CACHE_SECONDS + POLL)
