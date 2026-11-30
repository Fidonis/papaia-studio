"""Settings the security profile ``kritis`` refuses in the builder MCP server (ADR-0068)."""

from __future__ import annotations

from papaia_studio_builder_mcp.settings import BuilderSettings
from papaia_studio_core.security_profile import Finding, insecure_url

__all__ = ["security_findings"]


def security_findings(settings: BuilderSettings) -> list[Finding]:
    """Every setting of ``settings`` that ``kritis`` refuses at start."""
    urls = {
        "PAPAIA_STUDIO_PUBLIC_URL": (settings.public_url, "OAuth metadata and tokens"),
        "PAPAIA_STUDIO_BUILDER_RESOURCE_URL": (settings.resource_url, "the MCP resource"),
        "PAPAIA_STUDIO_API_URL": (settings.api_url, "API calls with the builder's token"),
    }
    return [
        Finding(name, f"not https: {why} in plain text (http is only accepted for localhost)")
        for name, (url, why) in urls.items()
        if insecure_url(url)
    ]
