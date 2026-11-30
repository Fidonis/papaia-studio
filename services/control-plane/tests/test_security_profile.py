"""Security profile kritis in the control plane (ADR-0068)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.hardening import security_findings
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.security_profile import SecurityProfile

CADMIN = {"roles": ("connector_admin",)}
PADMIN = {"roles": ("platform_admin",)}


def _with(settings: Settings, **overrides: Any) -> Settings:
    return Settings(_env_file=None, **(settings.model_dump() | overrides))  # type: ignore[call-arg]


def test_profile_falls_back_to_the_platform_and_is_never_weaker(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _with(settings).security_profile is SecurityProfile.STANDARD
    monkeypatch.setenv("PAPAIA_SECURITY_PROFILE", "kritis")
    assert _with(settings, security_profile=None).security_profile is SecurityProfile.KRITIS
    with pytest.raises(ValidationError, match="weaker"):
        _with(settings, security_profile="standard")
    monkeypatch.delenv("PAPAIA_SECURITY_PROFILE")
    with pytest.raises(ValidationError, match="standard' or 'kritis"):
        _with(settings, security_profile="strict")


def test_weakening_settings_are_named(settings: Settings) -> None:
    weak = _with(
        settings,
        internal_auth_mode="secret",
        database_statement_timeout_ms=0,
        principal_jwks_url="http://gateway:8080/.well-known/jwks.json",
        app_host_url="http://apps.example.test",
        siem_url="http://siem.example.test/ingest",
    )
    names = {f.setting for f in security_findings(weak)}
    assert {
        "PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE",
        "PAPAIA_STUDIO_CP_DATABASE_STATEMENT_TIMEOUT_MS",
        "PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL",
        "PAPAIA_STUDIO_CP_APP_HOST_URL",
        "PAPAIA_STUDIO_CP_SIEM_URL",
    } <= names


@pytest.fixture
def kritis(ctx: AppContext) -> AppContext:
    ctx.settings = ctx.settings.model_copy(update={"security_profile": SecurityProfile.KRITIS})
    return ctx


async def test_kritis_refuses_weakening_connectors(api: Any, kritis: AppContext) -> None:
    del kritis
    body = {
        "name": "old",
        "url": "https://old.example.test",
        "auth_mode": "legacy_passthrough",
        "audience": "old",
        "context_assertion": "off",
    }
    response = await api.request(
        "PUT", "/api/v1/connectors/old", "u-cadm", claims=CADMIN, json=body
    )
    assert response.status_code == 422, response.text
    problem = response.json()
    assert problem["code"] == "security_profile_kritis"
    assert set(problem["fields"]) == {"auth_mode", "context_assertion"}


async def test_kritis_refuses_plain_http_model_backends(api: Any, kritis: AppContext) -> None:
    del kritis
    model = {
        "alias": "assist",
        "backends": [
            {
                "id": "b1",
                "base_url": "http://llm.example.test/v1",
                "model": "m",
                "location": "eu",
                "max_class": "internal",
                "api_key_ref": "env:PAPAIA_STUDIO_SECRET_LLM",
            }
        ],
    }
    response = await api.request(
        "PUT", "/api/v1/llm-models/assist", "u-padm", claims=PADMIN, json=model
    )
    assert response.status_code == 422, response.text
    assert response.json()["fields"] == ["backends[b1].base_url"]


async def test_standard_keeps_accepting_them(api: Any) -> None:
    response = await api.request(
        "PUT",
        "/api/v1/connectors/old",
        "u-cadm",
        claims=CADMIN,
        json={
            "name": "old",
            "url": "https://old.example.test",
            "auth_mode": "legacy_passthrough",
            "audience": "old",
        },
    )
    assert response.status_code in {200, 201, 202}, response.text


def test_the_deputy_period_follows_the_suite_and_can_be_overridden(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-0074: ``PAPAIA_DEPUTY_MAX_DAYS`` for the suite, the studio override wins."""
    values = {k: v for k, v in settings.model_dump().items() if k != "deputy_max_days"}

    def build(**overrides: Any) -> Settings:
        return Settings(_env_file=None, **(values | overrides))  # type: ignore[call-arg]

    monkeypatch.delenv("PAPAIA_DEPUTY_MAX_DAYS", raising=False)
    monkeypatch.delenv("PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS", raising=False)
    assert build().deputy_max_days == 90
    monkeypatch.setenv("PAPAIA_DEPUTY_MAX_DAYS", "1095")
    assert build().deputy_max_days == 1095
    assert build(deputy_max_days="").deputy_max_days == 1095
    monkeypatch.setenv("PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS", "30")
    assert build().deputy_max_days == 30
    monkeypatch.delenv("PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS")
    for wrong in ("0", "1096", "ninety"):
        monkeypatch.setenv("PAPAIA_DEPUTY_MAX_DAYS", wrong)
        with pytest.raises(ValidationError):
            build()
