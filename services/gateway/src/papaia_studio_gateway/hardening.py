"""Settings the security profile ``kritis`` refuses in the gateway (ADR-0068).

Each finding names the variable and why it weakens security. The list is
checked once at start (:func:`papaia_studio_core.security_profile.enforce`),
so a weakening setting stops the gateway instead of running unnoticed.
"""

from __future__ import annotations

from papaia_studio_core.security_profile import Finding, insecure_url, unverified_database_tls
from papaia_studio_gateway.config import ENV_PREFIX, Settings

__all__ = ["security_findings"]


def _var(name: str) -> str:
    return f"{ENV_PREFIX}{name.upper()}"


def security_findings(settings: Settings) -> list[Finding]:  # noqa: C901, PLR0912 - one rule per line
    """Every setting of ``settings`` that ``kritis`` refuses."""
    found: list[Finding] = []
    urls = {
        "public_url": "the shell would be served without TLS",
        "oidc_issuer": "plain-HTTP issuer: keys and tokens can be swapped or read",
        "oidc_backchannel_origin": "tokens and keys of the identity provider in plain text",
        "control_plane_url": "service-to-service traffic to the control plane without TLS",
        "otel_exporter_otlp_endpoint": "access records to the log collector in plain text",
        "builder_llm_url": "builder prompts to the language model in plain text",
        "knowledge_map_url": "knowledge-map queries in plain text",
        "powerbi_base_url": "report tokens and data in plain text",
        "graph_base_url": "group lookups with the person's token in plain text",
        "flow_url": "the person's token for Flow in plain text",
        "data_url": "the person's token for Data and the figures in plain text",
        "assistant_issuer": "plain-HTTP issuer of assistants' tokens: keys can be swapped",
        "assistant_jwks_url": "keys of assistants' tokens in plain text",
        "assistant_context_jwks_url": "keys of the assistant context in plain text",
    }
    for name, why in urls.items():
        if insecure_url(getattr(settings, name)):
            found.append(Finding(_var(name), f"not https: {why}"))
    if settings.syslog_target and not settings.syslog_target.startswith("tcp+tls://"):
        found.append(
            Finding(
                _var("syslog_target"), "not tcp+tls://: security events to the SIEM in plain text"
            )
        )
    if settings.internal_mtls_cert is None:
        found.append(
            Finding(
                _var("internal_mtls_cert"),
                "missing: the gateway authenticates to the control plane by a shared secret "
                "instead of a client certificate",
            )
        )
    database = settings.database_url.get_secret_value() if settings.database_url else None
    if unverified_database_tls(database):
        found.append(
            Finding(
                _var("database_url"),
                "without sslmode=verify-full: the database server is not authenticated by "
                "its certificate",
            )
        )
    if settings.internal_listener_port is not None and settings.internal_listener_tls_cert is None:
        found.append(
            Finding(
                _var("internal_listener_tls_cert"),
                "missing: the internal listener serves the STS keys in plain text",
            )
        )
    if database is None:
        found.append(
            Finding(_var("database_url"), "missing: development mode keeps state in memory")
        )
    redis = settings.redis_url.get_secret_value() if settings.redis_url else None
    if redis is not None and not redis.startswith("rediss://"):
        found.append(Finding(_var("redis_url"), "not rediss://: rate-limit keys in plain text"))
    if settings.llm_tls_min_version == "1.2":
        found.append(
            Finding(_var("llm_tls_min_version"), "1.2: kritis requires TLS 1.3 to the models")
        )
    if not settings.ifc_require_frames:
        found.append(
            Finding(_var("ifc_require_frames"), "off: SDK calls without a frame token bypass IFC")
        )
    return found
