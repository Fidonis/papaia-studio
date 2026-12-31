"""Runtime configuration from ``PAPAIA_STUDIO_CP_*`` environment variables.

Every secret can also be given as ``PAPAIA_STUDIO_CP_<NAME>_FILE`` pointing to a
mounted file (Docker/Kubernetes secrets); the file wins over nothing but loses
to an explicitly set value, so a misconfiguration is visible rather than
silently merged. Keys are base64 encoded and must decode to at least 32 bytes,
because every key here protects either integrity (HMAC) or confidentiality
(AES-256-GCM) and short keys would silently weaken both.

The settings object is immutable and created once per process; tests build
their own instance instead of patching the environment.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from papaia_studio_core.dbresilience import DatabaseLimits
from papaia_studio_core.security_profile import (
    SecurityProfile,
    SecurityProfileError,
    resolve_profile,
)
from papaia_studio_core.tlsclient import ClientTls

__all__ = [
    "DEFAULT_DEPUTY_MAX_DAYS",
    "DEPUTY_MAX_DAYS_RANGE",
    "SUITE_DEPUTY_MAX_DAYS",
    "InternalAuthMode",
    "Settings",
    "decode_key",
]

ENV_PREFIX = "PAPAIA_STUDIO_CP_"
_CALLER_ID = re.compile(r"[a-z][a-z0-9-]{0,62}")
MIN_KEY_BYTES = 32
#: Suite-wide longest deputy period in days, read by Studio and papaia-flow alike
#: (ADR-0074); ``PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS`` overrides it for Studio only.
SUITE_DEPUTY_MAX_DAYS = "PAPAIA_DEPUTY_MAX_DAYS"
DEFAULT_DEPUTY_MAX_DAYS = 90
#: Bounds of the deputy period: one day up to three years (parental leave).
DEPUTY_MAX_DAYS_RANGE = (1, 1095)

#: Optional settings for which an empty value means "not set" (the add-on's
#: Compose file leaves them empty while internal TLS is off).
_EMPTY_IS_UNSET = (
    "internal_auth_mode",
    "deputy_max_days",
    "tls_cert_file",
    "tls_key_file",
    "tls_ca_file",
    "erasure_key_file",
    "erasure_target_dir",
    "erasure_local_dir",
    "erasure_mirror_dir",
)

#: Fields that may be provided through ``<NAME>_FILE``.
_FILE_FIELDS = (
    "database_url",
    "internal_secret",
    "internal_app_host_secret",
    "trail_pseudonym_key",
    "trail_mapping_key",
    "attribute_signing_key",
    "data_encryption_key",
    "scim_tokens",
    "metrics_token",
)


class InternalAuthMode(StrEnum):
    """How gateway-only endpoints under ``/internal/v1`` authenticate callers."""

    SECRET = "secret"  # noqa: S105 - mode name, not a credential
    MTLS_HEADER = "mtls_header"
    #: The control plane terminates TLS itself and checks the subject CN of the
    #: verified client certificate (ADR-0073); needs ``tls_*``.
    MTLS = "mtls"


def decode_key(value: SecretStr, name: str) -> bytes:
    """Decode a base64 key and enforce the minimum length."""
    raw = value.get_secret_value().strip()
    try:
        key = base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{name} must be base64 encoded") from exc
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"{name} must decode to at least {MIN_KEY_BYTES} bytes")
    return key


def _split_list(value: Any) -> Any:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    """Control-plane settings. See ``docs/operations/configuration.md``."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        frozen=True,
        extra="ignore",
        case_sensitive=False,
    )

    # -- operating mode ------------------------------------------------------
    #: ``suite``: part of the papaia stack, where papaia-audit is the only place
    #: audit rows are read; the module's own trail answers no read request
    #: (governance GV-01, ISB-P16). ``standalone``: without the platform core,
    #: the trail keeps its read routes (GE-17). The add-on sets ``suite``.
    mode: Literal["suite", "standalone"] = "standalone"

    # -- storage -------------------------------------------------------------
    database_url: SecretStr = Field(
        description="SQLAlchemy URL, e.g. postgresql+asyncpg://user:pass@host/db"
    )
    database_pool_size: Annotated[int, Field(ge=1, le=200)] = 10
    database_max_overflow: Annotated[int, Field(ge=0, le=200)] = 10
    database_statement_timeout_ms: Annotated[int, Field(ge=0)] = 30_000
    #: Time limits against stalls (ADR-0067): lock wait of every session, the
    #: connect deadline at startup and the limits of migrations.
    database_lock_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 5_000
    database_connect_deadline_s: Annotated[float, Field(ge=0, le=3_600)] = 120.0
    database_migration_lock_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 5_000
    database_migration_statement_timeout_ms: Annotated[int, Field(ge=10_000, le=86_400_000)] = (
        1_800_000
    )
    database_migration_attempts: Annotated[int, Field(ge=1, le=20)] = 5
    bundle_root: Path = Path("/var/lib/papaia-studio/bundles")
    git_root: Path = Path("/var/lib/papaia-studio/git")
    run_migrations: bool = True
    #: Graceful drain (ADR-0067): seconds between the stop signal (readiness
    #: answers ``draining``) and closing the listener, and the longest wait for
    #: requests in flight afterwards.
    drain_delay_s: Annotated[float, Field(ge=0, le=60)] = 5.0
    shutdown_timeout_s: Annotated[int, Field(ge=1, le=300)] = 20

    # -- principal assertion from the gateway STS ----------------------------
    principal_issuer: str = Field(description="Expected 'iss' of X-Papaia-Studio-Principal")
    principal_audience: str = "control-plane"
    principal_jwks_url: str | None = None
    principal_jwks_file: Path | None = None
    principal_algorithms: Annotated[tuple[str, ...], NoDecode] = ("ES256",)
    principal_max_ttl_seconds: Annotated[int, Field(ge=1, le=300)] = 300
    principal_leeway_seconds: Annotated[int, Field(ge=0, le=60)] = 10
    #: Mirror of the gateway's step-up rule (SR-06): shell requests to the routes
    #: in ``papaia_studio_core.channels.STEP_UP_RULES`` need an ``auth_time`` at most
    #: this many seconds old. Keep equal to the gateway's ``PAPAIA_STUDIO_STEP_UP_MAX_AGE``.
    step_up_max_age: Annotated[int, Field(ge=60, le=86_400)] = 900
    jwks_cache_seconds: Annotated[int, Field(ge=10, le=86_400)] = 300
    jwks_min_refresh_seconds: Annotated[int, Field(ge=1, le=3600)] = 30

    # -- internal endpoints (gateway only) -----------------------------------
    internal_auth_mode: InternalAuthMode = InternalAuthMode.SECRET
    internal_secret: SecretStr | None = None
    internal_mtls_header: str = "X-Papaia-Studio-Client-Cert-Sha256"
    internal_mtls_fingerprints: Annotated[tuple[str, ...], NoDecode] = ()
    #: Separate credential of the app-host. It authorizes only
    #: ``GET /internal/v1/killswitch/releases``; a compromised app-host (the
    #: most exposed static server) thus gains no gateway-level access.
    internal_app_host_secret: SecretStr | None = None
    internal_app_host_mtls_fingerprints: Annotated[tuple[str, ...], NoDecode] = ()
    #: ``mtls``: subject CNs of the client certificates that open every internal
    #: route (the gateway) and only the kill-list routes (the app-host).
    internal_mtls_identities: Annotated[tuple[str, ...], NoDecode] = ("papaia-studio-gateway",)
    internal_app_host_mtls_identities: Annotated[tuple[str, ...], NoDecode] = (
        "papaia-studio-app-host",
    )

    # -- internal TLS (ADR-0073, certificates from the suite PKI) -------------
    #: Server certificate (with chain) and key of the control plane's listener.
    #: Set, the listener speaks TLS 1.3 only.
    tls_cert_file: Path | None = None
    tls_key_file: Path | None = None
    #: CA bundle of the suite PKI: verifies client certificates on the listener
    #: and the gateway's JWKS endpoint (``principal_jwks_url``).
    tls_ca_file: Path | None = None

    # -- erasure journal (sicherheit §4.9, RE-06, RE-65) -----------------------
    #: The installation key ``erasure-hmac`` of the core (hex text), the
    #: journal folder at the backup target (``<target>/erasure-journal``) and
    #: the local copy (volume ``papaia-erasure``, never backed up). All three
    #: or none: without them (standalone) deletions are not journaled and the
    #: start check is off.
    erasure_key_file: Path | None = None
    erasure_target_dir: Path | None = None
    erasure_local_dir: Path | None = None
    #: Optional second place of the journal (``--erasure-mirror`` of the core).
    erasure_mirror_dir: Path | None = None
    #: Subject CNs of the verified client certificates that may call
    #: ``POST /internal/lifecycle`` (the core start gate). Only with ``mtls``.
    lifecycle_callers: Annotated[tuple[str, ...], NoDecode] = ("papaia-lifecycle",)

    # -- keys ----------------------------------------------------------------
    trail_pseudonym_key: SecretStr
    trail_mapping_key: SecretStr
    trail_mapping_key_id: Annotated[str, Field(min_length=1, max_length=64)] = "k1"
    attribute_signing_key: SecretStr
    data_encryption_key: SecretStr

    # -- SCIM ----------------------------------------------------------------
    #: ``tenant=token`` pairs, comma separated. Tokens are compared in constant time.
    scim_tokens: SecretStr | None = None

    # -- governance defaults -------------------------------------------------
    default_tenant: Annotated[str, Field(min_length=1, max_length=64)] = "default"
    default_preset: str = "midsize"
    handover_deadline_days: Annotated[int, Field(ge=1, le=365)] = 30
    #: Page of the Manager where roles are assigned, filtered to Studio (PLT-77).
    #: Build-request tasks link there ("Rollen vergeben (in Manager)"); unset,
    #: the task carries no link. Only ``https:``.
    manager_roles_url: Annotated[str, Field(pattern=r"^https://[^\s\"<>]{1,2040}$")] | None = None
    inactivity_days: Annotated[int, Field(ge=7, le=3650)] = 90
    inactivity_second_reminder_days: Annotated[int, Field(ge=1, le=365)] = 14
    recertification_grace_days: Annotated[int, Field(ge=1, le=365)] = 30
    killswitch_confirm_hours: Annotated[int, Field(ge=1, le=720)] = 48
    metrics_k_min: Annotated[int, Field(ge=5, le=1000)] = 5
    #: IdP groups that carry a qualification level, not a team (regular
    #: expression, full match; empty disables). Mirrors the gateway's
    #: ``PAPAIA_STUDIO_CLAIM_QUALIFICATION=group:<regex>``: such groups are never
    #: offered as the team of an app. Groups named in role-mapping documents
    #: are hidden as well, whatever this pattern says.
    qualification_group_pattern: Annotated[str, Field(max_length=255)] = r"papaia-studio-q[0-4]"

    # -- runner and builder (ADR-0023) ----------------------------------------
    #: Origin of the app-host: a second domain (recommended) or
    #: ``apps.<base domain>``, never the console origin (E-20).
    #: Launch descriptors then carry an absolute bundle URL; without it they
    #: carry only the content-addressed path and the shell prefixes its own
    #: configured user-content origin.
    app_host_url: Annotated[str, Field(pattern=r"^https?://[^/\s]+$")] | None = None
    #: Public origin of the console; drafts then carry a link the CLI prints
    #: ("open in the console"). Without it the link is omitted.
    console_url: Annotated[str, Field(pattern=r"^https?://[^/\s]+$")] | None = None
    #: Lifetime of a signed launch descriptor.
    launch_ttl_seconds: Annotated[int, Field(ge=30, le=3600)] = 300
    #: Lifetime of a builder preview build.
    preview_ttl_minutes: Annotated[int, Field(ge=5, le=1440)] = 60

    # -- scheduler -----------------------------------------------------------
    scheduler_enabled: bool = True
    scheduler_interval_seconds: Annotated[int, Field(ge=5, le=86_400)] = 300

    #: Bearer token that reads ``/metrics`` (ADR-0069); unset, it is open on the internal port.
    metrics_token: SecretStr | None = None

    # -- trail export to the SIEM (ADR-0068) -----------------------------------
    #: HTTPS endpoint that receives the governance trail as JSON batches
    #: (``papaia.trail/1``), at least once, from a stored position per tenant.
    #: Unset: no export. Plain ``http`` is refused under ``kritis``.
    siem_url: Annotated[str, Field(pattern=r"^https?://\S+$")] | None = None
    #: CA bundle, client certificate and key of the SIEM link (mTLS).
    siem_tls_ca_file: Path | None = None
    siem_tls_client_cert: Path | None = None
    siem_tls_client_key: Path | None = None
    #: Events per request (one request per tenant and tick until caught up).
    siem_batch_size: Annotated[int, Field(ge=1, le=5000)] = 500
    siem_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 10.0

    # -- works-council mail digest (M8, ADR-0056) ------------------------------
    #: Compose digests for the gateway to deliver. The control plane has no
    #: network path to a mail relay; the gateway claims composed mails through
    #: ``/internal/v1/notice-mail`` and submits them with its own SMTP settings
    #: (``PAPAIA_STUDIO_NOTICE_MAIL_ENABLED``). Keep both switches equal.
    wc_digest_enabled: bool = False
    #: ISO weekday (1 = Monday) and hour (UTC) from which the weekly overview
    #: of a week is due; daily overviews use the hour only.
    wc_digest_weekday: Annotated[int, Field(ge=1, le=7)] = 1
    wc_digest_hour: Annotated[int, Field(ge=0, le=23)] = 7

    # -- HTTP ----------------------------------------------------------------
    max_request_bytes: Annotated[int, Field(ge=1024)] = 25 * 1024 * 1024
    page_size_default: Annotated[int, Field(ge=1, le=500)] = 50
    page_size_max: Annotated[int, Field(ge=1, le=1000)] = 200
    idempotency_retention_hours: Annotated[int, Field(ge=1, le=720)] = 24
    #: Start although a key does not fit the stored data (ADR-0107). Only for a
    #: key that is lost for good: what was made with it stays unreadable.
    allow_changed_keys: bool = False
    #: Read-only directory of catalog documents (connectors, data sources,
    #: views, LLM models) applied at start-up when the entry does not exist yet
    #: (B-4EYES, ADR-0035). The host operator controls it like the secrets, so
    #: creations from it need no second person; existing entries never change.
    catalog_seed_dir: Path | None = None
    #: Browser-facing issuer of the platform IdP (the core's ``OIDC_ISSUER``).
    #: A seed document may write ``${OIDC_ISSUER}`` in its
    #: ``token_exchange.token_endpoint``; it is expanded from this value at
    #: start-up. Unset, such a document is skipped (fail closed).
    oidc_issuer: str | None = None
    #: Platform catalog rendered by the core (``platform/services.json``, mounted
    #: read-only under ``/run/papaia/platform``; S-03). Unset or absent file:
    #: Studio runs stand-alone and offers no platform connections.
    platform_services_file: Path | None = None
    #: Four eyes of an installation without the papaia platform (ADR-0106). As part
    #: of the platform (mode ``suite`` or a catalog) only the platform's setting counts.
    standalone_four_eyes: Literal["on", "off"] = "on"
    #: How often the catalog is read; a new entry is offered within twice this.
    platform_services_poll_seconds: Annotated[int, Field(ge=5, le=30)] = 30
    #: Group directory rendered by the core (``platform/groups.json``, RE-14):
    #: ids, paths and display names of the realm groups, no members. Groups of
    #: it are offered for sharing (spec S-13). Unset or absent file: only the
    #: owners, named people and the whole organisation can be chosen.
    platform_groups_file: Path | None = None
    #: Tenant the offered sources belong to (default: ``default_tenant``).
    platform_services_tenant: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    #: Gateway client and secret reference used in connectors made from offers.
    platform_services_client_id: Annotated[str, Field(min_length=1, max_length=255)] = (
        "papaia-studio-gateway"
    )
    platform_services_secret_ref: Annotated[str, Field(min_length=1, max_length=255)] = (
        "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET"  # noqa: S105 - a reference, not a secret
    )
    #: Vetted library copies (``<name>@<version>/<file>``, normally
    #: ``templates/vendor-libs``) for the upload fix that replaces a CDN script
    #: with a vendored copy (M5, S3). Every file is checked against its SHA-384
    #: before it is written into an app; unset or missing, that fix stays guided.
    vendor_libs_dir: Path | None = None
    #: Token endpoints a ``token_exchange`` block may name (absolute HTTPS URLs,
    #: comma separated), checked at submit time for a clear error. Same value
    #: as the gateway's ``PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST``, which is the
    #: enforcing check; empty skips the submit-time check here.
    token_endpoint_allowlist: Annotated[tuple[str, ...], NoDecode] = ()
    #: Longest deputy period in days (ADR-0074): a customer setting, checked when a
    #: deputy is named; entries recorded earlier keep their end. Defaults to the
    #: suite-wide ``PAPAIA_DEPUTY_MAX_DAYS`` so that Studio and papaia-flow agree.
    deputy_max_days: Annotated[
        int, Field(ge=DEPUTY_MAX_DAYS_RANGE[0], le=DEPUTY_MAX_DAYS_RANGE[1])
    ] = DEFAULT_DEPUTY_MAX_DAYS
    #: Remote app catalogs (ADR-0120): the gateway fetches a source again this
    #: many minutes after a good fetch, and after a failure once the retry time
    #: has passed. "Fetch now" in the console makes a source due at once.
    app_catalog_refresh_minutes: Annotated[int, Field(ge=15, le=10_080)] = 360
    app_catalog_retry_minutes: Annotated[int, Field(ge=1, le=1440)] = 30
    #: Largest sum of bundle bytes one fetched or imported catalog may keep.
    app_catalog_max_bytes: Annotated[int, Field(ge=1024 * 1024, le=4 * 1024**3)] = 256 * 1024**2
    #: ``standard`` or ``kritis`` (ADR-0068): ``PAPAIA_STUDIO_CP_SECURITY_PROFILE``,
    #: else the platform-wide ``PAPAIA_SECURITY_PROFILE``; never weaker than it.
    security_profile: SecurityProfile = SecurityProfile.STANDARD
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: Literal["json", "text"] = "json"
    host: str = "0.0.0.0"  # noqa: S104 - container default; bound behind the gateway network
    port: Annotated[int, Field(ge=1, le=65535)] = 8080

    @model_validator(mode="before")
    @classmethod
    def _read_secret_files(cls, data: Any) -> Any:
        """Fill ``<NAME>`` from ``PAPAIA_STUDIO_CP_<NAME>_FILE`` when not set directly."""
        if not isinstance(data, dict):
            return data
        result = {
            key: value
            for key, value in data.items()
            if not (key in _EMPTY_IS_UNSET and isinstance(value, str) and not value.strip())
        }
        if "deputy_max_days" not in result:
            suite = os.environ.get(SUITE_DEPUTY_MAX_DAYS, "").strip()
            if suite:
                result["deputy_max_days"] = suite
        own = result.get("security_profile")
        try:
            result["security_profile"] = resolve_profile(
                {
                    f"{ENV_PREFIX}SECURITY_PROFILE": str(own or ""),
                    "PAPAIA_SECURITY_PROFILE": os.environ.get("PAPAIA_SECURITY_PROFILE", ""),
                },
                f"{ENV_PREFIX}SECURITY_PROFILE",
            )
        except SecurityProfileError as exc:
            raise ValueError(str(exc)) from None
        for name in _FILE_FIELDS:
            if result.get(name) is not None:
                continue
            path = os.environ.get(f"{ENV_PREFIX}{name.upper()}_FILE")
            if path:
                result[name] = Path(path).read_text(encoding="utf-8").strip()
        return result

    @field_validator(
        "principal_algorithms",
        "internal_mtls_fingerprints",
        "internal_app_host_mtls_fingerprints",
        "internal_mtls_identities",
        "internal_app_host_mtls_identities",
        "token_endpoint_allowlist",
        "lifecycle_callers",
        mode="before",
    )
    @classmethod
    def _lists(cls, value: Any) -> Any:
        return tuple(_split_list(value)) if isinstance(value, str) else value

    @field_validator("manager_roles_url", mode="before")
    @classmethod
    def _empty_is_unset(cls, value: Any) -> Any:
        # Compose hands an unset variable over as ``""``; that means "no link".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("principal_algorithms")
    @classmethod
    def _asymmetric_only(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        allowed = {"ES256", "ES384", "ES512", "RS256", "PS256", "EdDSA"}
        if not value or not set(value) <= allowed:
            raise ValueError(
                "principal_algorithms must be a non-empty set of asymmetric algorithms"
            )
        return value

    @field_validator("qualification_group_pattern")
    @classmethod
    def _valid_pattern(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError("qualification_group_pattern must be a regular expression") from exc
        return value

    @field_validator("token_endpoint_allowlist")
    @classmethod
    def _https_endpoints(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for url in value:
            if not url.startswith("https://") or any(c.isspace() for c in url):
                raise ValueError("token_endpoint_allowlist entries must be absolute https URLs")
        return value

    @field_validator("internal_mtls_fingerprints", "internal_app_host_mtls_fingerprints")
    @classmethod
    def _fingerprints(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(v.replace(":", "").lower() for v in value)

    @model_validator(mode="after")
    def _internal_tls(self) -> Settings:
        if (self.tls_cert_file is None) != (self.tls_key_file is None):
            raise ValueError("tls_cert_file and tls_key_file must be set together")
        if self.internal_auth_mode is not InternalAuthMode.MTLS:
            return self
        if self.tls_cert_file is None or self.tls_ca_file is None:
            raise ValueError("internal_auth_mode=mtls needs tls_cert_file and tls_ca_file")
        if not self.internal_mtls_identities:
            raise ValueError("internal_mtls_identities is required for mtls")
        if set(self.internal_mtls_identities) & set(self.internal_app_host_mtls_identities):
            raise ValueError("the app-host needs its own client certificate identity")
        return self

    @model_validator(mode="after")
    def _consistent(self) -> Settings:
        if self.principal_jwks_url is None and self.principal_jwks_file is None:
            raise ValueError("set principal_jwks_url or principal_jwks_file")
        if self.internal_auth_mode is InternalAuthMode.SECRET:
            secret = self.internal_secret
            if secret is None or len(secret.get_secret_value()) < MIN_KEY_BYTES:
                raise ValueError(
                    f"internal_secret must have at least {MIN_KEY_BYTES} characters "
                    "when internal_auth_mode=secret"
                )
        elif (
            self.internal_auth_mode is InternalAuthMode.MTLS_HEADER
            and not self.internal_mtls_fingerprints
        ):
            raise ValueError("internal_mtls_fingerprints is required for mtls_header")
        app_host = self.internal_app_host_secret
        if app_host is not None:
            value = app_host.get_secret_value()
            if len(value) < MIN_KEY_BYTES:
                raise ValueError(
                    f"internal_app_host_secret must have at least {MIN_KEY_BYTES} characters"
                )
            if self.internal_secret is not None and value == (
                self.internal_secret.get_secret_value()
            ):
                raise ValueError("internal_app_host_secret must differ from internal_secret")
        if set(self.internal_app_host_mtls_fingerprints) & set(self.internal_mtls_fingerprints):
            raise ValueError("the app-host needs its own client certificate")
        for name in (
            "trail_pseudonym_key",
            "trail_mapping_key",
            "attribute_signing_key",
            "data_encryption_key",
        ):
            decode_key(getattr(self, name), name)
        keys = {
            decode_key(self.trail_pseudonym_key, "trail_pseudonym_key"),
            decode_key(self.trail_mapping_key, "trail_mapping_key"),
            decode_key(self.attribute_signing_key, "attribute_signing_key"),
            decode_key(self.data_encryption_key, "data_encryption_key"),
        }
        if len(keys) != 4:  # noqa: PLR2004 - four distinct keys
            raise ValueError("trail, mapping, attribute and data keys must all be different")
        self.scim_token_map()  # validates the format
        self.database_limits  # noqa: B018 - validates the combination of limits
        return self

    # -- derived -------------------------------------------------------------
    @property
    def siem_tls(self) -> ClientTls:
        """Client TLS of the SIEM link."""
        return ClientTls(
            ca_file=self.siem_tls_ca_file,
            client_cert=self.siem_tls_client_cert,
            client_key=self.siem_tls_client_key,
        )

    @model_validator(mode="after")
    def _erasure_journal(self) -> Settings:
        parts = {
            "erasure_key_file": self.erasure_key_file,
            "erasure_target_dir": self.erasure_target_dir,
            "erasure_local_dir": self.erasure_local_dir,
        }
        missing = sorted(name for name, value in parts.items() if value is None)
        if missing and len(missing) < len(parts):
            raise ValueError(f"the erasure journal needs {', '.join(missing)} as well")
        if self.erasure_mirror_dir is not None and missing:
            raise ValueError("erasure_mirror_dir needs the erasure journal settings")
        if not all(_CALLER_ID.fullmatch(c) for c in self.lifecycle_callers):
            raise ValueError("lifecycle_callers must match [a-z][a-z0-9-]{0,62}")
        return self

    @model_validator(mode="after")
    def _siem_tls(self) -> Settings:
        self.siem_tls  # noqa: B018 - raises on missing files or a lone key
        return self

    @property
    def database_limits(self) -> DatabaseLimits:
        """Session and migration limits of the control plane's connections."""
        return DatabaseLimits(
            statement_timeout_ms=self.database_statement_timeout_ms,
            lock_timeout_ms=self.database_lock_timeout_ms,
            connect_deadline_s=self.database_connect_deadline_s,
            migration_lock_timeout_ms=self.database_migration_lock_timeout_ms,
            migration_statement_timeout_ms=self.database_migration_statement_timeout_ms,
            migration_attempts=self.database_migration_attempts,
        )

    @property
    def trail_pseudonym_key_bytes(self) -> bytes:
        """HMAC key for trail actor pseudonyms."""
        return decode_key(self.trail_pseudonym_key, "trail_pseudonym_key")

    @property
    def trail_mapping_key_bytes(self) -> bytes:
        """AES-256-GCM key for the pseudonym mapping table."""
        return decode_key(self.trail_mapping_key, "trail_mapping_key")[:32]

    @property
    def attribute_signing_key_bytes(self) -> bytes:
        """HMAC key for the signed attribute store (quiz evidence)."""
        return decode_key(self.attribute_signing_key, "attribute_signing_key")

    @property
    def data_encryption_key_bytes(self) -> bytes:
        """AES-256-GCM key for personal identifiers in subject requests."""
        return decode_key(self.data_encryption_key, "data_encryption_key")[:32]

    def scim_token_map(self) -> dict[str, str]:
        """``{tenant: token}`` parsed from :attr:`scim_tokens`."""
        if self.scim_tokens is None:
            return {}
        result: dict[str, str] = {}
        for pair in self.scim_tokens.get_secret_value().split(","):
            if not pair.strip():
                continue
            tenant, sep, token = pair.strip().partition("=")
            if not sep or not tenant or len(token) < MIN_KEY_BYTES:
                raise ValueError(
                    f"scim_tokens must be tenant=token pairs with tokens of at least "
                    f"{MIN_KEY_BYTES} characters"
                )
            result[tenant] = token
        return result
