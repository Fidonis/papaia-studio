"""Gateway configuration from ``PAPAIA_STUDIO_*`` environment variables.

Every setting maps to one environment variable named ``PAPAIA_STUDIO_<FIELD>`` in
upper case. Secrets may instead be passed as ``PAPAIA_STUDIO_<FIELD>_FILE`` pointing
to a mounted file (Docker/Kubernetes secrets), so that they never appear in the
process environment or in ``docker inspect`` output. Supplying both forms is an
error rather than a silent precedence rule, because a stale value in one place
would otherwise be hard to spot.

The model is deliberately a plain pydantic model with an explicit loader
instead of a settings framework: the loader is tiny, fully tested and makes the
``_FILE`` convention and the validation rules (for example ``sts_token_ttl``
never above 300 seconds, spec section 4) explicit.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from papaia_kit.audit.transport import INGEST_URL
from papaia_kit.names import has_exchange_prefix
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

from papaia_studio_core.app_origin import AppOriginError, derive_app_origin
from papaia_studio_core.backchannel import BackchannelError, parse_origin
from papaia_studio_core.classes import DataClass
from papaia_studio_core.dbresilience import DatabaseLimits
from papaia_studio_core.roles import PLATFORM_ROLE_NAMES
from papaia_studio_core.security_profile import (
    SecurityProfile,
    SecurityProfileError,
    resolve_profile,
)
from papaia_studio_core.tlsclient import ClientTls
from papaia_studio_gateway.claims import BASE_ROLES
from papaia_studio_gateway.file_safety import DEFAULT_MAX_FILE_BYTES, MAX_FILE_BYTES
from papaia_studio_gateway.scanner import parse_address

__all__ = ["MAX_RELEASE_CACHE_SECONDS", "ConfigError", "Settings", "load_settings"]

#: Longest time a resolved release (and so a share decision) is served from cache.
MAX_RELEASE_CACHE_SECONDS = 15.0
ENV_PREFIX = "PAPAIA_STUDIO_"
MAX_STS_TOKEN_TTL = 300
_TENANT_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"


class ConfigError(ValueError):
    """Raised when the environment does not describe a valid configuration."""


def _decode_key(value: str, *, name: str, length: int | None = None, minimum: int = 0) -> bytes:
    # Both alphabets: papaia-ctl generates keys in base64url (ADR-0107). A value
    # in the standard alphabet decodes to the same bytes as before.
    text = value.strip().replace("-", "+").replace("_", "/")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{name} must be base64 encoded") from exc
    if length is not None and len(raw) != length:
        raise ValueError(f"{name} must decode to exactly {length} bytes")
    if len(raw) < minimum:
        raise ValueError(f"{name} must decode to at least {minimum} bytes")
    return raw


class Settings(BaseModel):
    """Validated gateway settings. See ``docs/operations/configuration.md``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # -- shared ------------------------------------------------------------
    public_url: Annotated[str, Field(pattern=r"^https?://[^/\s]+$")]
    #: Origin of the app host (S-08 Nr. 1). Empty: the origin the core gives
    #: the add-on's host key ``apps`` (second domain or ``apps.<base domain>``).
    usercontent_url: Annotated[str, Field(max_length=300)] | None = None
    #: The core's ``INGRESS_APP_DOMAIN`` (second domain for apps), if any.
    core_app_domain: Annotated[str, Field(max_length=253)] | None = None
    database_url: SecretStr | None = None
    #: Time limits of every database session and of migrations (ADR-0067).
    database_statement_timeout_ms: Annotated[int, Field(ge=1_000, le=3_600_000)] = 30_000
    database_lock_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 5_000
    database_connect_deadline_s: Annotated[float, Field(ge=0, le=3_600)] = 120.0
    database_migration_lock_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 5_000
    database_migration_statement_timeout_ms: Annotated[int, Field(ge=10_000, le=86_400_000)] = (
        1_800_000
    )
    database_migration_attempts: Annotated[int, Field(ge=1, le=20)] = 5
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: Literal["json", "text"] = "json"
    tenant_default: Annotated[str, Field(pattern=_TENANT_PATTERN)] = "default"
    #: ``standard`` or ``kritis`` (ADR-0068); from ``PAPAIA_STUDIO_SECURITY_PROFILE``,
    #: else the platform-wide ``PAPAIA_SECURITY_PROFILE``.
    security_profile: SecurityProfile = SecurityProfile.STANDARD
    #: ``suite`` in the papaia stack (the add-on sets it): audit is read in
    #: papaia-audit, so the decision log refuses a person filter to everyone
    #: without the ``auditor`` role (PLT-64-A1). ``standalone`` keeps it.
    mode: Literal["suite", "standalone"] = "standalone"

    # -- identity ----------------------------------------------------------
    oidc_issuer: Annotated[str, Field(pattern=r"^https?://\S+$")]
    oidc_client_id: Annotated[str, Field(min_length=1)]
    oidc_client_secret: SecretStr | None = None
    oidc_scopes: str = "openid profile email"
    oidc_post_logout_redirect_url: str | None = None
    #: Internal origin of the identity provider (``https://keycloak:8443`` in the
    #: papaia add-on, STU-13): discovery, token, key and exchange calls to the
    #: issuer's origin connect there, path and ``Host`` unchanged. Unset: the
    #: issuer is called directly.
    oidc_backchannel_origin: str | None = None
    #: Subject claim (S7): ``oid`` for Microsoft Entra ID used directly.
    claim_subject: Annotated[str, Field(min_length=1, max_length=64)] = "sub"
    claim_groups: str = "groups"
    claim_roles: str = "roles"
    claim_qualification: str = "ty_qual"
    claim_department: str | None = None
    claim_tenant: str | None = None
    claim_person_id: str | None = None
    claim_account_type: str | None = None
    claim_display_name: str = "name"
    claim_locale: str = "locale"
    claim_attributes: str = ""
    entra_group_overage: bool = False
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    role_denylist: str = ""

    # -- sessions and tokens -----------------------------------------------
    session_encryption_key: SecretStr
    session_ttl: Annotated[int, Field(ge=300, le=7 * 24 * 3600)] = 28_800
    session_idle_timeout: Annotated[int, Field(ge=60, le=7 * 24 * 3600)] = 3_600
    sts_keys_dir: str | None = None
    sts_token_ttl: Annotated[int, Field(ge=10)] = 300
    sts_rotation_days: Annotated[int, Field(ge=1, le=365)] = 30
    sts_key_activation_delay: Annotated[int, Field(ge=0, le=7 * 24 * 3600)] = 3_600
    control_plane_audience: str = "control-plane"

    # -- internal communication --------------------------------------------
    control_plane_url: Annotated[str, Field(pattern=r"^https?://\S+$")]
    internal_secret: SecretStr | None = None
    internal_mtls_cert: str | None = None
    internal_mtls_key: str | None = None
    internal_mtls_ca: str | None = None
    #: Internal listener (ADR-0073): a second port that serves only the STS
    #: keys and the probes to the control plane, with TLS when a certificate
    #: and key from the suite PKI are set. Unset: no second listener.
    internal_listener_port: Annotated[int, Field(ge=1, le=65535)] | None = None
    internal_listener_tls_cert: str | None = None
    internal_listener_tls_key: str | None = None
    killswitch_poll_interval: Annotated[float, Field(gt=0, le=2)] = 1.0
    killswitch_max_staleness: Annotated[float, Field(ge=2, le=300)] = 10.0
    #: Lifetime of cached releases and policy bundles. At most 15 s: the
    #: gateway reads who an app is shared with through the release lookup, and a
    #: revoked share must end access within 60 s even when polls fail (S-13).
    release_cache_ttl: Annotated[float, Field(ge=0, le=MAX_RELEASE_CACHE_SECONDS)] = (
        MAX_RELEASE_CACHE_SECONDS
    )

    # -- logging and privacy -----------------------------------------------
    pseudonym_key: SecretStr
    pseudonym_key_id: Annotated[str, Field(min_length=1, max_length=64)] = "k1"
    syslog_target: str | None = None
    otel_exporter_otlp_endpoint: str | None = None
    min_group_size: Annotated[int, Field(ge=5)] = 5
    deny_burst_threshold: Annotated[int, Field(ge=2)] = 20
    deny_burst_window: Annotated[float, Field(gt=0)] = 60.0

    # -- rate limits and budgets -------------------------------------------
    redis_url: SecretStr | None = None
    rate_limit_user_per_second: Annotated[float, Field(gt=0)] = 20.0
    rate_limit_user_burst: Annotated[int, Field(ge=1)] = 40
    rate_limit_app_per_second: Annotated[float, Field(gt=0)] = 200.0
    rate_limit_app_burst: Annotated[int, Field(ge=1)] = 400
    #: Global overload guard (ADR-0067); ``0`` disables a bound.
    overload_max_in_flight: Annotated[int, Field(ge=0, le=100_000)] = 512
    overload_max_db_waiting: Annotated[int, Field(ge=0, le=10_000)] = 32
    overload_retry_after_s: Annotated[int, Field(ge=1, le=60)] = 5

    # -- data paths ----------------------------------------------------------
    rpc_max_body_bytes: Annotated[int, Field(ge=1024, le=16 * 1024 * 1024)] = 1_100_000
    proxy_max_body_bytes: Annotated[int, Field(ge=1024, le=64 * 1024 * 1024)] = 10_485_760
    llm_max_tokens: Annotated[int, Field(ge=1)] = 4_096
    llm_timeout: Annotated[float, Field(gt=0)] = 120.0
    #: Speech recognition (ADR-0090): alias of the tenant's model catalog whose
    #: backends serve ``/audio/transcriptions``. Unset: speech is not set up.
    speech_model: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")] | None = None
    #: Largest recording and longest recognition, in bytes and seconds.
    speech_max_bytes: Annotated[int, Field(ge=65_536, le=10_485_760)] = 1_048_576
    speech_timeout: Annotated[float, Field(gt=0, le=300)] = 60.0
    #: Reading documents (ADR-0103): longest answer (the copied text of all
    #: pages) in tokens and longest reading in seconds. The shell waits 130 s.
    document_max_tokens: Annotated[int, Field(ge=1_024, le=131_072)] = 8_192
    document_timeout: Annotated[float, Field(gt=0, le=125)] = 120.0
    #: Files picked in the shell (ADR-0117): largest file in bytes (1 KiB to 64 MiB).
    file_max_bytes: Annotated[int, Field(ge=1024, le=MAX_FILE_BYTES)] = DEFAULT_MAX_FILE_BYTES
    #: ClamAV ``clamd`` that scans every picked file (``host:port``,
    #: ``tcp://host:port`` or ``tls://host:port`` for a TLS-terminating proxy in
    #: front of clamd). Unset: no scan; ``kritis`` then takes no files.
    clamav_url: Annotated[str, Field(max_length=300)] | None = None
    #: Longest scan of one file, in seconds.
    clamav_timeout: Annotated[float, Field(gt=0, le=300)] = 60.0
    #: CA bundle, client certificate and key of a ``tls://`` scanner address.
    clamav_tls_ca_file: Path | None = None
    clamav_tls_client_cert: Path | None = None
    clamav_tls_client_key: Path | None = None
    #: TLS towards the language-model backends and the builder model
    #: (ADR-0068): a private CA bundle, a client certificate with key, and the
    #: lowest TLS version (``kritis`` always uses 1.3).
    #: Bearer token that reads ``/metrics`` (ADR-0069); unset, ``/metrics`` answers 404.
    metrics_token: SecretStr | None = None
    llm_tls_ca_file: Path | None = None
    llm_tls_client_cert: Path | None = None
    llm_tls_client_key: Path | None = None
    llm_tls_min_version: Literal["1.2", "1.3"] | None = None
    #: CA bundle, client certificate and key of the SIEM links: syslog over
    #: ``tcp+tls://`` and the OTLP endpoint (ADR-0068).
    siem_tls_ca_file: Path | None = None
    siem_tls_client_cert: Path | None = None
    siem_tls_client_key: Path | None = None
    connector_timeout: Annotated[float, Field(gt=0)] = 30.0
    export_max_rows: Annotated[int, Field(ge=1, le=1_000_000)] = 50_000
    export_ttl: Annotated[int, Field(ge=30, le=3600)] = 300
    store_retention_interval: Annotated[float, Field(ge=60)] = 3_600.0
    #: Database role that may read and delete app-store rows for GDPR subject
    #: requests (the control plane's login role). Granted on every app schema.
    store_erasure_role: Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")] = (
        "papaia_studio_control_plane"
    )
    usage_report_interval: Annotated[float, Field(ge=10, le=86_400)] = 900.0
    #: Web hooks of approved targets. An explicit ``false`` also keeps apps from
    #: starting workflows of a Flow the platform catalog lists (ADR-0091).
    egress_enabled: bool = False
    egress_timeout: Annotated[float, Field(gt=0, le=60)] = 10.0
    secrets_dir: str | None = None

    # -- information flow (ADR-0020) -----------------------------------------
    #: Clearance of every member when the policy bundle defines no explicit
    #: clearances and no catalog source raises it.
    ifc_baseline_clearance: Literal["public", "internal"] = "internal"
    #: Refuse SDK calls without a frame token. The console's runner and builder
    #: preview create one frame per app iframe (ADR-0030); only older shells or
    #: scripts that call the RPC endpoint directly need ``false``.
    ifc_require_frames: bool = True
    ifc_implicit_frame_ttl: Annotated[int, Field(ge=3600, le=90 * 86_400)] = 30 * 86_400
    decision_log_retention_days: Annotated[int, Field(ge=1, le=3650)] = 180
    #: Delivery of ``papaia.audit/1`` rows to papaia-audit (GV-01, ADR-0081): the
    #: folder with the audit client certificate the core issues for the source
    #: ``papaia-studio`` from the ingest CA of papaia-audit (``client.crt``,
    #: ``client.key``, ``ca.crt``). The files are read at each delivery: while they
    #: are missing or unusable the rows wait in the outbox of the gateway database
    #: and the gateway runs on. Unset: nothing is delivered.
    audit_client_dir: (
        Annotated[str, Field(pattern=r"^(/[A-Za-z0-9._-]+)+$", max_length=1024)] | None
    ) = None
    #: ``https`` ingest of papaia-audit; with the folder and no address,
    #: ``https://papaia-audit:8443/v1/ingest``.
    audit_ingest_url: Annotated[str, Field(pattern=r"^https://[^\s?#]+$")] | None = None
    volume_user_daily_rows: Annotated[int, Field(ge=1)] = 100_000
    volume_app_daily_rows: Annotated[int, Field(ge=1)] = 1_000_000
    volume_anomaly_factor: Annotated[float, Field(ge=2)] = 10.0
    volume_anomaly_min_rows: Annotated[int, Field(ge=1)] = 5_000
    volume_auto_freeze: bool = False

    # -- device sign-in, channels and step-up (ADR-0021) ----------------------
    oauth_device_code_ttl: Annotated[int, Field(ge=60, le=1800)] = 600
    oauth_poll_interval: Annotated[int, Field(ge=1, le=60)] = 5
    oauth_access_token_ttl: Annotated[int, Field(ge=60, le=3600)] = 900
    oauth_grant_max_age: Annotated[int, Field(ge=600, le=7 * 86_400)] = 12 * 3600
    oauth_device_rate_per_minute: Annotated[int, Field(ge=1, le=600)] = 10
    #: Secret of the builder MCP server (confidential client, token exchange
    #: and introspection). Unset disables the builder MCP integration.
    builder_mcp_client_secret: SecretStr | None = None
    #: Audience of control-plane API tokens issued to CLI and builder.
    oauth_api_audience: str = "papaia-studio-api"
    #: Public address of the builder MCP server and the audience of its tokens;
    #: the server reads the same setting. Unset: ``<public URL>/builder/mcp``.
    builder_resource_url: Annotated[str, Field(pattern=r"^https?://[^\s?#]+$")] | None = None
    #: Seconds since the last interactive sign-in for publish/approve routes.
    step_up_max_age: Annotated[int, Field(ge=60, le=86_400)] = 900

    # -- release 0.2: identity, outbound and sources ---------------------------
    #: Comma-separated absolute https token endpoints a token exchange may use
    #: (B-4EYES). Unset: exactly the endpoint discovered from the OIDC issuer.
    token_endpoint_allowlist: str = ""
    #: Comma-separated host names or ``*.domain`` patterns every outbound
    #: connection must match (connectors, sources, LLM, egress). Unset: only the
    #: refused address ranges of release 0.1 apply.
    outbound_allow_hosts: str = ""
    #: Lifetime of the app context assertion (S1), 10..60 seconds.
    context_assertion_ttl: Annotated[int, Field(ge=10, le=60)] = 60
    #: Maximum age of a CLI or builder grant's identity snapshot (M6).
    grant_refresh_seconds: Annotated[int, Field(ge=60, le=3600)] = 900
    #: ``acr_values`` sent with kiosk sign-ins (badge, NFC or smart card at the IdP).
    kiosk_acr_values: Annotated[str, Field(max_length=200)] | None = None
    #: Read-only drop folder of file data sources (C3).
    file_sources_dir: str | None = None
    #: Folder of the platform halt (``halt.json``), mounted read-only from the
    #: platform's ``state/`` folder (spec S-06 no. 3). Unset: no platform halt
    #: (stand-alone operation outside the papaia stack).
    halt_dir: Annotated[str, Field(min_length=1, max_length=4096)] | None = None
    #: Vite manifest of the console build of the same commit (ADR-0084): names the
    #: entry script and stylesheets of every console document. The image carries it;
    #: the gateway does not start without a valid one.
    console_manifest: Annotated[str, Field(min_length=1, max_length=4096)] = (
        "/usr/share/papaia-studio/console-manifest.json"
    )
    #: Route table of the same console build (``routes.json``, UXB-P11): title and
    #: breadcrumb of every console page. The image carries it; the gateway does
    #: not start without a valid one.
    console_routes: Annotated[str, Field(min_length=1, max_length=4096)] = (
        "/usr/share/papaia-studio/console-routes.json"
    )
    #: The platform catalog (``platform/services.json``, papaia add-on, read-only):
    #: module switcher, module names and brand of the frame. Unset: standalone,
    #: brand from ``installation_name``, no switcher entries.
    platform_catalog: Annotated[str, Field(min_length=1, max_length=4096)] | None = None
    #: Power BI REST base (C9); tests point it at a mock.
    powerbi_base_url: Annotated[str, Field(pattern=r"^https?://\S+$")] = "https://api.powerbi.com"
    #: CA bundle for MS SQL server certificates (M7); default: system bundle.
    mssql_ca_file: str | None = None
    #: REST base of a papaia knowledge-map server (KM-5); unset disables hints.
    knowledge_map_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: Platform catalog the core renders (``platform/services.json``, mounted
    #: read-only). "Meine Aufgaben" reads Flow and Data where it lists them
    #: (PLT-81). Unset or absent: Studio's own tasks only.
    platform_services_file: Annotated[str, Field(min_length=1, max_length=4096)] | None = None
    #: Unset in the papaia stack, the platform catalog names Flow (ADR-0091); an
    #: explicit ``false`` keeps a listed Flow unused.
    #: Merge the person's open items of the workflow module and of Data into
    #: "Meine Aufgaben" (ADR-0066, PLT-81) and let Studio apps serve Flow steps.
    #: Needs the URLs and the token exchange below; the exchange client is the
    #: one the task list uses for the audiences ``flow`` and ``papaia-data``.
    flow_tasks_enabled: bool = False
    #: API base of the workflow module (serves ``GET /api/v1/me/tasks``).
    flow_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: Console base of the workflow module; item links are relative to it.
    flow_console_url: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    #: Audience the person's token is exchanged for (RFC 8693).
    flow_audience: Annotated[str, Field(min_length=1, max_length=200)] = "flow"
    #: Token endpoint of the exchange; must pass ``token_endpoint_allowlist``.
    flow_token_endpoint: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    flow_client_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    #: ``env:PAPAIA_STUDIO_SECRET_<NAME>`` or ``file:/path`` of the client secret.
    flow_client_secret_ref: (
        Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")] | None
    ) = None

    # -- handover from papaia Data (S-15) --------------------------------------
    #: Accept ``POST /api/v1/handover`` and the landing page. Off by default.
    data_handover_enabled: bool = False
    #: Issuer of the person tokens Data's interface sends; default the sign-in issuer.
    data_handover_issuer: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: JWKS of that issuer; default from its discovery document.
    data_handover_jwks_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: The one audience a handover token must carry.
    data_handover_audience: Annotated[str, Field(min_length=1, max_length=200)] = "papaia-studio"
    #: Clients (``azp``) that may send a handover, comma separated (Data's interface).
    data_handover_parties: Annotated[str, Field(min_length=1)] = "papaia-data-ui"
    #: Console of papaia Data; the way back of a refusal without a handover
    #: ("Zurück zu Data" from ``from=data:analysis:<id>~<v>``, S-27). Only ``https:``.
    data_console_url: Annotated[str, Field(pattern=r"^https://[^/\s]+(/\S*)?$")] | None = None
    #: API base of papaia Data (serves ``GET /api/v1/analyses/{id}/versions/{v}``).
    data_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: Audience the person's session token is exchanged for (RFC 8693).
    data_audience: Annotated[str, Field(min_length=1, max_length=200)] = "papaia-data"
    #: Token endpoint of the exchange; must pass ``token_endpoint_allowlist``.
    data_token_endpoint: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    data_client_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    #: ``env:PAPAIA_STUDIO_SECRET_<NAME>`` or ``file:/path`` of the client secret.
    data_client_secret_ref: (
        Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")] | None
    ) = None

    #: Highest data class of Data figures an app may export; set to the same
    #: value as Data's ``DATA_EXPORT_CLASS_MAX`` (S-16 Nr. 6, STU-17-A5).
    data_export_class_max: DataClass = DataClass.INTERNAL

    @property
    def data_configured(self) -> bool:
        """Whether Data's API and the exchange for ``papaia-data`` are set (S-16)."""
        return all(
            (
                self.data_url,
                self.data_token_endpoint,
                self.data_client_id,
                self.data_client_secret_ref,
            )
        )

    @model_validator(mode="after")
    def _data_handover(self) -> Settings:
        if self.data_handover_enabled and not self.data_configured:
            raise ValueError(
                "data_handover_enabled needs data_url, data_token_endpoint, data_client_id "
                "and data_client_secret_ref"
            )
        if self.data_audience in self.data_handover_party_set:
            # Data's backend identity never sends a handover or a build request;
            # only its interface does, with the person's own token (RE-59).
            raise ValueError("data_handover_parties must not name Data's backend client")
        return self

    @property
    def data_handover_party_set(self) -> frozenset[str]:
        """Clients allowed as ``azp`` of a handover token."""
        return _split(self.data_handover_parties)

    # -- outbound mail (S12, ADR-0043) ----------------------------------------
    egress_mail_enabled: bool = False
    smtp_host: str | None = None
    smtp_port: Annotated[int, Field(ge=1, le=65_535)] = 587
    smtp_starttls: bool = True
    #: ``implicit``: TLS from the first byte (port 465) instead of STARTTLS.
    smtp_tls: Literal["implicit"] | None = None
    smtp_username: str | None = None
    #: Secret reference of the SMTP password (``env:PAPAIA_STUDIO_SECRET_*`` or ``file:``).
    smtp_password_ref: str | None = None
    smtp_from: Annotated[str, Field(pattern=r"^[^@\s<>]{1,64}@[A-Za-z0-9.-]{1,253}$")] | None = None
    #: CA bundle (PEM) that signs the relay's certificate, when it is not in
    #: the system store (a company CA; the test relay's throw-away CA).
    smtp_ca_file: Path | None = None
    #: Deliver platform notices the control plane composed (works-council
    #: digest, ADR-0056); independent of app mail. Keep equal to the control
    #: plane's ``PAPAIA_STUDIO_CP_WC_DIGEST_ENABLED``.
    notice_mail_enabled: bool = False
    notice_mail_interval: Annotated[float, Field(ge=5, le=3600)] = 60.0
    #: Fetch signed app catalogs for the control plane (ADR-0120): how often due
    #: sources are claimed. Off: remote catalogs are only imported as files.
    app_catalog_fetch_enabled: bool = True
    app_catalog_fetch_interval: Annotated[float, Field(ge=10, le=3600)] = 60.0

    # -- share and review notices (S-14 no. 5, 6; ADR-0080) ----------------------
    #: Deliver review results and "shared with you" notices by each person's
    #: preference. Needs the installation name, ``prefs`` and its service account.
    share_notices_enabled: bool = False
    #: The installation's name: sender name of every mail, name in the mail footer and,
    #: without a platform catalog, the brand of the console frame (first 60 characters).
    installation_name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    #: Language of the notices (``prefs`` carries no language, Ä-13).
    notify_locale: Literal["de", "en"] = "de"
    #: Mein Bereich; every mail links its page "Benachrichtigungen" (PLT-65-A1,
    #: ASS-42-A6), so it is required while notices are on.
    me_url: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    #: Core preference store (W-16), on the platform network.
    prefs_url: (
        Annotated[str, Field(pattern=r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$")] | None
    ) = None
    #: Token endpoint and client of the service account ``svc-studio-notify``.
    #: Must pass ``token_endpoint_allowlist`` like every other token endpoint.
    notify_token_endpoint: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    notify_client_id: Annotated[str, Field(min_length=1, max_length=200)] = "svc-studio-notify"
    #: ``env:PAPAIA_STUDIO_SECRET_<NAME>`` or ``file:/path`` of its client secret.
    notify_client_secret_ref: (
        Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")] | None
    ) = None
    #: ``assist-api`` hint inlet (W-30); unset: the chat window is no channel.
    assist_hook_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: Studio's own key for the hint (base64, at least 32 bytes, optional ``whsec_``).
    assist_hook_secret: SecretStr | None = None
    #: ``papaia-people`` group lookup (RE-98). Unset (until MN-16 passed): groups
    #: get only the task entry "App ansehen".
    people_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: Exchange of the deciding person's token for ``papaia-people``.
    people_audience: Annotated[str, Field(min_length=1, max_length=200)] = "papaia-people"
    people_token_endpoint: Annotated[str, Field(pattern=r"^https://\S+$")] | None = None
    people_client_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    people_client_secret_ref: (
        Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")] | None
    ) = None

    # -- server-side builder chat (ADR-0021, ADR-0058) -------------------------
    #: Alias of the tenant's LLM catalog for the builder. The gateway routes it
    #: like an app's ``llm.chat`` for data up to ``internal`` (location and
    #: class clearance under the preset). Takes precedence over the URL when
    #: the tenant's catalog has the alias.
    builder_llm_alias: (
        Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")] | None
    ) = None
    #: Chat completions compatible endpoint (full URL, ``.../v1/chat/completions``);
    #: with neither URL nor alias the builder is disabled.
    builder_llm_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    builder_llm_model: str = "builder"
    builder_llm_api_key: SecretStr | None = None
    #: Room for a whole proposal; truncated answers are reported, never used.
    builder_llm_max_tokens: Annotated[int, Field(ge=256, le=131_072)] = 16_384
    builder_llm_timeout: Annotated[float, Field(gt=0, le=600)] = 120.0
    #: ``response_format``: ``auto`` tries a JSON Schema, then a JSON object,
    #: then none, and remembers what the endpoint accepts.
    builder_llm_structured_output: Literal["auto", "json_schema", "json_object", "off"] = "auto"
    #: Rounds in which check findings go back to the model (0 disables repair).
    builder_repair_rounds: Annotated[int, Field(ge=0, le=2)] = 2
    builder_rate_per_minute: Annotated[int, Field(ge=1, le=600)] = 12

    # -- assistants of the suite (ADR-0072) -------------------------------------
    #: Accept the channel ``assistant`` (``/gw/v1/assistant/...``). Off by default.
    assistant_enabled: bool = False
    #: Issuer of the exchanged tokens; default the sign-in issuer.
    assistant_issuer: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: JWKS of that issuer; default from its discovery document.
    assistant_jwks_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: The one audience an assistant's token must carry.
    assistant_audience: Annotated[str, Field(min_length=1, max_length=200)] = "papaia-studio-assist"
    #: Clients (``azp``) that may present such tokens, comma separated.
    assistant_authorized_parties: Annotated[str, Field(min_length=1)] = "assist-gate"
    #: Issuer (``iss``) of the signed ``X-Papaia-Assist-Context``.
    assistant_context_issuer: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    #: Public keys of the context (JWKS URL, or the JWKS document itself / ``_FILE``).
    assistant_context_jwks_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    assistant_context_jwks: str | None = None
    #: Calls per person and minute on the assistant surface.
    assistant_rate_per_minute: Annotated[int, Field(ge=1, le=600)] = 30
    #: Prepared drafts per person and hour.
    assistant_drafts_per_hour: Annotated[int, Field(ge=1, le=60)] = 5
    #: Group-room answers per person and minute (each looks up up to 100 members).
    assistant_group_rate_per_minute: Annotated[int, Field(ge=1, le=120)] = 10

    # -- task source of "Meine Aufgaben" (ADR-0066, security 1.4) ---------------
    #: Answer ``GET /api/v1/me/tasks`` and ``/summary`` for other modules with
    #: the person's exchanged token (channel ``tasks``). Off by default.
    task_source_enabled: bool = False
    #: Issuer of the exchanged tokens; default the sign-in issuer.
    task_source_issuer: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: JWKS of that issuer; default from its discovery document.
    task_source_jwks_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: The one audience such a token must carry (the suite's audience of Studio).
    task_source_audience: Annotated[str, Field(min_length=1, max_length=200)] = "papaia-studio"
    #: Clients (``azp``) that may read the task routes, comma separated. What each
    #: caller reaches is fixed (ADR-0091); a client the table does not know reads
    #: the two task routes only.
    task_source_callers: Annotated[str, Field(min_length=1)] = (
        "papaia-me,flow-console,papaia-studio-gateway,papaia-work"
    )
    #: Longest accepted token lifetime in seconds (exchanged tokens are short-lived).
    task_source_max_token_lifetime: Annotated[int, Field(ge=60, le=3600)] = 300
    #: Calls per person and minute on the task routes.
    task_source_rate_per_minute: Annotated[int, Field(ge=1, le=600)] = 120

    # -- personal area (S-23) ---------------------------------------------------
    #: Serve the module API for the personal area (``/api/v1/me/section``).
    me_enabled: bool = False
    #: Issuer of the personal area's exchanged tokens; default the sign-in issuer.
    me_issuer: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: JWKS of that issuer; default from its discovery document.
    me_jwks_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: The one audience such a token carries (the ``exposes`` entry ``studio.me``).
    me_audience: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")] = "papaia-studio-me"
    #: Clients (``azp``) that may call, comma separated: the personal area.
    me_authorized_parties: Annotated[str, Field(min_length=1)] = "papaia-me"
    #: Calls per person and minute.
    me_rate_per_minute: Annotated[int, Field(ge=1, le=600)] = 60

    @property
    def me_parties(self) -> frozenset[str]:
        """Clients allowed as ``azp`` of a personal-area token."""
        return _split(self.me_authorized_parties)

    @model_validator(mode="after")
    def _assistant_channel(self) -> Settings:
        if not self.assistant_enabled:
            return self
        if not self.assistant_context_issuer:
            raise ValueError("assistant_enabled needs assistant_context_issuer")
        if (self.assistant_context_jwks_url is None) == (self.assistant_context_jwks is None):
            raise ValueError(
                "assistant_enabled needs exactly one of assistant_context_jwks_url or "
                "assistant_context_jwks"
            )
        return self

    @model_validator(mode="before")
    @classmethod
    def _default_audit_ingest(cls, data: Any) -> Any:
        """With the audit client folder and no address, papaia-audit on the add-on network."""
        if (
            isinstance(data, dict)
            and data.get("audit_client_dir")
            and not data.get("audit_ingest_url")
        ):
            return {**data, "audit_ingest_url": INGEST_URL}
        return data

    @model_validator(mode="after")
    def _audit_ingest(self) -> Settings:
        if self.audit_ingest_url is not None and self.audit_client_dir is None:
            raise ValueError("audit_ingest_url needs audit_client_dir")
        if self.audit_client_dir is not None and self.database_url is None:
            raise ValueError("audit_client_dir needs database_url (the outbox)")
        if self.audit_ingest_url is not None:
            # The kit transport's rules, checked here while the certificate may
            # still be missing: a host and no user information.
            parts = urlsplit(self.audit_ingest_url)
            if not parts.hostname or "@" in parts.netloc:
                raise ValueError("audit_ingest_url needs a host and no user information")
        return self

    @property
    def task_source_parties(self) -> frozenset[str]:
        """Clients allowed as ``azp`` on the task routes."""
        return _split(self.task_source_callers)

    @property
    def assistant_parties(self) -> frozenset[str]:
        """Clients allowed as ``azp`` of an assistant's token."""
        return _split(self.assistant_authorized_parties)

    @model_validator(mode="after")
    def _smtp_transport(self) -> Settings:
        # A relay without TLS is never offered: STARTTLS, or implicit TLS.
        if not self.smtp_starttls and self.smtp_tls != "implicit":
            raise ValueError("smtp_starttls=false requires smtp_tls=implicit (port 465)")
        if self.egress_mail_enabled and (not self.smtp_host or not self.smtp_from):
            raise ValueError("egress_mail_enabled needs smtp_host and smtp_from")
        if self.notice_mail_enabled and (not self.smtp_host or not self.smtp_from):
            raise ValueError("notice_mail_enabled needs smtp_host and smtp_from")
        if self.smtp_ca_file is not None and not self.smtp_ca_file.is_file():
            raise ValueError("smtp_ca_file must name a readable file")
        if self.share_notices_enabled and not all(
            (
                self.installation_name,
                self.me_url,
                self.prefs_url,
                self.notify_token_endpoint,
                self.notify_client_secret_ref,
            )
        ):
            raise ValueError(
                "share_notices_enabled needs installation_name, me_url, prefs_url, "
                "notify_token_endpoint and notify_client_secret_ref"
            )
        if self.people_url and not all(
            (self.people_token_endpoint, self.people_client_id, self.people_client_secret_ref)
        ):
            raise ValueError("people_url needs people_token_endpoint, people_client_id and secret")
        if self.flow_tasks_enabled and not all(
            (
                self.flow_url,
                self.flow_console_url,
                self.flow_token_endpoint,
                self.flow_client_id,
                self.flow_client_secret_ref,
            )
        ):
            raise ValueError(
                "flow_tasks_enabled needs flow_url, flow_console_url, flow_token_endpoint, "
                "flow_client_id and flow_client_secret_ref"
            )
        return self

    @property
    def llm_tls(self) -> ClientTls:
        """Client TLS towards the language-model backends."""
        return ClientTls(
            ca_file=self.llm_tls_ca_file,
            client_cert=self.llm_tls_client_cert,
            client_key=self.llm_tls_client_key,
            min_version=self.llm_tls_min_version,
        )

    @property
    def siem_tls(self) -> ClientTls:
        """Client TLS of the SIEM links."""
        return ClientTls(
            ca_file=self.siem_tls_ca_file,
            client_cert=self.siem_tls_client_cert,
            client_key=self.siem_tls_client_key,
        )

    @property
    def clamav_tls(self) -> ClientTls:
        """Client TLS of a ``tls://`` scanner address (ADR-0117)."""
        return ClientTls(
            ca_file=self.clamav_tls_ca_file,
            client_cert=self.clamav_tls_client_cert,
            client_key=self.clamav_tls_client_key,
        )

    @model_validator(mode="after")
    def _llm_tls(self) -> Settings:
        self.llm_tls  # noqa: B018 - raises on missing files or a lone key
        self.siem_tls  # noqa: B018
        self.clamav_tls  # noqa: B018
        return self

    @property
    def app_origin(self) -> str:
        """Origin of the app host, the same one the console frames (E-20)."""
        return derive_app_origin(self.public_url, self.usercontent_url, self.core_app_domain)

    @model_validator(mode="after")
    def _app_origin(self) -> Settings:
        try:
            self.app_origin  # noqa: B018 - raises on an app origin on a platform host
        except AppOriginError as exc:
            raise ValueError(f"invalid app origin: {exc}") from None
        return self

    @model_validator(mode="after")
    def _internal_listener(self) -> Settings:
        if (self.internal_listener_tls_cert is None) != (self.internal_listener_tls_key is None):
            raise ValueError(
                "internal_listener_tls_cert and internal_listener_tls_key must be set together"
            )
        if self.internal_listener_tls_cert is not None and self.internal_listener_port is None:
            raise ValueError("internal_listener_tls_cert needs internal_listener_port")
        return self

    @model_validator(mode="after")
    def _database_limits(self) -> Settings:
        self.database_limits  # noqa: B018 - raises on an inconsistent combination
        return self

    @field_validator("oidc_scopes")
    @classmethod
    def _no_audience_at_sign_in(cls, value: str) -> str:
        # An aud-* scope at sign-in would put a foreign audience into the
        # session token; audiences come from exchanges, one per token. That
        # Studio holds no delegation is the realm's part: its client offers no
        # offline_access (PLT-58-A1). Entra needs offline_access for any
        # refresh token, so it is not refused here.
        if any(has_exchange_prefix(scope) for scope in value.split()):
            raise ValueError("oidc_scopes must not request an aud-* scope")
        return value

    @field_validator("clamav_url")
    @classmethod
    def _clamav_address(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parse_address(value)  # raises ValueError with the expected form
        return value.strip()

    @field_validator("oidc_backchannel_origin")
    @classmethod
    def _backchannel_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return parse_origin(value, name="oidc_backchannel_origin")
        except BackchannelError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("sts_token_ttl")
    @classmethod
    def _ttl_cap(cls, value: int) -> int:
        # Spec section 4: downstream tokens live at most 300 seconds. A larger
        # value is a misconfiguration, never something to clamp silently.
        if value > MAX_STS_TOKEN_TTL:
            raise ValueError(f"sts_token_ttl must not exceed {MAX_STS_TOKEN_TTL} seconds")
        return value

    @field_validator("session_encryption_key")
    @classmethod
    def _session_key(cls, value: SecretStr) -> SecretStr:
        _decode_key(value.get_secret_value(), name="session_encryption_key", length=32)
        return value

    @field_validator("pseudonym_key")
    @classmethod
    def _pseudonym_key(cls, value: SecretStr) -> SecretStr:
        _decode_key(value.get_secret_value(), name="pseudonym_key", minimum=32)
        return value

    # -- derived -----------------------------------------------------------
    @property
    def database_limits(self) -> DatabaseLimits:
        """Session and migration limits of the gateway's database connections."""
        return DatabaseLimits(
            statement_timeout_ms=self.database_statement_timeout_ms,
            lock_timeout_ms=self.database_lock_timeout_ms,
            connect_deadline_s=self.database_connect_deadline_s,
            migration_lock_timeout_ms=self.database_migration_lock_timeout_ms,
            migration_statement_timeout_ms=self.database_migration_statement_timeout_ms,
            migration_attempts=self.database_migration_attempts,
        )

    @property
    def session_key_bytes(self) -> bytes:
        """Raw 32-byte AES-GCM key for stored IdP tokens and login state."""
        return _decode_key(self.session_encryption_key.get_secret_value(), name="key", length=32)

    @property
    def pseudonym_key_bytes(self) -> bytes:
        """Raw HMAC key for access-log pseudonyms."""
        return _decode_key(self.pseudonym_key.get_secret_value(), name="key", minimum=32)

    @property
    def role_denylist_set(self) -> frozenset[str]:
        """Roles that are never copied into downstream tokens (IAM-04).

        Every platform role, and every name mapped to one
        (``claims.BASE_ROLES``), is always denied; the setting only adds roles
        (for example IdP-specific admin roles). An unset variable therefore
        cannot leak governance roles to connectors.
        """
        return PLATFORM_ROLE_NAMES | BASE_ROLES.keys() | _split(self.role_denylist)

    @property
    def claim_attribute_names(self) -> tuple[str, ...]:
        """Claims copied verbatim into principal attributes."""
        return tuple(sorted(_split(self.claim_attributes)))

    @property
    def scopes(self) -> tuple[str, ...]:
        """Requested OIDC scopes; ``openid`` is always included."""
        items = [s for s in self.oidc_scopes.split() if s]
        if "openid" not in items:
            items.insert(0, "openid")
        return tuple(items)

    @property
    def secure_cookies(self) -> bool:
        """Always true: ``__Host-`` cookies require the Secure attribute."""
        return True


def _split(value: str) -> frozenset[str]:
    return frozenset(item.strip() for item in re.split(r"[,\s]+", value) if item.strip())


_SECRET_FIELDS = frozenset(
    name for name, info in Settings.model_fields.items() if "SecretStr" in str(info.annotation)
)


def load_settings(environ: Mapping[str, str]) -> Settings:
    """Build :class:`Settings` from an environment mapping.

    ``PAPAIA_STUDIO_<NAME>_FILE`` is honoured for every field; the file content is
    used with one trailing newline stripped (as written by most secret tools).
    """
    values: dict[str, Any] = {}
    for name in Settings.model_fields:
        env_name = ENV_PREFIX + name.upper()
        direct = environ.get(env_name)
        file_ref = environ.get(env_name + "_FILE")
        if direct is not None and file_ref is not None:
            raise ConfigError(f"set either {env_name} or {env_name}_FILE, not both")
        if file_ref is not None:
            try:
                content = Path(file_ref).read_text(encoding="utf-8")
            except OSError as exc:
                raise ConfigError(f"cannot read {env_name}_FILE") from exc
            values[name] = content.removesuffix("\n").removesuffix("\r")
        elif direct is not None and direct != "":
            values[name] = direct
    try:
        values["security_profile"] = resolve_profile(environ, ENV_PREFIX + "SECURITY_PROFILE")
    except SecurityProfileError as exc:
        raise ConfigError(str(exc)) from None
    try:
        return Settings.model_validate(values)
    except ValidationError as exc:
        # Never echo secret values back into logs: report field names only.
        problems = "; ".join(
            f"{ENV_PREFIX}{'.'.join(str(p) for p in err['loc']).upper()}: {err['msg']}"
            for err in exc.errors(include_input=False, include_url=False)
        )
        # ``from None``: the chained pydantic error would print input values.
        raise ConfigError(f"invalid configuration: {problems}") from None


def secret_field_names() -> frozenset[str]:
    """Names of settings that hold secrets (for documentation and tests)."""
    return _SECRET_FIELDS
