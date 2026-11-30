"""``papaia-studio doctor`` checks one by one, with the network faked."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from papaia_studio_cli import doctor
from papaia_studio_cli.credentials import CredentialStore, StoredToken
from papaia_studio_cli.doctor import Check, Status, run_doctor

METADATA = {
    "issuer": "https://tools.example.com",
    "token_endpoint": "https://tools.example.com/gw/v1/oauth/token",
    "device_authorization_endpoint": "https://tools.example.com/gw/v1/oauth/device_authorization",
}
#: 2026-11-14 08:00:00 UTC
NOW = 1_794_643_200.0


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


def _by_name(checks: list[Check]) -> dict[str, Check]:
    return {c.name: c for c in checks}


async def test_clock_skew_and_degraded_health(
    http: httpx.AsyncClient, fake_keyring: Any, server: str
) -> None:
    store = CredentialStore(backend=fake_keyring)
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{server}/healthz").respond(
            503, headers={"Date": "Sat, 14 Nov 2026 07:50:00 GMT"}
        )
        router.get(f"{server}/.well-known/oauth-authorization-server").respond(404)
        checks = _by_name(await run_doctor(server, store, http, clock=lambda: NOW))
    assert checks["reachable"].status is Status.WARN
    assert checks["clock"].status is Status.WARN
    assert "600 seconds" in checks["clock"].message
    assert checks["login"].status is Status.FAIL
    assert checks["session"].status is Status.FAIL
    assert checks["session"].to_dict()["hint"] == "Run 'papaia-studio login'."


async def test_unreadable_date_counts_as_in_sync(
    http: httpx.AsyncClient, fake_keyring: Any, server: str
) -> None:
    store = CredentialStore(backend=fake_keyring)
    store.save(server, StoredToken("tok", 1.0))
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{server}/healthz").respond(200, headers={"Date": "yesterday"})
        router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
        router.post(METADATA["token_endpoint"]).respond(400, json={"error": "invalid_grant"})
        router.get(f"{server}/api/v1/me").respond(
            403, json={"code": "forbidden", "reason_code": "user_forbidden"}
        )
        checks = _by_name(await run_doctor(server, store, http, clock=lambda: NOW))
    assert checks["clock"].status is Status.OK
    assert checks["session"].status is Status.WARN
    assert "renewed" in checks["session"].message
    assert checks["api"].status is Status.FAIL


async def test_api_rejects_token(http: httpx.AsyncClient, fake_keyring: Any, server: str) -> None:
    store = CredentialStore(backend=fake_keyring)
    store.save(server, StoredToken("tok"))
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{server}/healthz").respond(200)
        router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
        router.get(f"{server}/api/v1/me").respond(
            403, json={"code": "forbidden", "reason_code": "user_forbidden"}
        )
        checks = _by_name(await run_doctor(server, store, http))
    assert checks["api"].status is Status.FAIL
    assert checks["api"].hint == "reason: user_forbidden"
    assert "clock" not in checks


async def test_credentials_file_permissions(
    broken_keyring: Any, server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CredentialStore(backend=broken_keyring)
    store.save(server, StoredToken("tok"))
    store.file_path.chmod(0o644)
    monkeypatch.delenv("PAPAIA_STUDIO_SERVER", raising=False)
    checks = _by_name(await run_doctor(None, store))
    assert checks["credentials-file"].status is Status.FAIL
    assert "chmod 600" in (checks["credentials-file"].hint or "")
    store.file_path.chmod(0o600)
    checks = _by_name(await run_doctor(None, store))
    assert checks["credentials-file"].status is Status.OK


async def test_keyring_failure_and_missing_templates(
    fake_keyring: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Any:
        raise RuntimeError("no backend")

    monkeypatch.setattr("papaia_studio_cli.doctor.keyring.get_keyring", broken)
    monkeypatch.setattr(doctor, "find_templates_dir", lambda: None)
    monkeypatch.delenv("PAPAIA_STUDIO_SERVER", raising=False)
    checks = _by_name(await run_doctor(None, CredentialStore(backend=fake_keyring)))
    assert checks["keyring"].status is Status.WARN
    assert checks["templates"].status is Status.WARN
    assert checks["server"].status is Status.FAIL
