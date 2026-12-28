"""Security profile kritis in the gateway (ADR-0068)."""

from __future__ import annotations

import os

import pytest

import papaia_studio_gateway.__main__ as entry
from papaia_studio_core.security_profile import SecurityProfile
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.hardening import security_findings

KEY = "A" * 43 + "="

HARDENED = {
    "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
    "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY,
    "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY,
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "https://cp.internal:8443",
    "PAPAIA_STUDIO_INTERNAL_MTLS_CERT": "/run/certs/gw.pem",
    "PAPAIA_STUDIO_INTERNAL_MTLS_KEY": "/run/certs/gw.key",
    "PAPAIA_STUDIO_DATABASE_URL": "postgresql://gw@db/studio?sslmode=verify-full",
    "PAPAIA_STUDIO_SYSLOG_TARGET": "tcp+tls://siem.example.com:6514",
    "PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT": "https://otel.example.com",
}


def test_profile_comes_from_the_platform_and_may_only_be_stricter() -> None:
    assert load_settings(HARDENED).security_profile is SecurityProfile.STANDARD
    platform = load_settings(HARDENED | {"PAPAIA_SECURITY_PROFILE": "kritis"})
    assert platform.security_profile is SecurityProfile.KRITIS
    with pytest.raises(ConfigError, match="weaker"):
        load_settings(
            HARDENED
            | {"PAPAIA_SECURITY_PROFILE": "kritis", "PAPAIA_STUDIO_SECURITY_PROFILE": "standard"}
        )
    with pytest.raises(ConfigError, match="standard' or 'kritis"):
        load_settings(HARDENED | {"PAPAIA_STUDIO_SECURITY_PROFILE": "kritisch"})


def test_a_hardened_gateway_has_no_findings() -> None:
    assert security_findings(load_settings(HARDENED)) == []


def test_every_weakening_setting_is_named() -> None:
    weak = HARDENED | {
        "PAPAIA_STUDIO_OIDC_ISSUER": "http://idp:8080/realms/acme",
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp:8080",
        "PAPAIA_STUDIO_SYSLOG_TARGET": "udp://siem:514",
        "PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel:4318",
        "PAPAIA_STUDIO_BUILDER_LLM_URL": "http://llm:4000/v1/chat/completions",
        "PAPAIA_STUDIO_FLOW_URL": "http://flow-api:8000",
        "PAPAIA_STUDIO_DATA_URL": "http://data:8000",
        "PAPAIA_STUDIO_DATABASE_URL": "postgresql://gw@db/studio?sslmode=prefer",
        "PAPAIA_STUDIO_REDIS_URL": "redis://redis:6379/0",
        "PAPAIA_STUDIO_IFC_REQUIRE_FRAMES": "false",
    }
    del weak["PAPAIA_STUDIO_INTERNAL_MTLS_CERT"], weak["PAPAIA_STUDIO_INTERNAL_MTLS_KEY"]
    names = {f.setting for f in security_findings(load_settings(weak))}
    assert names == {
        "PAPAIA_STUDIO_OIDC_ISSUER",
        "PAPAIA_STUDIO_CONTROL_PLANE_URL",
        "PAPAIA_STUDIO_SYSLOG_TARGET",
        "PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT",
        "PAPAIA_STUDIO_BUILDER_LLM_URL",
        "PAPAIA_STUDIO_FLOW_URL",
        "PAPAIA_STUDIO_DATA_URL",
        "PAPAIA_STUDIO_DATABASE_URL",
        "PAPAIA_STUDIO_REDIS_URL",
        "PAPAIA_STUDIO_IFC_REQUIRE_FRAMES",
        "PAPAIA_STUDIO_INTERNAL_MTLS_CERT",
    }


def test_main_refuses_to_start_under_kritis(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = HARDENED | {
        "PAPAIA_SECURITY_PROFILE": "kritis",
        "PAPAIA_STUDIO_SYSLOG_TARGET": "udp://siem:514",
    }
    monkeypatch.setattr(os, "environ", env)
    assert entry.main() == 2
    err = capsys.readouterr().err
    assert "kritis" in err and "PAPAIA_STUDIO_SYSLOG_TARGET" in err


def test_database_url_needs_verify_full() -> None:
    """ADR-0073: a missing sslmode or require/verify-ca is no longer accepted under kritis."""
    for url in (
        "postgresql://gw@db/studio",
        "postgresql://gw@db/studio?sslmode=require",
        "postgresql://gw@db/studio?sslmode=verify-ca",
    ):
        settings = load_settings(HARDENED | {"PAPAIA_STUDIO_DATABASE_URL": url})
        assert {f.setting for f in security_findings(settings)} == {"PAPAIA_STUDIO_DATABASE_URL"}, (
            url
        )


def test_internal_listener_without_tls_is_a_finding() -> None:
    plain = load_settings(HARDENED | {"PAPAIA_STUDIO_INTERNAL_LISTENER_PORT": "8081"})
    assert {f.setting for f in security_findings(plain)} == {
        "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT"
    }
    tls = load_settings(
        HARDENED
        | {
            "PAPAIA_STUDIO_INTERNAL_LISTENER_PORT": "8081",
            "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT": "/etc/papaia-studio/tls/tls.crt",
            "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_KEY": "/etc/papaia-studio/tls/tls.key",
        }
    )
    assert security_findings(tls) == []
    # Empty values (internal TLS off in the add-on) mean "not set".
    off = load_settings(
        HARDENED
        | {
            "PAPAIA_STUDIO_INTERNAL_LISTENER_PORT": "8081",
            "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT": "",
            "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_KEY": "",
        }
    )
    assert off.internal_listener_tls_cert is None
    with pytest.raises(ConfigError, match="set together"):
        load_settings(
            HARDENED
            | {
                "PAPAIA_STUDIO_INTERNAL_LISTENER_PORT": "8081",
                "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT": "/etc/tls.crt",
            }
        )


async def test_internal_listener_answers_only_keys_and_probes() -> None:
    calls: list[str] = []

    async def app(scope: dict[str, object], receive: object, send: object) -> None:
        del receive
        calls.append(str(scope["path"]))
        await send({"type": "http.response.start", "status": 200, "headers": []})  # type: ignore[operator]
        await send({"type": "http.response.body", "body": b"ok"})  # type: ignore[operator]

    sent: list[dict[str, object]] = []

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    async def receive() -> dict[str, object]:
        return {"type": "http.request"}

    guarded = entry.internal_routes_only(app)
    for path, method in (
        ("/.well-known/jwks.json", "GET"),
        ("/readyz", "GET"),
        ("/api/v1/apps", "GET"),
        ("/.well-known/jwks.json", "POST"),
    ):
        await guarded({"type": "http", "path": path, "method": method}, receive, send)
    assert calls == ["/.well-known/jwks.json", "/readyz"]
    statuses = [m["status"] for m in sent if m["type"] == "http.response.start"]
    assert statuses == [200, 200, 404, 404]
    settings = load_settings(HARDENED)
    assert entry.internal_listeners(app, settings) == []
