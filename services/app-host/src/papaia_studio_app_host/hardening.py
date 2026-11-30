"""Settings the security profile ``kritis`` refuses in the app-host (ADR-0068).

The CSP itself cannot be switched off: templates are validated and the
dangerous sources are refused in every profile. ``kritis`` additionally
requires Trusted Types in every template and an ``https`` shell origin
(plain ``http`` on loopback, including names below ``localhost``, is a
development convenience).
"""

from __future__ import annotations

from papaia_studio_app_host.config import Settings
from papaia_studio_core.security_profile import Finding, insecure_url

__all__ = ["security_findings"]

_TRUSTED_TYPES = "require-trusted-types-for 'script'"


def security_findings(settings: Settings) -> list[Finding]:
    """Every setting of ``settings`` that ``kritis`` refuses at start."""
    found: list[Finding] = []
    if insecure_url(settings.control_plane_url):
        found.append(
            Finding(
                "PAPAIA_STUDIO_CONTROL_PLANE_URL",
                "not https: the kill list is fetched in plain text",
            )
        )
    if settings.control_plane_url is not None and settings.mtls_cert is None:
        found.append(
            Finding(
                "PAPAIA_STUDIO_INTERNAL_MTLS_CERT",
                "missing: the app-host authenticates by a shared secret, not a client certificate",
            )
        )
    if insecure_url(settings.shell_origin):
        found.append(
            Finding(
                "PAPAIA_STUDIO_SHELL_ORIGIN",
                "not https: plain http on loopback is for development only",
            )
        )
    if settings.allow_missing_fetch_metadata:
        found.append(
            Finding(
                "PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA",
                "on: app documents are served to requests without fetch metadata",
            )
        )
    templates = {"PAPAIA_STUDIO_CSP_TEMPLATE": settings.csp_template}
    templates |= {
        f"PAPAIA_STUDIO_CSP_TEMPLATES_FILE[{tenant}]": template
        for tenant, template in settings.tenant_csp_templates.items()
    }
    for name, template in templates.items():
        if _TRUSTED_TYPES not in template:
            found.append(Finding(name, "without Trusted Types: script injection sinks stay open"))
    return found
