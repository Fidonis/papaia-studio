"""Production wiring: build a :class:`~papaia_studio_gateway.app.Gateway` from settings.

Everything stateful that must be shared by replicas (sessions, app storage,
LLM budgets, pending downloads) goes to PostgreSQL when
``PAPAIA_STUDIO_DATABASE_URL`` is set. Without a database the gateway runs with
in-memory stores and logs a warning: acceptable for local development with one
process, never for production (sessions would not survive a restart and could
not be shared).
"""

from __future__ import annotations

import json
import logging
import ssl
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from papaia_kit.catalog import ServicesReader

from papaia_studio_core.backchannel import Backchannel
from papaia_studio_core.channels import BUILTIN_BUILDER_CLIENT, RUN_CALLER
from papaia_studio_core.classes import DataClass
from papaia_studio_core.observability import inject_trace_headers
from papaia_studio_core.pseudonym import Pseudonymizer
from papaia_studio_gateway.allowlist import OutboundHostPolicy, TokenEndpointAllowlist, parse_list
from papaia_studio_gateway.app import Gateway, GatewayConfig
from papaia_studio_gateway.assistant_auth import AssistantAuth, JtiStore, JwksSource
from papaia_studio_gateway.attachments import (
    AttachmentStore,
    MemoryAttachmentStore,
    PostgresAttachmentStore,
)
from papaia_studio_gateway.audit import (
    AccessLog,
    ControlPlaneEventSink,
    OtlpSink,
    SecurityEvents,
    build_sinks,
)
from papaia_studio_gateway.backchannel import BackchannelTransport, outbound_client
from papaia_studio_gateway.builder import BuilderService, BuilderSettings
from papaia_studio_gateway.catalog_fetch import CatalogFetcher
from papaia_studio_gateway.claims import ClaimMapping, GraphGroupResolver
from papaia_studio_gateway.config import ConfigError, Settings
from papaia_studio_gateway.console_frame import (
    DEFAULT_INSTALLATION,
    ConsoleFrame,
    ManifestError,
    load_manifest,
)
from papaia_studio_gateway.console_routes import RoutesError, load_routes
from papaia_studio_gateway.controlplane import (
    ControlPlaneClient,
    ControlPlaneError,
    TokenExchangeConfig,
)
from papaia_studio_gateway.crypto import SealedBox, token_digest
from papaia_studio_gateway.data_client import DataMetrics
from papaia_studio_gateway.db import create_pool, migrate
from papaia_studio_gateway.decisions import DecisionLog, MemoryDecisionLog, PostgresDecisionLog
from papaia_studio_gateway.documents import DocumentSettings
from papaia_studio_gateway.downloads import (
    DownloadStore,
    MemoryDownloadStore,
    PostgresDownloadStore,
)
from papaia_studio_gateway.egress import EgressGate
from papaia_studio_gateway.file_safety import FileSettings
from papaia_studio_gateway.flow_steps import FlowSteps
from papaia_studio_gateway.frames import FrameStore, MemoryFrameStore, PostgresFrameStore
from papaia_studio_gateway.halt import HaltGuard
from papaia_studio_gateway.keys import (
    FileKeyStore,
    KeyRing,
    KeyStore,
    MemoryKeyStore,
    first_maintenance,
)
from papaia_studio_gateway.knowledge import KnowledgeHints
from papaia_studio_gateway.llm import (
    BudgetLedger,
    LlmProxy,
    MemoryBudgetLedger,
    PostgresBudgetLedger,
)
from papaia_studio_gateway.mail import (
    EgressCounters,
    Mailer,
    MailSettings,
    MemoryEgressCounters,
    PostgresEgressCounters,
)
from papaia_studio_gateway.mcp_client import McpConnectorClient, platform_http
from papaia_studio_gateway.me_auth import MeAuth
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.my_tasks import MyTasks
from papaia_studio_gateway.notices import NoticeMailRelay
from papaia_studio_gateway.oauth import (
    Channel,
    MemoryOAuthStore,
    OAuthClient,
    OAuthServer,
    OAuthSettings,
    OAuthStore,
    PostgresOAuthStore,
)
from papaia_studio_gateway.offline import (
    MemoryOfflineReceipts,
    OfflineReceipts,
    PostgresOfflineReceipts,
)
from papaia_studio_gateway.oidc import OidcClient
from papaia_studio_gateway.overload import OverloadLimits
from papaia_studio_gateway.platform_audit import (
    AuditClientTransport,
    AuditRecorder,
    MemoryAuditRecorder,
    PostgresAuditRecorder,
)
from papaia_studio_gateway.platform_builder import platform_builder_tokens
from papaia_studio_gateway.ratelimit import (
    BucketSpec,
    MemoryRateLimiter,
    RateLimiter,
    RedisRateLimiter,
    redis_client,
)
from papaia_studio_gateway.revocation import (
    MemoryRevocationStore,
    PostgresRevocationStore,
    RevocationService,
    RevocationStore,
)
from papaia_studio_gateway.routes_assistant import AssistantSettings, AssistantSurface
from papaia_studio_gateway.routes_console import issuer_origin
from papaia_studio_gateway.routes_handover import DataHandover, HandoverAuth
from papaia_studio_gateway.routes_me import MeSettings, MeSurface
from papaia_studio_gateway.rpc import IfcSettings, RpcService, RpcSettings
from papaia_studio_gateway.scanner import ClamdScanner
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sessions import MemorySessionStore, PostgresSessionStore, SessionStore
from papaia_studio_gateway.share_notices import (
    AddressBook,
    GroupMembers,
    NotifySettings,
    PrefsReader,
    ServiceToken,
    StudioHint,
    StudioNotifier,
)
from papaia_studio_gateway.speech import SpeechSettings
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.storage_budget import PostgresStorageLedger
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.sts import TokenService
from papaia_studio_gateway.suite_links import SuiteLinks, SuiteTransport
from papaia_studio_gateway.task_source import TaskSourceAuth, TaskSourceSurface
from papaia_studio_gateway.token_exchange import KitClients, TokenExchangeCache, exchanger_for
from papaia_studio_gateway.usage import UsageTracker
from papaia_studio_gateway.views import ViewExecutor
from papaia_studio_gateway.volume import (
    MemoryVolumeStore,
    PostgresVolumeStore,
    VolumeGuard,
    VolumeSettings,
    VolumeStore,
)
from papaia_studio_gateway.write_confirm import WriteConfirmations

__all__ = ["build_gateway", "claim_mapping", "oauth_clients"]

CLI_CLIENT_ID = "papaia-studio-cli"
BUILDER_CLIENT_ID = BUILTIN_BUILDER_CLIENT
BUILDER_MCP_CLIENT_ID = "papaia-studio-builder-mcp"

_LOG = logging.getLogger("papaia_studio.gateway")


def _audit_transport(settings: Settings) -> AuditClientTransport | None:
    """Mutual TLS transport to papaia-audit, or ``None`` while no audit client folder is set.

    The folder is read now, so the log names missing files at the start, not only
    once a row waits. Missing or unusable files never stop the start: the rows wait
    in the outbox until the core issues the certificate (Studio #15).
    """
    if settings.audit_client_dir is None or settings.audit_ingest_url is None:
        _LOG.warning("no audit client folder configured: audit rows wait in the outbox")
        return None
    transport = AuditClientTransport(Path(settings.audit_client_dir), settings.audit_ingest_url)
    transport.check()
    return transport


def suite_links(settings: Settings) -> SuiteLinks:
    """Flow and Data from the settings, else from the platform catalog (ADR-0091)."""
    path = settings.platform_services_file or settings.platform_catalog
    return SuiteLinks(settings, ServicesReader(path).get if path else lambda: None)


def suite_client(
    settings: Settings,
    links: SuiteLinks,
    *,
    event_hooks: Mapping[str, list[Callable[..., Any]]] | None = None,
) -> httpx.AsyncClient:
    """The outbound client; with the suite PKI, Flow and Data are checked against its CA."""
    if settings.mode != "suite" or not settings.internal_mtls_ca:
        return outbound_client(settings, event_hooks=event_hooks)
    inner: httpx.AsyncBaseTransport = httpx.AsyncHTTPTransport()
    if settings.oidc_backchannel_origin is not None:
        channel = Backchannel.of(settings.oidc_issuer, settings.oidc_backchannel_origin)
        inner = BackchannelTransport(channel, inner)
    return httpx.AsyncClient(
        timeout=settings.connector_timeout,
        follow_redirects=False,
        event_hooks=event_hooks,
        transport=SuiteTransport(links, settings.internal_mtls_ca, inner),
    )


def data_handover(
    settings: Settings, http: httpx.AsyncClient, claims: ClaimMapping
) -> DataHandover | None:
    """The handover from papaia Data (S-15), or ``None`` while it is off."""
    if not settings.data_handover_enabled:
        return None
    # The settings validator guarantees every value when the flag is set.
    assert settings.data_url  # noqa: S101
    issuer = settings.data_handover_issuer or settings.oidc_issuer
    token_keys = (
        JwksSource(http, url=settings.data_handover_jwks_url)
        if settings.data_handover_jwks_url
        else JwksSource(http, discovery=issuer)
    )
    return DataHandover(
        auth=HandoverAuth(
            issuer=issuer,
            audience=settings.data_handover_audience,
            parties=settings.data_handover_party_set,
            token_keys=token_keys,
            claims=claims,
        ),
        data_url=settings.data_url,
        exchange=_data_exchange(settings),
        http=http,
        console_url=settings.data_console_url.rstrip("/") if settings.data_console_url else None,
    )


def _data_exchange(settings: Settings) -> TokenExchangeConfig:
    return TokenExchangeConfig.model_validate(
        {
            "kind": "rfc8693",
            "token_endpoint": settings.data_token_endpoint,
            "client_id": settings.data_client_id,
            "client_secret_ref": settings.data_client_secret_ref,
            "audience": settings.data_audience,
        }
    )


def data_metrics(settings: Settings) -> DataMetrics | None:
    """Dashboard figures from papaia Data (S-16) as set explicitly, or ``None``."""
    return SuiteLinks(settings, lambda: None).data()


def assistant_surface(
    settings: Settings,
    http: httpx.AsyncClient,
    claims: ClaimMapping,
    jti_store: JtiStore,
) -> AssistantSurface | None:
    """The channel ``assistant`` (ADR-0072), or ``None`` while it is off."""
    if not settings.assistant_enabled:
        return None
    issuer = settings.assistant_issuer or settings.oidc_issuer
    token_keys = (
        JwksSource(http, url=settings.assistant_jwks_url)
        if settings.assistant_jwks_url
        else JwksSource(http, discovery=issuer)
    )
    if settings.assistant_context_jwks is not None:
        try:
            document = json.loads(settings.assistant_context_jwks)
        except ValueError as exc:
            raise ConfigError("assistant_context_jwks is not a JWKS document") from exc
        if not isinstance(document, dict):
            raise ConfigError("assistant_context_jwks is not a JWKS document")
        context_keys = JwksSource(None, document=document)
    else:
        context_keys = JwksSource(http, url=settings.assistant_context_jwks_url)
    auth = AssistantAuth(
        issuer=issuer,
        audience=settings.assistant_audience,
        parties=settings.assistant_parties,
        token_keys=token_keys,
        context_issuer=str(settings.assistant_context_issuer),
        context_keys=context_keys,
        claims=claims,
        jti_store=jti_store,
    )
    return AssistantSurface(
        auth,
        AssistantSettings(
            rate_per_minute=settings.assistant_rate_per_minute,
            drafts_per_hour=settings.assistant_drafts_per_hour,
            group_rate_per_minute=settings.assistant_group_rate_per_minute,
        ),
    )


def share_notifier(  # noqa: PLR0913 - the peers of the notices
    settings: Settings,
    http: httpx.AsyncClient,
    control_plane: ControlPlaneClient,
    mailer: Mailer,
    secrets: SecretResolver,
    *,
    allowlist: TokenEndpointAllowlist,
    clients: KitClients,
    halt: HaltGuard | None = None,
    sessions: SessionStore | None = None,
) -> StudioNotifier | None:
    """Review and share notices (S-14 no. 5, 6; ADR-0080), or ``None`` while off."""
    if not settings.share_notices_enabled:
        return None
    # The settings validator guarantees these values when the flag is set.
    assert settings.installation_name and settings.prefs_url  # noqa: S101
    assert settings.notify_token_endpoint and settings.notify_client_secret_ref  # noqa: S101
    secret_ref = settings.notify_client_secret_ref
    token = ServiceToken(
        http,
        settings.notify_token_endpoint,
        settings.notify_client_id,
        lambda: secrets.resolve(secret_ref),
        allowlist=allowlist,
    )
    groups = None
    if settings.people_url:
        exchange = TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": settings.people_token_endpoint,
                "client_id": settings.people_client_id,
                "client_secret_ref": settings.people_client_secret_ref,
                "audience": settings.people_audience,
            }
        )
        groups = GroupMembers(
            http,
            settings.people_url,
            exchanger_for(http, exchange, secrets, allowlist=allowlist, clients=clients),
        )
    hint = (
        StudioHint(http, settings.assist_hook_url, settings.assist_hook_secret.get_secret_value())
        if settings.assist_hook_url and settings.assist_hook_secret
        else None
    )

    async def stored_address(sub: str) -> str | None:
        if sessions is None:
            return None
        return await sessions.address_of(settings.tenant_default, sub, datetime.now(UTC))

    return StudioNotifier(
        control_plane=control_plane,
        prefs=PrefsReader(http, settings.prefs_url, token),
        mailer=mailer,
        hint=hint,
        addresses=AddressBook(stored=stored_address),
        halt=halt,
        settings=NotifySettings(
            installation_name=settings.installation_name,
            console_url=settings.public_url,
            me_url=settings.me_url,
            locale=settings.notify_locale,
        ),
        groups=groups,
    )


def task_source_surface(
    settings: Settings,
    http: httpx.AsyncClient,
    claims: ClaimMapping,
    known_groups: Callable[[str, str], Awaitable[Iterable[str]]] | None = None,
) -> TaskSourceSurface | None:
    """The channel ``tasks`` for "Meine Aufgaben" (security 1.4), or ``None`` while it is off."""
    if not settings.task_source_enabled:
        return None
    issuer = settings.task_source_issuer or settings.oidc_issuer
    keys = (
        JwksSource(http, url=settings.task_source_jwks_url)
        if settings.task_source_jwks_url
        else JwksSource(http, discovery=issuer)
    )
    return TaskSourceSurface(
        TaskSourceAuth(
            issuer=issuer,
            audience=settings.task_source_audience,
            callers=settings.task_source_parties,
            keys=keys,
            claims=claims,
            max_lifetime=settings.task_source_max_token_lifetime,
        ),
        rate_per_minute=settings.task_source_rate_per_minute,
        known_groups=known_groups,
        # A step of a workflow run that assigns an entry as a person (ADR-0113).
        runs=TaskSourceAuth(
            issuer=issuer,
            audience=settings.task_source_audience,
            callers=frozenset({RUN_CALLER}),
            keys=keys,
            claims=claims,
            max_lifetime=settings.task_source_max_token_lifetime,
        ),
    )


def me_surface(
    settings: Settings, http: httpx.AsyncClient, claims: ClaimMapping
) -> MeSurface | None:
    """The module API for the personal area (S-23), or ``None`` while it is off."""
    if not settings.me_enabled:
        return None
    issuer = settings.me_issuer or settings.oidc_issuer
    keys = (
        JwksSource(http, url=settings.me_jwks_url)
        if settings.me_jwks_url
        else JwksSource(http, discovery=issuer)
    )
    auth = MeAuth(
        issuer=issuer,
        audience=settings.me_audience,
        parties=settings.me_parties,
        token_keys=keys,
        claims=claims,
    )
    return MeSurface(auth, MeSettings(rate_per_minute=settings.me_rate_per_minute))


def claim_mapping(settings: Settings) -> ClaimMapping:
    """Claim mapping from settings."""
    return ClaimMapping(
        subject=settings.claim_subject,
        groups=settings.claim_groups,
        roles=settings.claim_roles,
        qualification=settings.claim_qualification,
        department=settings.claim_department,
        tenant=settings.claim_tenant,
        person_id=settings.claim_person_id,
        account_type=settings.claim_account_type,
        display_name=settings.claim_display_name,
        locale=settings.claim_locale,
        attributes=settings.claim_attribute_names,
        default_tenant=settings.tenant_default,
        entra_group_overage=settings.entra_group_overage,
        suite=settings.mode == "suite",
    )


def oauth_clients(settings: Settings) -> dict[str, OAuthClient]:
    """Registered clients of the device sign-in (ADR-0021).

    * ``papaia-studio-cli``: public, CLI channel, tokens for the control-plane API.
    * ``papaia-studio-builder``: public, builder channel, tokens for the builder
      MCP server's resource URL. Registered chat clients (ADR-0099) sign in like
      it under their own id; the server reads them per tenant.
    * ``papaia-studio-builder-mcp``: the builder MCP server itself (confidential;
      introspection and token exchange), only when its secret is configured.
    """
    api = settings.oauth_api_audience
    resource = builder_resource(settings)
    clients = {
        CLI_CLIENT_ID: OAuthClient(
            CLI_CLIENT_ID,
            "papaia Studio command line",
            Channel.CLI,
            audience=api,
            resources=frozenset({api}),
        ),
        BUILDER_CLIENT_ID: OAuthClient(
            BUILDER_CLIENT_ID,
            "papaia Studio builder tools",
            Channel.BUILDER,
            audience=resource,
            resources=frozenset({resource}),
        ),
    }
    if settings.builder_mcp_client_secret is not None:
        clients[BUILDER_MCP_CLIENT_ID] = OAuthClient(
            BUILDER_MCP_CLIENT_ID,
            "papaia Studio builder server",
            Channel.BUILDER,
            confidential=True,
            secret_digest=token_digest(settings.builder_mcp_client_secret.get_secret_value()),
            audience=resource,
            resources=frozenset({resource, api}),
        )
    return clients


def builder_resource(settings: Settings) -> str:
    """Address of the builder MCP server, the audience of its tokens (RFC 8707)."""
    return (settings.builder_resource_url or settings.public_url + "/builder/mcp").rstrip("/")


def _internal_tls(settings: Settings, *, client_certificate: bool = True) -> dict[str, Any]:
    """TLS options for control-plane clients.

    ``client_certificate=False`` builds the context for user-proxied
    ``/api/v1`` traffic: it trusts the same CA but never presents the
    gateway's client certificate, which the control plane accepts as proof of
    a gateway-only caller on ``/internal/v1``.
    """
    if not settings.internal_mtls_cert and not settings.internal_mtls_ca:
        return {}
    context = ssl.create_default_context(cafile=settings.internal_mtls_ca)
    if client_certificate and settings.internal_mtls_cert:
        context.load_cert_chain(settings.internal_mtls_cert, settings.internal_mtls_key)
    return {"verify": context}


def model_routes_of(settings: Settings) -> ModelRoutes:
    """Class of each model route, from the platform catalog when one is configured.

    The kit's reader looks at the file at most every 30 s; stand-alone (no
    catalog) Studio's own LLM catalog decides alone.
    """
    return ModelRoutes(
        ServicesReader(settings.platform_catalog) if settings.platform_catalog else None
    )


def console_frame(settings: Settings) -> ConsoleFrame:
    """The console's frame renderer; :class:`ConfigError` without a valid manifest and route table.

    Manifest and route table come from the console build of the same commit (ADR-0084);
    the catalog, if configured, is read by the kit's reader (last valid state).
    """
    try:
        assets = load_manifest(settings.console_manifest)
        routes = load_routes(settings.console_routes)
    except (ManifestError, RoutesError) as exc:
        raise ConfigError(f"start refused: {exc}") from exc
    return ConsoleFrame(
        assets,
        public_url=settings.public_url,
        app_origin=settings.app_origin,
        issuer_origin=issuer_origin(settings.oidc_issuer),
        installation=settings.installation_name or DEFAULT_INSTALLATION,
        catalog=ServicesReader(settings.platform_catalog) if settings.platform_catalog else None,
        routes=routes,
        audit_page=settings.mode != "suite",
    )


async def build_gateway(  # noqa: PLR0915 - composition root
    settings: Settings, *, console: ConsoleFrame | None = None
) -> Gateway:
    """Create every collaborator for production use."""
    console = console or console_frame(settings)
    sealed = SealedBox(settings.session_key_bytes)
    # Every outbound call carries the W3C traceparent of the request (ADR-0069).
    trace = {"request": [inject_trace_headers]}
    # The identity provider is reached on the platform network when the add-on
    # names its internal origin (STU-13: no route off the host).
    links = suite_links(settings)
    http = suite_client(settings, links, event_hooks=trace)
    links.client = http
    cp_http = httpx.AsyncClient(
        base_url=settings.control_plane_url,
        timeout=10.0,
        follow_redirects=False,
        event_hooks=trace,
        **_internal_tls(settings),
    )
    api_http = httpx.AsyncClient(
        base_url=settings.control_plane_url,
        timeout=30.0,
        follow_redirects=False,
        event_hooks=trace,
        **_internal_tls(settings, client_certificate=False),
    )
    # Language-model backends: own CA, client certificate, TLS 1.3 under kritis.
    llm_http = httpx.AsyncClient(
        timeout=settings.connector_timeout,
        follow_redirects=False,
        event_hooks=trace,
        verify=settings.llm_tls.context(strict=settings.security_profile.strict),
    )
    closers: list[Callable[[], Awaitable[None]]] = [
        http.aclose,
        cp_http.aclose,
        api_http.aclose,
        llm_http.aclose,
    ]

    pool = None
    sessions: SessionStore
    ledger: BudgetLedger
    downloads: DownloadStore
    store: AppStore | None = None
    frames: FrameStore
    decisions: DecisionLog
    volume_store: VolumeStore
    oauth_store: OAuthStore
    attachments: AttachmentStore
    offline: OfflineReceipts
    counters: EgressCounters
    revocations: RevocationStore
    audit: AuditRecorder
    audit_outbox: PostgresAuditRecorder | None = None
    if settings.database_url is not None:
        limits = settings.database_limits
        pool = await create_pool(settings.database_url.get_secret_value(), limits=limits)
        closers.append(pool.close)
        await migrate(pool, limits)
        sessions = PostgresSessionStore(pool)
        ledger = PostgresBudgetLedger(pool)
        downloads = PostgresDownloadStore(pool)
        store = AppStore(pool, erasure_role=settings.store_erasure_role)
        await store.grant_erasure_access()
        frames = PostgresFrameStore(pool)
        decisions = PostgresDecisionLog(pool, retention_days=settings.decision_log_retention_days)
        volume_store = PostgresVolumeStore(pool)
        oauth_store = PostgresOAuthStore(pool)
        attachments = PostgresAttachmentStore(pool)
        offline = PostgresOfflineReceipts(pool)
        counters = PostgresEgressCounters(pool)
        storage_ledger: PostgresStorageLedger | None = PostgresStorageLedger(pool)
        revocations = PostgresRevocationStore(pool)
        audit_outbox = PostgresAuditRecorder(pool, _audit_transport(settings))
        audit = audit_outbox
    else:
        _LOG.warning(
            "no database configured: sessions and storage are in memory (development only)"
        )
        sessions = MemorySessionStore()
        ledger = MemoryBudgetLedger()
        downloads = MemoryDownloadStore()
        frames = MemoryFrameStore()
        decisions = MemoryDecisionLog(retention_days=settings.decision_log_retention_days)
        volume_store = MemoryVolumeStore()
        oauth_store = MemoryOAuthStore()
        attachments = MemoryAttachmentStore()
        offline = MemoryOfflineReceipts()
        counters = MemoryEgressCounters()
        storage_ledger = None
        revocations = MemoryRevocationStore()
        _LOG.warning("no database: audit rows are kept in memory and not delivered")
        audit = MemoryAuditRecorder()

    key_store: KeyStore
    if settings.sts_keys_dir:
        key_store = FileKeyStore(Path(settings.sts_keys_dir))
    else:
        _LOG.warning(
            "no STS key directory configured: signing keys live in memory (development only)"
        )
        key_store = MemoryKeyStore()
    keys = KeyRing(
        key_store,
        rotation_period=timedelta(days=settings.sts_rotation_days),
        activation_delay=timedelta(seconds=settings.sts_key_activation_delay),
        retire_after=timedelta(seconds=max(2 * settings.sts_token_ttl, 3600)),
    )
    await first_maintenance(keys, pool)
    tokens = TokenService(
        keys,
        issuer=settings.public_url,
        token_ttl=settings.sts_token_ttl,
        role_denylist=settings.role_denylist_set,
        control_plane_audience=settings.control_plane_audience,
        context_ttl=settings.context_assertion_ttl,
    )

    control_plane = ControlPlaneClient(
        cp_http,
        internal_secret=(
            settings.internal_secret.get_secret_value() if settings.internal_secret else None
        ),
    )
    state = PolicyState(
        control_plane,
        poll_interval=settings.killswitch_poll_interval,
        max_staleness=settings.killswitch_max_staleness,
        release_ttl=settings.release_cache_ttl,
    )

    # SIEM links (syslog over TLS, OTLP): own CA and client certificate (ADR-0068).
    siem_tls = settings.siem_tls.context(strict=settings.security_profile.strict)
    otlp = None
    if settings.otel_exporter_otlp_endpoint:
        otlp_http = httpx.AsyncClient(timeout=10.0, follow_redirects=False, verify=siem_tls)
        closers.append(otlp_http.aclose)
        otlp = OtlpSink(otlp_http, settings.otel_exporter_otlp_endpoint)
    sinks = build_sinks(syslog_target=settings.syslog_target, otlp=otlp, tls=siem_tls)
    event_sink = ControlPlaneEventSink()
    pseudonymizer = Pseudonymizer(settings.pseudonym_key_bytes, settings.pseudonym_key_id)
    access_log = AccessLog(sinks, pseudonymizer)
    security = SecurityEvents(
        [*sinks, event_sink],
        burst_threshold=settings.deny_burst_threshold,
        burst_window=settings.deny_burst_window,
    )

    usage = UsageTracker(pool)
    egress = EgressGate(
        enabled=settings.egress_enabled,
        http=http,
        timeout=settings.egress_timeout,
        flow_enabled=links.flow_starts,
    )
    limiter: RateLimiter
    if settings.redis_url is not None:
        client = redis_client(settings.redis_url.get_secret_value())
        closers.append(client.aclose)
        limiter = RedisRateLimiter(client)
    else:
        limiter = MemoryRateLimiter()

    secrets = SecretResolver(
        secrets_dir=Path(settings.secrets_dir) if settings.secrets_dir else None,
        # The one platform secret a connector may name (B-4EYES); it resolves
        # only for a token endpoint on the allowlist.
        oidc_client_secret=(
            settings.oidc_client_secret.get_secret_value() if settings.oidc_client_secret else None
        ),
    )
    outbound = OutboundHostPolicy(parse_list(settings.outbound_allow_hosts))
    views = ViewExecutor(
        secrets,
        http,
        outbound=outbound,
        file_sources_dir=Path(settings.file_sources_dir) if settings.file_sources_dir else None,
        mssql_ca_file=settings.mssql_ca_file,
        powerbi_base_url=settings.powerbi_base_url,
    )
    oidc = OidcClient(
        http,
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        client_secret=(
            settings.oidc_client_secret.get_secret_value() if settings.oidc_client_secret else None
        ),
        redirect_uri=settings.public_url + "/gw/v1/auth/callback",
        scopes=settings.scopes,
    )

    async def discovered_token_endpoint() -> str:
        return (await oidc.metadata()).token_endpoint

    token_endpoints = TokenEndpointAllowlist(
        parse_list(settings.token_endpoint_allowlist), discovered=discovered_token_endpoint
    )
    mailer = Mailer(
        MailSettings(
            enabled=settings.egress_mail_enabled,
            host=settings.smtp_host,
            port=settings.smtp_port,
            tls="implicit" if settings.smtp_tls == "implicit" else "starttls",
            username=settings.smtp_username,
            password=(
                secrets.resolve(settings.smtp_password_ref) if settings.smtp_password_ref else None
            ),
            sender=settings.smtp_from,
            ca_file=str(settings.smtp_ca_file) if settings.smtp_ca_file else None,
        )
    )
    exchange_cache = TokenExchangeCache()
    llm = LlmProxy(
        llm_http, secrets, ledger, max_tokens=settings.llm_max_tokens, timeout=settings.llm_timeout
    )
    halt = HaltGuard(Path(settings.halt_dir) if settings.halt_dir else None)
    model_routes = model_routes_of(settings)
    rpc = RpcService(
        settings=RpcSettings(
            user_bucket=BucketSpec(
                settings.rate_limit_user_per_second, settings.rate_limit_user_burst
            ),
            app_bucket=BucketSpec(
                settings.rate_limit_app_per_second, settings.rate_limit_app_burst
            ),
            min_group_size=settings.min_group_size,
            connector_timeout=settings.connector_timeout,
            export_max_rows=settings.export_max_rows,
            export_ttl=settings.export_ttl,
            subject_claim=settings.claim_subject,
            ifc=IfcSettings(
                baseline_clearance=DataClass(settings.ifc_baseline_clearance),
                require_frames=settings.ifc_require_frames,
                implicit_frame_ttl=settings.ifc_implicit_frame_ttl,
            ),
            own_hosts=(urlsplit(settings.public_url).hostname or "",),
            public_url=settings.public_url,
            speech=SpeechSettings(
                model=settings.speech_model,
                max_bytes=settings.speech_max_bytes,
                timeout=settings.speech_timeout,
            ),
            documents=DocumentSettings(
                max_tokens=settings.document_max_tokens,
                timeout=settings.document_timeout,
            ),
            files=FileSettings(
                max_bytes=settings.file_max_bytes,
                require_scanner=settings.security_profile.strict,
            ),
        ),
        state=state,
        control_plane=control_plane,
        tokens=tokens,
        sessions=sessions,
        sealed=sealed,
        access_log=access_log,
        security=security,
        rate_limiter=limiter,
        mcp=McpConnectorClient(platform_http_factory=platform_http(settings.internal_mtls_ca)),
        exchange_cache=exchange_cache,
        http=http,
        secrets=secrets,
        views=views,
        llm=llm,
        store=store,
        downloads=downloads,
        usage=usage,
        frames=frames,
        decisions=decisions,
        audit=audit,
        audit_client=settings.oidc_client_id,
        volume=VolumeGuard(
            volume_store,
            VolumeSettings(
                user_daily_rows=settings.volume_user_daily_rows,
                app_daily_rows=settings.volume_app_daily_rows,
                anomaly_factor=settings.volume_anomaly_factor,
                anomaly_min_rows=settings.volume_anomaly_min_rows,
                auto_freeze=settings.volume_auto_freeze,
            ),
        ),
        egress=egress,
        token_endpoints=token_endpoints,
        outbound=outbound,
        attachments=attachments,
        offline=offline,
        mailer=mailer,
        egress_counters=counters,
        flow_steps=FlowSteps(http, links.flow),
        data=links.data,
        # Confirmation tokens are accepted once across replicas (S-04 no. 3).
        confirmations=WriteConfirmations(sealed, revocations),
        halt=halt,
        model_routes=model_routes,
        storage_ledger=storage_ledger,
        scanner=(
            ClamdScanner(
                settings.clamav_url,
                timeout=settings.clamav_timeout,
                tls=settings.clamav_tls.context(strict=settings.security_profile.strict),
            )
            if settings.clamav_url
            else None
        ),
    )

    async def principal_lookup(
        tenant: str, sub: str
    ) -> tuple[bool, frozenset[str], frozenset[str]] | None:
        found = await control_plane.principal_state(tenant, sub)
        if found is None:
            return None
        return found.active, frozenset(found.groups), frozenset(found.roles)

    async def known_groups(tenant: str, sub: str) -> frozenset[str]:
        """Groups of the person's last console sign-in; none when they cannot be read."""
        try:
            found = await principal_lookup(tenant, sub)
        except ControlPlaneError:
            return frozenset()
        return frozenset() if found is None else found[1]

    oauth = OAuthServer(
        oauth_store,
        OAuthSettings(
            issuer=settings.public_url,
            api_audience=settings.oauth_api_audience,
            builder_resource=builder_resource(settings),
            device_code_ttl=settings.oauth_device_code_ttl,
            poll_interval=settings.oauth_poll_interval,
            access_token_ttl=settings.oauth_access_token_ttl,
            refresh_token_ttl=settings.oauth_grant_max_age,
            grant_max_age=settings.oauth_grant_max_age,
            grant_refresh_seconds=settings.grant_refresh_seconds,
            default_tenant=settings.tenant_default,
        ),
        oauth_clients(settings),
        principal_lookup=principal_lookup,
        on_deprovisioned=lambda grant: security.emit(
            "grant_revoked_deprovisioned", tenant=grant.tenant, grants=1
        ),
        platform_tokens=platform_builder_tokens(settings, http, claim_mapping(settings)),
        builder_clients=state.builder_clients,
        registry=state.builder_registry,
    )
    builder = BuilderService(
        llm_http,
        BuilderSettings(
            url=settings.builder_llm_url,
            model=settings.builder_llm_model,
            api_key=(
                settings.builder_llm_api_key.get_secret_value()
                if settings.builder_llm_api_key
                else None
            ),
            max_tokens=settings.builder_llm_max_tokens,
            timeout=settings.builder_llm_timeout,
            alias=settings.builder_llm_alias,
            structured_output=settings.builder_llm_structured_output,
            repair_rounds=settings.builder_repair_rounds,
        ),
        secrets,
        model_routes,
    )
    revocation = RevocationService(
        sessions=sessions,
        oauth=oauth_store,
        exchange_cache=exchange_cache,
        store=revocations,
        control_plane=control_plane,
        security=security,
        policy=state,
        oidc=oidc,
        tenant=settings.tenant_default,
    )
    graph = (
        GraphGroupResolver(http, base_url=settings.graph_base_url)
        if settings.entra_group_overage
        else None
    )
    return Gateway(
        console=console,
        config=GatewayConfig(
            public_url=settings.public_url,
            session_ttl=settings.session_ttl,
            session_idle_timeout=settings.session_idle_timeout,
            rpc_max_body_bytes=settings.rpc_max_body_bytes,
            proxy_max_body_bytes=settings.proxy_max_body_bytes,
            post_logout_redirect_url=settings.oidc_post_logout_redirect_url,
            entra_group_overage=settings.entra_group_overage,
            retention_interval=settings.store_retention_interval,
            usage_report_interval=settings.usage_report_interval,
            step_up_max_age=settings.step_up_max_age,
            api_audience=settings.oauth_api_audience,
            kiosk_acr_values=settings.kiosk_acr_values,
            suite=settings.mode == "suite",
            app_origin=settings.app_origin,
        ),
        revocation=revocation,
        notices=(
            NoticeMailRelay(control_plane, mailer, halt=halt)
            if settings.notice_mail_enabled
            else None
        ),
        halt=halt,
        notice_interval=settings.notice_mail_interval,
        catalog_fetch=(
            CatalogFetcher(control_plane, secrets, outbound=outbound)
            if settings.app_catalog_fetch_enabled
            else None
        ),
        catalog_fetch_interval=settings.app_catalog_fetch_interval,
        share_notices=share_notifier(
            settings,
            http,
            control_plane,
            mailer,
            secrets,
            allowlist=token_endpoints,
            clients=exchange_cache.clients,
            sessions=sessions,
            halt=halt,
        ),
        metrics_token=(
            settings.metrics_token.get_secret_value() if settings.metrics_token else None
        ),
        audit_outbox=audit_outbox,
        overload=OverloadLimits(
            max_in_flight=settings.overload_max_in_flight,
            max_db_waiting=settings.overload_max_db_waiting,
            retry_after_s=settings.overload_retry_after_s,
        ),
        knowledge=KnowledgeHints(http, settings.knowledge_map_url),
        links=links,
        my_tasks=MyTasks(
            http,
            catalog=links.catalog,
            exchange=links.task_exchange,
            on_exchange=links.exchanged,
            admits=links.admits,
            require_https=links.strict,
        ),
        assistant=assistant_surface(settings, http, claim_mapping(settings), revocations),
        data_handover=data_handover(settings, http, claim_mapping(settings)),
        task_source=task_source_surface(settings, http, claim_mapping(settings), known_groups),
        me=me_surface(settings, http, claim_mapping(settings)),
        egress=egress,
        oauth=oauth,
        builder=builder,
        limiter=limiter,
        device_bucket=BucketSpec(
            settings.oauth_device_rate_per_minute / 60, settings.oauth_device_rate_per_minute
        ),
        builder_bucket=BucketSpec(
            settings.builder_rate_per_minute / 60, settings.builder_rate_per_minute
        ),
        event_sink=event_sink,
        sealed=sealed,
        oidc=oidc,
        claims=claim_mapping(settings),
        sessions=sessions,
        keys=keys,
        tokens=tokens,
        state=state,
        control_plane=control_plane,
        control_plane_http=cp_http,
        api_http=api_http,
        usage=usage,
        rpc=rpc,
        downloads=downloads,
        access_log=access_log,
        security=security,
        exchange_cache=exchange_cache,
        views=views,
        graph=graph,
        store=store,
        pool=pool,
        otlp=otlp,
        closers=closers,
    )
