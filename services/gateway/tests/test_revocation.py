"""Back-channel logout, the revocation feed and grant refresh (SR-10/M6)."""

from __future__ import annotations

import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import respx
from gateway_testkit import ISSUER, TENANT, Harness, default_identity
from test_auth import IDP_KEY, FakeIdp

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.crypto import new_token, token_digest
from papaia_studio_gateway.oauth import (
    Channel,
    Grant,
    MemoryOAuthStore,
    OAuthServer,
    OAuthSettings,
)
from papaia_studio_gateway.oidc import BACKCHANNEL_EVENT, TokenResponse
from papaia_studio_gateway.sessions import KioskInfo, Session, seal_tokens

LOGOUT = "/gw/v1/auth/backchannel-logout"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def _logout_token(**overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": "papaia-studio",
        "iat": now,
        "exp": now + 120,
        "jti": str(uuid.uuid4()),
        "sub": "u-alice",
        "sid": "idp-session-1",
        "events": {BACKCHANNEL_EVENT: {}},
    }
    claims.update(overrides)
    for key in [k for k, v in claims.items() if v is None]:
        del claims[key]
    return jwt.encode(claims, IDP_KEY, algorithm="ES256", headers={"kid": "idp-1"})


async def _session(
    harness: Harness,
    *,
    sub: str = "u-alice",
    sid: str | None = None,
    kiosk: KioskInfo | None = None,
) -> bytes:
    now = datetime.now(UTC)
    tokens = TokenResponse("at", "idt", "rt", None)
    session = Session(
        id_hash=token_digest(new_token()),
        identity=default_identity(sub=sub),
        sealed_tokens=seal_tokens(harness.gateway.sealed, tokens),
        csrf_hash=token_digest(new_token()),
        created_at=now,
        last_seen=now,
        expires_at=now + timedelta(hours=1),
        idp_sid=sid,
        kind="kiosk" if kiosk else "personal",
        kiosk=kiosk,
    )
    await harness.sessions.create(session)
    return session.id_hash


async def _alive(harness: Harness, id_hash: bytes) -> bool:
    return await harness.sessions.get(id_hash) is not None


def _grant(sub: str = "u-alice", **overrides: Any) -> Grant:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": new_token(),
        "tenant": TENANT,
        "sub": sub,
        "client_id": "papaia-studio-cli",
        "channel": Channel.CLI,
        "ceiling": DataClass.INTERNAL,
        "identity": default_identity(sub=sub),
        "created_at": now,
        "expires_at": now + timedelta(hours=8),
        "identity_refreshed_at": now,
    }
    values.update(overrides)
    return Grant(**values)


# ---------------------------------------------------------------- back-channel


@respx.mock(assert_all_called=False)
async def test_logout_with_sid_ends_only_that_idp_session(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    first = await _session(harness, sid="idp-session-1")
    second = await _session(harness, sid="idp-session-2")
    response = await harness.client.post(
        LOGOUT, content=f"logout_token={_logout_token()}", headers=FORM
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert not await _alive(harness, first)
    assert await _alive(harness, second)
    assert harness.control_plane.reported_revocations == [
        (TENANT, {"sub": "u-alice", "kind": "logout_session", "sid": "idp-session-1"})
    ]


@respx.mock(assert_all_called=False)
async def test_logout_without_sid_ends_every_session_and_grant(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    sessions = [await _session(harness, sid=f"s{i}") for i in range(2)]
    other = await _session(harness, sub="u-bob")
    assert harness.gateway.oauth is not None
    await harness.gateway.oauth.store.put_grant(_grant())
    response = await harness.client.post(
        LOGOUT, content=f"logout_token={_logout_token(sid=None)}", headers=FORM
    )
    assert response.status_code == 200
    assert not any([await _alive(harness, s) for s in sessions])
    assert await _alive(harness, other)
    store = harness.gateway.oauth.store
    assert isinstance(store, MemoryOAuthStore)
    assert all(g.revoked_at is not None for g in store.grants.values())
    assert harness.control_plane.reported_revocations[-1][1]["kind"] == "logout_all"
    assert harness.sink.events("grant_revoked_deprovisioned")


@pytest.mark.parametrize(
    "overrides",
    [
        {"nonce": "n"},  # an ID token replayed as a logout token
        {"events": {}},
        {"aud": "someone-else"},
        {"iss": "https://evil.example.com"},
        {"sub": None, "sid": None},
        {"iat": int(time.time()) - 3600, "exp": int(time.time()) + 60},
    ],
)
@respx.mock(assert_all_called=False)
async def test_invalid_logout_tokens_are_a_bare_400(
    harness: Harness, respx_mock: respx.MockRouter, overrides: dict[str, Any]
) -> None:
    FakeIdp(respx_mock)
    kept = await _session(harness, sid="idp-session-1")
    response = await harness.client.post(
        LOGOUT, content=f"logout_token={_logout_token(**overrides)}", headers=FORM
    )
    assert response.status_code == 400
    assert response.content == b""
    assert await _alive(harness, kept)
    assert harness.sink.events("backchannel_logout_rejected")


@respx.mock(assert_all_called=False)
async def test_replayed_logout_token_is_refused(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    token = _logout_token()
    first = await harness.client.post(LOGOUT, content=f"logout_token={token}", headers=FORM)
    second = await harness.client.post(LOGOUT, content=f"logout_token={token}", headers=FORM)
    assert (first.status_code, second.status_code) == (200, 400)


@respx.mock(assert_all_called=False)
async def test_logout_signed_by_another_key_is_refused(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415

    FakeIdp(respx_mock)
    now = int(time.time())
    forged = jwt.encode(
        {
            "iss": ISSUER,
            "aud": "papaia-studio",
            "iat": now,
            "jti": "j",
            "sub": "u-alice",
            "events": {BACKCHANNEL_EVENT: {}},
        },
        ec.generate_private_key(ec.SECP256R1()),
        algorithm="ES256",
        headers={"kid": "idp-1"},
    )
    response = await harness.client.post(LOGOUT, content=f"logout_token={forged}", headers=FORM)
    assert response.status_code == 400


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        ("logout_token=x", {"Content-Type": "application/json"}),
        ("", FORM),
        ("logout_token=a&logout_token=b", FORM),
    ],
)
async def test_malformed_logout_requests_are_400(
    harness: Harness, body: str, headers: dict[str, str]
) -> None:
    response = await harness.client.post(LOGOUT, content=body, headers=headers)
    assert response.status_code == 400


# ------------------------------------------------------------------ the feed


async def test_first_feed_run_starts_at_the_current_position(harness: Harness) -> None:
    alice = await _session(harness)
    harness.control_plane.add_revocation(sub="u-alice", kind="deactivated")
    revocation = harness.gateway.revocation
    assert revocation is not None
    assert await revocation.apply_feed(1) == 0
    # Entries from before the gateway existed are not replayed.
    assert await _alive(harness, alice)
    assert await revocation.store.last_seq() == 1


async def test_feed_entries_end_sessions_grants_and_devices(harness: Harness) -> None:
    revocation = harness.gateway.revocation
    assert revocation is not None and harness.gateway.oauth is not None
    await revocation.store.set_last_seq(0)
    device = "0f0e0d0c-0000-4000-8000-000000000001"
    kiosk = KioskInfo(device, "Terminal 3", 60, 30, False, frozenset())
    alice = await _session(harness)
    bob = await _session(harness, sub="u-bob", sid="bob-sid")
    bob_other = await _session(harness, sub="u-bob", sid="bob-sid-2")
    terminal = await _session(harness, sub="u-carol", kiosk=kiosk)
    carol = await _session(harness, sub="u-carol")
    store = harness.gateway.oauth.store
    assert isinstance(store, MemoryOAuthStore)
    await store.put_grant(_grant("u-dave"))
    cp = harness.control_plane
    cp.add_revocation(sub="u-alice", kind="deleted")
    cp.add_revocation(sub="u-bob", kind="logout_session", sid="bob-sid")
    cp.add_revocation(sub="u-carol", kind="kiosk_device_revoked", device_id=device)
    cp.add_revocation(sub="u-dave", kind="groups_changed")
    assert await revocation.apply_feed(4) == 4
    assert not await _alive(harness, alice)
    assert not await _alive(harness, bob)
    assert await _alive(harness, bob_other)
    assert not await _alive(harness, terminal)
    assert await _alive(harness, carol)
    (dave,) = store.grants.values()
    assert dave.revoked_at is None and dave.identity_refreshed_at is None
    assert await revocation.store.last_seq() == 4
    # Idempotent: a second run fetches nothing.
    assert await revocation.apply_feed(4) == 0


async def test_policy_poll_drives_the_feed(harness: Harness) -> None:
    revocation = harness.gateway.revocation
    assert revocation is not None
    harness.gateway.state.set_revocation_listener(revocation.apply_feed)
    await revocation.store.set_last_seq(0)
    alice = await _session(harness)
    harness.control_plane.add_revocation(sub="u-alice", kind="logout_all")
    await harness.gateway.state.poll_once()
    assert not await _alive(harness, alice)


async def test_feed_skips_gaps_left_by_rolled_back_writes(harness: Harness) -> None:
    revocation = harness.gateway.revocation
    assert revocation is not None
    await revocation.store.set_last_seq(0)
    # The version endpoint reports 3 but no entry is visible after 0.
    assert await revocation.apply_feed(3) == 0
    assert await revocation.store.last_seq() == 0


async def test_listener_failure_is_retried_on_the_next_poll(harness: Harness) -> None:
    calls: list[int] = []

    async def flaky(seq: int) -> int:
        calls.append(seq)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return 0

    harness.gateway.state.set_revocation_listener(flaky)
    harness.control_plane.add_revocation(sub="u-x", kind="logout_all")
    await harness.gateway.state.poll_once()
    harness.control_plane.version += 1
    await harness.gateway.state.poll_once()
    assert calls == [1, 1]


# ------------------------------------------------------------- grant refresh


def _server(lookup: Any, deprovisioned: list[Grant]) -> tuple[OAuthServer, MemoryOAuthStore]:
    store = MemoryOAuthStore()
    server = OAuthServer(
        store,
        OAuthSettings(
            issuer="https://tools.example.com",
            api_audience="papaia-studio-api",
            builder_resource="https://tools.example.com/builder/mcp",
            grant_refresh_seconds=900,
        ),
        {},
        principal_lookup=lookup,
        on_deprovisioned=deprovisioned.append,
    )
    return server, store


async def test_grant_snapshot_is_refreshed_when_due() -> None:
    async def lookup(tenant: str, sub: str) -> tuple[bool, frozenset[str], frozenset[str]]:
        return True, frozenset({"warehouse"}), frozenset({"employee"})

    server, store = _server(lookup, [])
    now = datetime.now(UTC)
    fresh = _grant(identity_refreshed_at=now - timedelta(seconds=10))
    assert await server.refresh_grant(fresh, now) is fresh
    stale = _grant(identity_refreshed_at=None)
    refreshed = await server.refresh_grant(stale, now)
    assert refreshed is not None
    assert refreshed.identity.groups == frozenset({"warehouse"})
    assert refreshed.identity.attributes == stale.identity.attributes
    assert store.grants[stale.id].identity_refreshed_at == now


async def test_deactivated_person_loses_the_grant() -> None:
    async def lookup(tenant: str, sub: str) -> tuple[bool, frozenset[str], frozenset[str]]:
        return False, frozenset(), frozenset()

    gone: list[Grant] = []
    server, store = _server(lookup, gone)
    grant = _grant(identity_refreshed_at=None)
    assert await server.refresh_grant(grant, datetime.now(UTC)) is None
    assert store.grants[grant.id].revoked_at is not None
    assert [g.id for g in gone] == [grant.id]


async def test_unknown_person_loses_the_grant_and_outage_keeps_it() -> None:
    async def unknown(tenant: str, sub: str) -> None:
        return None

    async def down(tenant: str, sub: str) -> None:
        raise httpx.ConnectError("down")

    server, _ = _server(unknown, [])
    assert await server.refresh_grant(_grant(identity_refreshed_at=None), datetime.now(UTC)) is None
    server, _ = _server(down, [])
    grant = _grant(identity_refreshed_at=None)
    # Fail open on a directory outage: the snapshot stays, bounded by grant_max_age.
    assert await server.refresh_grant(grant, datetime.now(UTC)) == grant


async def test_principal_lookup_reads_the_control_plane(harness: Harness) -> None:
    harness.control_plane.principals[(TENANT, "u-alice")] = {
        "active": True,
        "groups": ["a"],
        "roles": ["employee"],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    state = await harness.gateway.control_plane.principal_state(TENANT, "u-alice")
    assert state is not None and state.groups == ("a",)
    assert await harness.gateway.control_plane.principal_state(TENANT, "u-zed") is None


def test_grant_replace_keeps_revocation() -> None:
    grant = replace(_grant(), revoked_at=datetime.now(UTC))
    assert not grant.active(datetime.now(UTC))
