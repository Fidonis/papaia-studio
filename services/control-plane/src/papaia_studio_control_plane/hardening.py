"""Settings and catalog entries the security profile ``kritis`` refuses (ADR-0068)."""

from __future__ import annotations

from papaia_studio_control_plane.settings import ENV_PREFIX, InternalAuthMode, Settings
from papaia_studio_core.security_profile import Finding, insecure_url, unverified_database_tls

__all__ = ["security_findings"]


def _var(name: str) -> str:
    return f"{ENV_PREFIX}{name.upper()}"


def security_findings(settings: Settings) -> list[Finding]:
    """Every setting of ``settings`` that ``kritis`` refuses at start."""
    found: list[Finding] = []
    if settings.internal_auth_mode is InternalAuthMode.SECRET:
        found.append(
            Finding(
                _var("internal_auth_mode"),
                "secret: the gateway is authenticated by a shared secret, not by a client "
                "certificate (use mtls, or mtls_header behind a terminating proxy)",
            )
        )
    if settings.database_statement_timeout_ms == 0:
        found.append(
            Finding(_var("database_statement_timeout_ms"), "0: statements may run without limit")
        )
    if unverified_database_tls(settings.database_url.get_secret_value()):
        found.append(
            Finding(
                _var("database_url"),
                "without ssl=verify-full: the database server is not authenticated by its "
                "certificate",
            )
        )
    urls = {
        "principal_jwks_url": "the keys that sign principal assertions fetched in plain text",
        "app_host_url": "app bundles served without TLS",
        "console_url": "console links without TLS",
        "siem_url": "the governance trail to the SIEM in plain text",
    }
    for name, why in urls.items():
        if insecure_url(getattr(settings, name)):
            found.append(Finding(_var(name), f"not https: {why}"))
    return found
