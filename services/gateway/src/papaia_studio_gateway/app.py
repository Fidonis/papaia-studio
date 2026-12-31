"""FastAPI application: routes for login, RPC, downloads, JWKS, health and the API proxy.

Routes (all under the shell's own origin, spec section 3):

=======================================  ===========================================
``GET  /gw/v1/auth/login``               start OIDC login (``?return_to=/a/...``)
``GET  /gw/v1/auth/callback``            OIDC redirect target
``POST /gw/v1/auth/logout``              end the session (CSRF), returns IdP logout URL
``GET  /gw/v1/session``                  who is signed in (display name, locale, UI hints)
``POST /gw/v1/rpc``                      SDK bridge calls (session + CSRF)
``POST /gw/v1/security-events``          shell bridge observations (session + CSRF)
``GET  /gw/v1/exports/{id}``             one-time, session-bound export download
``*    /api/v1/{path}``                  control-plane API with principal assertion
``GET  /api/v1/me/tasks[/summary]``      the same, also for other modules (channel ``tasks``)
``POST /api/v1/apps/.../assignment``     a papaia Flow run assigns an entry (ADR-0113)
``POST /gw/v1/frames``                   start a frame (one mounted app iframe, ADR-0020)
``*    /gw/v1/oauth/...``                 device sign-in for CLI and builder (ADR-0021)
``*    /gw/v1/admin/...``                 decision log, simulator, freezes (ADR-0020)
``POST /gw/v1/builder/...``              server-side builder chat (ADR-0021)
``GET  /.well-known/jwks.json``          public STS keys
``GET  /healthz`` / ``GET /readyz``      liveness / readiness
=======================================  ===========================================

The :class:`Gateway` container holds every collaborator so tests can wire the
application with fakes (in-memory stores, mocked control plane and IdP)
without monkeypatching.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Any, Final, Literal
from urllib.parse import quote, unquote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_core import channels as channel_rules
from papaia_studio_core.channels import BuilderClients
from papaia_studio_core.classes import DataClass
from papaia_studio_core.messages import message as core_message
from papaia_studio_core.metrics import CONTENT_TYPE as METRICS_CONTENT_TYPE
from papaia_studio_core.metrics import HttpMetrics, Registry, metrics_endpoint_allowed
from papaia_studio_core.observability import (
    REQUEST_ID_HEADER,
    RequestIdMiddleware,
    current_request_id,
)
from papaia_studio_core.policy import KillLevel, KillSwitchSet
from papaia_studio_core.serving import drain_state
from papaia_studio_gateway import __version__, securitytxt
from papaia_studio_gateway.app_origin_guard import AppOriginGuard
from papaia_studio_gateway.audit import AccessLog, ControlPlaneEventSink, OtlpSink, SecurityEvents
from papaia_studio_gateway.builder import BuilderService
from papaia_studio_gateway.catalog_fetch import CatalogFetcher
from papaia_studio_gateway.channels import channel_allows, needs_step_up
from papaia_studio_gateway.claims import (
    ClaimMapping,
    ClaimMappingError,
    GraphGroupResolver,
    Identity,
    current_claims,
    has_group_overage,
    map_claims,
    subject_in_token,
)
from papaia_studio_gateway.console_frame import ConsoleFrame
from papaia_studio_gateway.console_help import contact_of
from papaia_studio_gateway.console_nav import REVIEWER
from papaia_studio_gateway.controlplane import ControlPlaneClient, ControlPlaneError
from papaia_studio_gateway.correlation import CorrelationIdMiddleware
from papaia_studio_gateway.crypto import (
    CryptoError,
    SealedBox,
    constant_time_equals,
    new_token,
    token_digest,
)
from papaia_studio_gateway.downloads import DownloadStore
from papaia_studio_gateway.egress import EgressGate
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.file_safety import FILE_KINDS
from papaia_studio_gateway.flow_steps import TASK_ID_PATTERN
from papaia_studio_gateway.halt import POLL_SECONDS as HALT_POLL_SECONDS
from papaia_studio_gateway.halt import REASON as HALT_REASON
from papaia_studio_gateway.halt import UPDATE_REASON, HaltGuard
from papaia_studio_gateway.home_screen import register_home_screen_routes
from papaia_studio_gateway.keys import KeyRing
from papaia_studio_gateway.kiosk import (
    DEVICE_COOKIE,
    KioskRouteRefusedError,
    filter_catalog,
    kiosk_gateway_route_allowed,
    kiosk_info,
    kiosk_route_allowed,
    parse_device_cookie,
)
from papaia_studio_gateway.knowledge import KnowledgeHints
from papaia_studio_gateway.my_tasks import MyTasks
from papaia_studio_gateway.notices import NoticeMailRelay
from papaia_studio_gateway.oauth import Channel, OAuthServer
from papaia_studio_gateway.oidc import OidcClient, OidcError, OidcRefusedError, TokenResponse
from papaia_studio_gateway.overload import OverloadGuard, OverloadLimits, OverloadStats
from papaia_studio_gateway.person_level import PersonLevels
from papaia_studio_gateway.platform_audit import PostgresAuditRecorder
from papaia_studio_gateway.presence import SessionGlances, is_background
from papaia_studio_gateway.ratelimit import BucketSpec, MemoryRateLimiter, RateLimiter
from papaia_studio_gateway.revocation import RevocationService
from papaia_studio_gateway.routes_admin import register_admin_routes
from papaia_studio_gateway.routes_assistant import AssistantSurface, register_assistant_routes
from papaia_studio_gateway.routes_builder import register_builder_routes
from papaia_studio_gateway.routes_console import (
    page_roles,
    person_level,
    register_console_routes,
)
from papaia_studio_gateway.routes_devices import register_device_routes
from papaia_studio_gateway.routes_flow import register_flow_routes
from papaia_studio_gateway.routes_handover import DataHandover, register_handover_routes
from papaia_studio_gateway.routes_me import MeSurface, register_me_routes
from papaia_studio_gateway.routes_models import register_model_routes
from papaia_studio_gateway.routes_oauth import register_oauth_routes
from papaia_studio_gateway.routes_runs import register_run_routes
from papaia_studio_gateway.routes_scim import register_scim_routes
from papaia_studio_gateway.rpc import RpcEnvelope, RpcService, browser_language
from papaia_studio_gateway.sessions import Session, SessionStore, seal_tokens
from papaia_studio_gateway.share_notices import StudioNotifier, is_decision_route
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.storage_budget import STORAGE_REPORT_SECONDS
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.sts import TokenService
from papaia_studio_gateway.suite_links import SuiteLinks
from papaia_studio_gateway.task_source import (
    TaskCaller,
    TaskSourceError,
    TaskSourceSurface,
    app_choices,
    looks_like_jwt,
)
from papaia_studio_gateway.token_exchange import TokenExchangeCache
from papaia_studio_gateway.usage import UsageTracker
from papaia_studio_gateway.views import ViewExecutor
from papaia_studio_gateway.web import (
    CSRF_COOKIE,
    CSRF_HEADER,
    LOGIN_COOKIE,
    SESSION_COOKIE,
    BodyTooLargeError,
    StrictJsonError,
    clear_cookie,
    forget_on_device,
    is_cross_site,
    parse_strict_json,
    read_body,
    safe_return_path,
    set_cookie,
)
from papaia_studio_gateway.write_lock import WriteLock

__all__ = ["Gateway", "GatewayConfig", "create_app"]

_LOG = logging.getLogger("papaia_studio.gateway")
LOGIN_PURPOSE = "login-state"
LOGIN_MAX_AGE = 600
#: Refresh IdP tokens this many seconds before they expire.
_REFRESH_MARGIN = 15
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
#: The sign-in error page has no script and no style; nothing may load.
_LOGIN_FAILED_HEADERS = {
    **_NO_STORE,
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_LOGIN_FAILED_TEXTS = {
    "en": ("Sign-in failed", "Sign-in failed. Please try again.", "Back to start"),
    "de": (
        "Anmeldung fehlgeschlagen",
        "Die Anmeldung ist fehlgeschlagen. Bitte versuchen Sie es erneut.",
        "Zurück zum Start",
    ),
}


def login_failed_page(accept_language: str, *, kiosk: bool) -> str:
    """A minimal localized sign-in error page with a way back (UI-13, third review round).

    It replaces a bare English text answer that left people on a shared
    terminal without a way back. The page is static (no reason, no request
    data), so nothing from the failed sign-in is reflected. On a kiosk the
    link leads to the terminal's start page.
    """
    first = accept_language.split(",", 1)[0].strip().lower()
    lang = "de" if first.startswith("de") else "en"
    title, text, back = _LOGIN_FAILED_TEXTS[lang]
    target = "/kiosk" if kiosk else "/"
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title></head><body><main><h1>{title}</h1><p>{text}</p>"
        f'<p><a href="{target}">{back}</a></p></main></body></html>'
    )


_PROXY_REQUEST_HEADERS = frozenset(
    {"accept", "accept-language", "content-type", "idempotency-key", "if-match", "if-none-match"}
)
#: ``content-security-policy`` passes so that a document the control plane
#: serves (an SVG logo, ADR-0059) keeps its own sandbox policy.
_PROXY_RESPONSE_HEADERS = frozenset(
    {
        "content-type",
        "etag",
        "location",
        "retry-after",
        "content-disposition",
        "link",
        "content-security-policy",
    }
)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_API_PREFIX = "/api/v1/"
#: ``/api/v1/`` routes whose principal assertion carries the IdP-verified
#: mail address and locale (works-council digest, ADR-0056); never others.
_CONTACT_ROUTE_PREFIX = "works-council/"
#: Characters kept verbatim when a decoded path segment is re-encoded for the
#: upstream request (RFC 3986 ``pchar`` minus ``%``); everything else is
#: percent-encoded, so a segment can never introduce ``/`` or dot segments.
_PCHAR_SAFE = "!$&'()*+,;=:@~-._"
_MAX_PROXY_PATH = 2048
_SECURITY_EVENT_MAX_BYTES = 2048


class BridgeSecurityReport(BaseModel):
    """A shell bridge observation (``SecurityEventKind`` of ``@papaia-studio/sdk/bridge``).

    Closed vocabulary and bounded identifiers: the report is attacker
    influenced (an app provokes it), so nothing free-form reaches the logs.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    kind: Literal[
        "foreign_source",
        "foreign_origin",
        "duplicate_handshake",
        "handshake_mismatch",
        "malformed_message",
        "unsupported_protocol",
        "method_not_allowed",
        "payload_too_large",
        "invalid_params",
        "too_many_in_flight",
        "request_rate",
        "duplicate_id",
        "replayed_id",
        "blocked_api",
        "link_blocked",
        "link_opened",
        "frame_navigation",
    ]
    method: Annotated[str, Field(pattern=r"^[a-z]{1,16}\.[A-Za-z]{1,32}$")] | None
    app_slug: Annotated[str, Field(pattern=r"^[a-z0-9-]{3,40}$")]
    version: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
    #: ``blocked_api``: which disabled browser API app code tried (the prelude's
    #: closed vocabulary, ``@papaia-studio/sdk`` ``BLOCKED_APIS``).
    api: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z.-]{0,39}$")] | None = None
    #: Link events: the target host only, never path or query.
    host: Annotated[str, Field(pattern=r"^[a-z0-9.-]{1,253}$")] | None = None


class FrameRequest(BaseModel):
    """Body of ``POST /gw/v1/frames``."""

    model_config = ConfigDict(extra="forbid")

    app_slug: Annotated[str, Field(min_length=1, max_length=64)]
    version: Annotated[str, Field(min_length=1, max_length=64)]
    #: The Flow task the app is opened for (S-18); the frame stays bound to it.
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)] | None = None


@dataclass(frozen=True, slots=True)
class GatewayConfig:
    """Request-path settings of the application."""

    public_url: str
    session_ttl: int
    session_idle_timeout: int
    rpc_max_body_bytes: int
    proxy_max_body_bytes: int
    post_logout_redirect_url: str | None = None
    entra_group_overage: bool = False
    retention_interval: float = 3_600.0
    usage_report_interval: float = 900.0
    #: Maximum age of the last interactive sign-in for publish/approve routes.
    step_up_max_age: int = 900
    #: Audience of bearer tokens accepted on ``/api/v1`` (CLI and builder).
    api_audience: str = "papaia-studio-api"
    #: ``acr_values`` for kiosk sign-ins (``PAPAIA_STUDIO_KIOSK_ACR_VALUES``, S9).
    kiosk_acr_values: str | None = None
    #: Origin of the app host; writes from it are refused (security §4.1 (3)).
    app_origin: str | None = None
    #: Part of the papaia stack (``PAPAIA_STUDIO_MODE=suite``): person filters
    #: on the decision log need the ``auditor`` role (PLT-64-A1).
    suite: bool = False


@dataclass(slots=True)
class Gateway:
    """All collaborators of the running gateway."""

    config: GatewayConfig
    sealed: SealedBox
    oidc: OidcClient
    claims: ClaimMapping
    sessions: SessionStore
    keys: KeyRing
    tokens: TokenService
    state: PolicyState
    control_plane: ControlPlaneClient
    control_plane_http: httpx.AsyncClient
    rpc: RpcService
    downloads: DownloadStore
    access_log: AccessLog
    security: SecurityEvents
    exchange_cache: TokenExchangeCache
    views: ViewExecutor
    graph: GraphGroupResolver | None = None
    store: AppStore | None = None
    pool: AsyncConnectionPool[Any] | None = None
    otlp: OtlpSink | None = None
    egress: EgressGate | None = None
    #: Client for user-proxied ``/api/v1`` traffic. Production wiring always
    #: sets it (no client certificate); tests may fall back to the internal one.
    api_http: httpx.AsyncClient | None = None
    usage: UsageTracker | None = None
    oauth: OAuthServer | None = None
    builder: BuilderService | None = None
    limiter: RateLimiter = field(default_factory=MemoryRateLimiter)
    device_bucket: BucketSpec = field(default_factory=lambda: BucketSpec(rate=10 / 60, burst=10))
    builder_bucket: BucketSpec | None = None
    #: Highest class CLI and builder requests may read (ADR-0008).
    builder_ceiling: DataClass = DataClass.INTERNAL
    #: Forwards security events to the control plane (ADR-0020).
    event_sink: ControlPlaneEventSink | None = None
    #: Back-channel logout and the revocation feed (M6).
    revocation: RevocationService | None = None
    #: Knowledge-map hints for the builder (KM-5).
    knowledge: KnowledgeHints | None = None
    #: "Meine Aufgaben" of every module through the kit collector (PLT-81).
    my_tasks: MyTasks | None = None
    #: Flow and Data as the settings or the platform catalog name them right now
    #: (ADR-0091); ``None`` in tests that need no neighbour.
    links: SuiteLinks | None = None
    #: Levels of the signed-in people as the control plane counts them.
    levels: PersonLevels = field(default_factory=PersonLevels)
    #: Channel ``assistant`` (ADR-0072); ``None`` keeps its routes answering 404.
    assistant: AssistantSurface | None = None
    #: Handover from papaia Data (S-15); ``None`` keeps its routes answering 404.
    data_handover: DataHandover | None = None
    #: Channel ``tasks``: other modules read the person's tasks (security 1.4).
    task_source: TaskSourceSurface | None = None
    #: Module API for the personal area (S-23); ``None`` keeps it answering 404.
    me: MeSurface | None = None
    #: Delivers notices the control plane composed (works-council digest, ADR-0056).
    notices: NoticeMailRelay | None = None
    notice_interval: float = 60.0
    #: Fetches signed app catalogs for the control plane (ADR-0119).
    catalog_fetch: CatalogFetcher | None = None
    catalog_fetch_interval: float = 60.0
    #: Delivers review and share notices (S-14 no. 5, 6; ADR-0080).
    share_notices: StudioNotifier | None = None
    #: Deliveries started right after a review decision (kept until done).
    pending_notices: set[asyncio.Task[Any]] = field(default_factory=set)
    #: Global overload guard (ADR-0067) and its counters.
    overload: OverloadLimits = field(default_factory=OverloadLimits)
    overload_stats: OverloadStats = field(default_factory=OverloadStats)
    #: Bearer token for ``/metrics`` (ADR-0069); without it ``/metrics`` answers 404.
    metrics_token: str | None = None
    #: Outbox of ``papaia.audit/1`` rows with its delivery to papaia-audit (GV-01).
    audit_outbox: PostgresAuditRecorder | None = None
    #: Platform halt (spec S-06 no. 3); the default guard never halts (stand-alone).
    halt: HaltGuard = field(default_factory=HaltGuard)
    #: Console documents in the kit frame (ADR-0084); ``None``: no document routes.
    console: ConsoleFrame | None = None
    start_background: bool = True
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    #: Sessions as the halt question of open pages last read them (ADR-0111).
    glances: SessionGlances = field(default_factory=SessionGlances)
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)
    _refresh_locks: dict[bytes, asyncio.Lock] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.revocation is not None:
            self.revocation.glances = self.glances

    # -------------------------------------------------------------- sessions
    async def identity_from_tokens(
        self, tokens: TokenResponse, id_claims: dict[str, Any]
    ) -> Identity:
        """Map the IdP's claims (ID token over userinfo) to the session identity."""
        userinfo = await self.oidc.userinfo(tokens.access_token)
        if userinfo and userinfo.get("sub") != id_claims["sub"]:
            # A refusal, not an outage: on refresh it ends the session.
            raise OidcRefusedError("userinfo subject mismatch")
        # The mapped subject may be another claim (``oid`` for Entra, S7), so
        # the refresh compares mapped subjects, never raw ``sub`` values.
        merged = {**userinfo, **id_claims}
        extra_groups = None
        if has_group_overage(merged, self.claims.groups):
            if self.claims.entra_group_overage and self.graph is not None:
                extra_groups = await self.graph.groups(tokens.access_token)
            else:
                extra_groups = []
        return map_claims(self.claims, merged, extra_groups=extra_groups)

    def _expired_tokens(self, session: Session) -> TokenResponse | None:
        """The session's IdP tokens when they are due for a refresh, else ``None``."""
        try:
            tokens = session.tokens(self.sealed)
        except (CryptoError, ValueError, KeyError):
            return None
        due = tokens.expires_at is not None and (
            tokens.expires_at - _REFRESH_MARGIN <= self.clock().timestamp()
        )
        return tokens if due and tokens.refresh_token is not None else None

    async def _refresh(self, session: Session) -> Session | None:
        """Refresh expired IdP tokens and re-read the person's claims.

        Groups and roles come from the IdP, so a person removed from a group
        loses what the group granted when the access token expires, not only
        at the next sign-in; tokens for ``token_exchange`` connectors stay
        valid for the whole session. A refused refresh (IdP session ended,
        account disabled or revoked) ends the session. When the IdP cannot be
        reached the session continues with what it has.
        """
        tokens = self._expired_tokens(session)
        if tokens is None or tokens.refresh_token is None:
            return session
        lock = self._refresh_locks.setdefault(session.id_hash, asyncio.Lock())
        async with lock:
            current = await self.sessions.get(session.id_hash)
            if current is None or current.sealed_tokens != session.sealed_tokens:
                return current  # ended, or refreshed by a concurrent request
            try:
                return await self._apply_refresh(current, tokens.refresh_token)
            except OidcRefusedError as exc:
                _LOG.info("session ended by the identity provider", extra={"reason": str(exc)})
                await self.end_session(session.id_hash)
                return None
            except (OidcError, ClaimMappingError, httpx.HTTPError) as exc:
                _LOG.warning("token refresh failed", extra={"error_type": type(exc).__name__})
                return current
            finally:
                self._refresh_locks.pop(session.id_hash, None)

    async def _apply_refresh(self, current: Session, refresh_token: str) -> Session:
        fresh = await self.oidc.refresh(refresh_token)
        if fresh.refresh_token is None:
            fresh = replace(fresh, refresh_token=refresh_token)
        identity: Identity | None
        if fresh.id_token is None:
            # Allowed by OIDC Core 12.2, and what Keycloak does once a token of
            # this session was exchanged. The session keeps its ID token: the
            # sign-out names it to the provider.
            fresh = replace(fresh, id_token=current.tokens(self.sealed).id_token)
            identity = await self._identity_without_id_token(fresh)
        else:
            claims = await self.oidc.verify_id_token(fresh.id_token, nonce=None)
            identity = await self.identity_from_tokens(fresh, claims)
        sealed = seal_tokens(self.sealed, fresh)
        if identity is None:
            _LOG.warning("groups not re-read: neither ID token nor rights in userinfo")
            await self.sessions.update_tokens(current.id_hash, sealed)
            return replace(current, sealed_tokens=sealed)
        if identity.sub != current.identity.sub:
            raise OidcRefusedError("refreshed ID token names another subject")
        await self.sessions.update_identity(current.id_hash, identity, sealed)
        if identity.groups != current.identity.groups:
            # Exchanged downstream tokens carry the old groups.
            self.exchange_cache.forget_session(current.id_hash)
        return replace(current, identity=identity, sealed_tokens=sealed)

    async def _identity_without_id_token(self, tokens: TokenResponse) -> Identity | None:
        """The person's identity of now, read from userinfo; ``None`` when it names no rights."""
        if tokens.id_token is None:
            return None
        userinfo = await self.oidc.userinfo(tokens.access_token)
        if userinfo and userinfo.get("sub") != subject_in_token(tokens.id_token, "sub"):
            raise OidcRefusedError("userinfo subject mismatch")
        claims = current_claims(self.claims, tokens.id_token, userinfo)
        return None if claims is None else map_claims(self.claims, claims)

    def after_review_decision(self, session: Session) -> None:
        """Deliver the decision's notices now, with the deciding person's token.

        Only this request holds a person token for the group lookup
        (RE-98); the background run takes what is left without one.
        """
        if self.share_notices is None:
            return
        token = session.tokens(self.sealed).access_token
        task = asyncio.create_task(
            self.share_notices.run_once(person_token=token, requested_by=session.identity.sub),
            name="papaia-studio-share-notices",
        )
        self.pending_notices.add(task)
        task.add_done_callback(self.pending_notices.discard)

    async def end_session(self, id_hash: bytes) -> None:
        """Delete a session with its frames and exchanged tokens."""
        self.glances.forget(id_hash)
        await self.sessions.delete(id_hash)
        self.glances.forget(id_hash)
        await self.rpc.frames.delete_session(id_hash)
        self.exchange_cache.forget_session(id_hash)

    async def _end_idp_session(self, session: Session) -> None:
        id_token = None
        with contextlib.suppress(CryptoError, ValueError, KeyError):
            id_token = session.tokens(self.sealed).id_token
        if id_token is None:
            return
        try:
            await self.oidc.end_session(id_token)
        except OidcError:
            _LOG.info("identity provider session could not be ended")

    async def kiosk_device(self, request: Request, *, cookie: str | None = None) -> Any:
        """The verified kiosk device of this browser, or ``None`` (S9).

        ``cookie`` replaces the request's device cookie; the callback passes
        the value carried in the sealed login state (UI-01).
        """
        raw = cookie if cookie is not None else request.cookies.get(DEVICE_COOKIE)
        parsed = parse_device_cookie(raw)
        if parsed is None:
            return None
        try:
            return await self.control_plane.verify_kiosk(
                self.claims.default_tenant, device_id=parsed[0], secret=parsed[1]
            )
        except ControlPlaneError:
            # A terminal whose registration cannot be checked must not fall
            # back to a personal sign-in silently; the login answers 503.
            raise

    async def load_session(self, request: Request) -> Session | None:
        """Session of the request's cookie, if valid.

        A request the console made by itself reads it without renewing the
        idle time (:mod:`papaia_studio_gateway.presence`).
        """
        raw = request.cookies.get(SESSION_COOKIE)
        if not raw or len(raw) > 256:  # noqa: PLR2004
            return None
        session = await self.sessions.get(token_digest(raw))
        if session is None:
            return None
        now = self.clock()
        if not session.is_valid(now, timedelta(seconds=self.config.session_idle_timeout)):
            await self.end_session(session.id_hash)
            if session.is_kiosk:
                # The next person at the terminal must not inherit the IdP
                # session either (S9); best effort, the session is gone anyway.
                await self._end_idp_session(session)
            return None
        if session.is_kiosk and not kiosk_gateway_route_allowed(request.url.path):
            # Deny by default: a shared terminal reaches only the gateway routes that
            # run the device's apps. A 403, not a 401: the terminal stays signed in.
            self.security.emit("kiosk_route_refused", tenant=session.identity.tenant)
            raise KioskRouteRefusedError
        refreshed = await self._refresh(session)
        if refreshed is None:
            return None
        if is_background(request):
            return refreshed
        return await self.sessions.touch(refreshed, now)

    async def glance_session(self, request: Request) -> Session | None:
        """Like :meth:`load_session`, for the halt question only: mostly from memory."""
        raw = request.cookies.get(SESSION_COOKIE)
        if not raw or len(raw) > 256:  # noqa: PLR2004
            return None
        now = self.clock()
        known = self.glances.get(token_digest(raw), now)
        if (
            known is not None
            and known.is_valid(now, timedelta(seconds=self.config.session_idle_timeout))
            and (is_background(request) or not known.touch_due(now))
        ):
            return known
        # Unknown, due for a renewal, or idle by what is remembered: the database decides.
        epoch = self.glances.epoch
        session = await self.load_session(request)
        if session is not None:
            self.glances.put(session, now, epoch=epoch)
        return session

    def csrf_ok(self, request: Request, session: Session) -> bool:
        """Double-submit check bound to the session."""
        header = request.headers.get(CSRF_HEADER, "")
        cookie = request.cookies.get(CSRF_COOKIE, "")
        if not header or not cookie or not constant_time_equals(header, cookie):
            return False
        return constant_time_equals(token_digest(header).hex(), session.csrf_hash.hex())

    def step_up_fresh(self, session: Session) -> bool:
        """Whether the last interactive sign-in is recent enough for publishing."""
        signed_in = session.auth_time or session.created_at
        age = (self.clock() - signed_in).total_seconds()
        return age <= self.config.step_up_max_age

    def step_up_problem(self) -> JSONResponse:
        """``401`` asking the shell to send the person through a fresh sign-in."""
        return JSONResponse(
            {
                "type": "about:blank",
                "title": "Recent sign-in required",
                "status": 401,
                "code": "step_up_required",
                "message_key": "gateway.step_up_required",
                "step_up_url": "/gw/v1/auth/login?step_up=1",
                "max_age": self.config.step_up_max_age,
            },
            status_code=401,
            media_type="application/problem+json",
            headers={
                **_NO_STORE,
                "WWW-Authenticate": 'Bearer error="insufficient_user_authentication"',
            },
        )

    def write_refusal(
        self, request: Request, session: Session, *, step_up: bool = True
    ) -> JSONResponse | None:
        """CSRF, same-site and (optionally) step-up checks for state-changing routes."""
        if is_cross_site(request, self.config.public_url) or not self.csrf_ok(request, session):
            self.security.emit(
                "csrf_failure", tenant=session.identity.tenant, path=request.url.path[:80]
            )
            return _problem(403, "Forbidden")
        if step_up and not self.step_up_fresh(session):
            return self.step_up_problem()
        return None

    # ----------------------------------------------------------- kill switch
    async def on_killswitch_change(self, old: KillSwitchSet, new: KillSwitchSet) -> None:
        """Revoke app contexts touched by newly active switches (spec section 6.5)."""
        added = new.switches - old.switches
        for switch in added:
            self.security.emit(
                "killswitch_applied",
                tenant=switch.tenant,
                level=switch.level.value,
                target=switch.target,
            )
            if switch.level is KillLevel.APP:
                self.state.forget_app(switch.target)
        if added:
            # Exchanged downstream tokens are dropped wholesale: a few
            # re-exchanges are cheap, a token outliving a kill is not.
            self.exchange_cache.clear()

    # ------------------------------------------------------------ lifecycle
    async def _periodic(
        self, interval: float, action: Callable[[], Awaitable[Any]], name: str
    ) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await action()
            except Exception:
                _LOG.exception("background task failed", extra={"task": name})

    def file_safety(self) -> dict[str, Any]:
        """How picked files are handled, for the app's security sheet (ADR-0117)."""
        files = self.rpc.settings.files
        scanner = self.rpc.scanner
        return {
            "max_bytes": files.max_bytes,
            "kinds": list(FILE_KINDS),
            "scanner": None if scanner is None else scanner.name,
            "scanner_required": files.require_scanner,
        }

    async def storage_usage(self, tenant: str) -> list[dict[str, Any]]:
        """Rows and attachment bytes per app of ``tenant`` (ADR-0118)."""
        rows = {} if self.store is None else await self.store.row_usage(tenant)
        attachments = self.rpc.attachments
        files = {} if attachments is None else await attachments.usage_by_app(tenant)
        found = []
        for app_id in sorted(set(rows) | set(files)):
            found.append(
                {
                    "app_id": app_id,
                    "store_rows": rows.get(app_id, 0),
                    "file_bytes": files.get(app_id, 0),
                }
            )
        return found

    async def report_storage_usage(self) -> None:
        """Tell the control plane what each app keeps, for the quotas page."""
        for tenant in self.state.tenants():
            apps = await self.storage_usage(tenant)
            if not apps:
                continue
            try:
                await self.control_plane.report_storage_usage(tenant, apps)
            except ControlPlaneError:
                _LOG.warning("storage usage report failed")
                return

    async def report_changed_storage(self) -> None:
        """Report only the apps that stored or deleted something since the last report.

        Counts their own tables and files, not every app of the organisation;
        apps whose report fails are kept for the next one.
        """
        changed = self.rpc.storage.take_changed()
        by_tenant: dict[str, list[str]] = {}
        for tenant, app_id in sorted(changed):
            by_tenant.setdefault(tenant, []).append(app_id)
        attachments = self.rpc.attachments
        for tenant, app_ids in by_tenant.items():
            apps = []
            for app_id in app_ids:
                rows = 0 if self.store is None else await self.store.row_count(tenant, app_id)
                files = 0 if attachments is None else await attachments.usage(tenant, app_id)
                apps.append({"app_id": app_id, "store_rows": rows, "file_bytes": files})
            try:
                await self.control_plane.report_storage_usage(tenant, apps)
            except ControlPlaneError:
                _LOG.warning("storage usage report failed")
                self.rpc.storage.changed_again(changed)
                return

    async def report_file_safety(self) -> None:
        """Tell the control plane, for every tenant this gateway serves."""
        report = self.file_safety()
        for tenant in self.state.tenants():
            try:
                await self.control_plane.report_file_safety(tenant, report)
            except ControlPlaneError:
                _LOG.warning("file safety report failed")
                return

    @asynccontextmanager
    async def lifespan(self, _: FastAPI) -> AsyncIterator[None]:  # noqa: PLR0912, PLR0915 - job table
        """Start pollers and housekeeping; stop and close everything on shutdown."""
        tasks: list[asyncio.Task[None]] = []
        if self.start_background:
            self.state.add_listener(self.on_killswitch_change)
            if self.revocation is not None:
                self.state.set_revocation_listener(self.revocation.apply_feed)
            self.state.start()
            if self.otlp is not None:
                self.otlp.start()

            async def keys() -> None:
                await asyncio.to_thread(self.keys.maintain)

            async def flush_log() -> None:
                self.access_log.flush()

            async def purge() -> None:
                now = self.clock()
                await self.sessions.purge_expired(now)
                await self.downloads.purge(now)
                await self.rpc.frames.purge(now)
                await self.rpc.decisions.purge(now)
                await self.rpc.volume.store.purge(now.date())
                if self.oauth is not None:
                    await self.oauth.store.purge(now)
                if self.rpc.attachments is not None:
                    await self.rpc.attachments.purge(now)
                if self.rpc.offline is not None:
                    await self.rpc.offline.purge(now)
                if self.revocation is not None:
                    await self.revocation.store.purge(now)

            jobs: list[tuple[float, Callable[[], Awaitable[Any]], str]] = [
                (300.0, keys, "key-rotation"),
                (10.0, flush_log, "access-log-flush"),
                (300.0, purge, "purge"),
            ]
            if self.event_sink is not None:
                sink = self.event_sink

                async def forward_events() -> None:
                    await sink.flush(self.control_plane.report_security_events)

                jobs.append((15.0, forward_events, "security-events"))
            if self.usage is not None:
                usage = self.usage

                async def report_usage() -> None:
                    await usage.report(self.control_plane)
                    await self.report_file_safety()
                    await self.report_storage_usage()

                jobs.append((self.config.usage_report_interval, report_usage, "usage-report"))

                async def report_changed_storage() -> None:
                    # Within a minute of a write, not only with the next usage report.
                    await self.report_changed_storage()

                jobs.append((STORAGE_REPORT_SECONDS, report_changed_storage, "storage-report"))
            if self.store is not None:
                jobs.append(
                    (self.config.retention_interval, self.store.enforce_retention, "retention")
                )
            if self.notices is not None:
                jobs.append((self.notice_interval, self.notices.run_once, "notice-mail"))
            if self.catalog_fetch is not None:
                jobs.append(
                    (self.catalog_fetch_interval, self.catalog_fetch.run_once, "catalog-fetch")
                )
            if self.halt.enabled:
                jobs.append((HALT_POLL_SECONDS, self.halt.poll, "platform-halt"))
            if self.share_notices is not None:
                jobs.append((self.notice_interval, self.share_notices.run_once, "share-notices"))
            tasks = [
                asyncio.create_task(self._periodic(i, a, n), name=f"papaia-studio-{n}")
                for i, a, n in jobs
            ]
            if self.audit_outbox is not None and self.audit_outbox.delivers:
                tasks.append(
                    asyncio.create_task(
                        self.audit_outbox.run(asyncio.Event()), name="papaia-studio-audit-delivery"
                    )
                )
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await self.state.stop()
            if self.usage is not None and self.start_background:
                try:
                    await self.usage.report(self.control_plane)
                except Exception:
                    _LOG.warning("final usage report failed")
            self.access_log.flush(force=True)
            if self.otlp is not None:
                await self.otlp.stop()
            await self.views.close()
            for closer in reversed(self.closers):
                await closer()


def _kiosk_answer(relative: str, content: bytes, allowed: frozenset[str]) -> bytes | None:
    """Limit a control-plane answer to the kiosk device's apps (S9).

    The catalog keeps only allowed apps; a launch descriptor of another app is
    refused (``None``). Without an allowlist the device may open every app the
    person may open.
    """
    if not allowed:
        return content
    path = relative.strip("/")
    if path not in {"apps/catalog"} and not path.endswith("/launch"):
        return content
    try:
        document = json.loads(content)
    except ValueError:
        return None
    if path == "apps/catalog":
        return json.dumps(filter_catalog(document, allowed)).encode("utf-8")
    app_id = document.get("app_id") if isinstance(document, dict) else None
    return content if str(app_id) in allowed else None


@lru_cache(maxsize=32)
def _halt_answer(*, halted: bool, updating: bool, stopped: bool | str | None) -> bytes:
    """The answer to the halt question; it has a dozen forms and is asked all the time."""
    answer: dict[str, object] = {
        "active": halted,
        "message_key": f"gateway.{HALT_REASON}",
        "update": updating,
        "update_message_key": f"gateway.{UPDATE_REASON}",
    }
    if stopped != _NO_APP:
        answer["app_stopped"] = stopped
    return json.dumps(answer, separators=(",", ":")).encode("ascii")


def _is_local_path(value: str) -> bool:
    """True for same-origin paths; ``//host`` and ``/\\host`` are other origins."""
    return value.startswith("/") and not value.startswith(("//", "/\\"))


def upstream_api_path(path: str) -> str | None:
    """Upstream path for a proxied ``/api/v1/{path}`` request, or ``None`` to refuse.

    ``path`` is the *decoded* route parameter, so ``%2e%2e`` and ``%2F``
    already appear as ``..`` and ``/`` here. Dot segments, empty segments,
    backslashes, control characters and a literal ``%`` (double encoding) are
    refused: the HTTP client would otherwise normalise ``..`` and the request
    would leave ``/api/v1`` (for example towards the gateway-only
    ``/internal/v1`` routes). Each segment is re-encoded before it is joined,
    so nothing in it can act as a separator upstream.
    """
    if not path or len(path) > _MAX_PROXY_PATH:
        return None
    segments = path.split("/")
    for segment in segments:
        if segment in {"", ".", ".."} or "%" in segment or "\\" in segment:
            return None
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in segment):  # noqa: PLR2004
            return None
    return _API_PREFIX + "/".join(quote(segment, safe=_PCHAR_SAFE) for segment in segments)


def _bearer(request: Request) -> str | None:
    """Bearer token of a CLI or builder request (never combined with a cookie session)."""
    header = request.headers.get("authorization", "")
    if header[:7].lower() != "bearer ":
        return None
    token = header[7:].strip()
    return token if 0 < len(token) <= 256 else None  # noqa: PLR2004


def _person_token(request: Request) -> str | None:
    """A JWT bearer (the person's exchanged token of the channel ``tasks``), or ``None``."""
    header = request.headers.get("authorization", "")
    if header[:7].lower() != "bearer ":
        return None
    token = header[7:].strip()
    return token if looks_like_jwt(token) else None


def _problem(status: int, title: str) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status},
        status_code=status,
        media_type="application/problem+json",
        headers=_NO_STORE,
    )


def _builder_clients_problem(state: BuilderClients, locale: str | None) -> JSONResponse:
    off = state is not BuilderClients.UNKNOWN
    status = 403 if off else 503
    return JSONResponse(
        {
            "type": "about:blank",
            "title": "Forbidden" if off else "Service unavailable",
            "status": status,
            "code": f"builder_clients_{state.value}",
            "message_key": state.message_key,
            "detail": core_message(state.message_key, locale),
        },
        status_code=status,
        media_type="application/problem+json",
        headers=_NO_STORE,
    )


def person_tag(log: AccessLog, tenant: str, sub: str) -> str:
    """Keyed hash of a person for the shell's offline queue (C2).

    Keyed with the pseudonym key but over another input than the access-log
    pseudonym, so a value found in a browser profile cannot be matched
    against access logs without the key.
    """
    digest = log.argument_hash({"purpose": "offline-queue", "tenant": tenant, "sub": sub})
    return (digest or "")[:32]


def _error_response(error: RpcError) -> JSONResponse:
    headers = dict(_NO_STORE)
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(error.envelope(), status_code=error.http_status, headers=headers)


#: No app was named in the halt question (``None`` means "not known").
_NO_APP: Final = "no-app"
#: Longest id an open app may name.
_MAX_ID: Final = 128

#: The gateway's name on the add-on's own networks.
SERVICE_NAME = "papaia-studio-gateway"

#: ``ty_channel`` of a task-route call by another module.
TASK_CHANNEL = "tasks"


def signed_caller(caller: str | None) -> str | None:
    """The caller for ``ty_caller``: a module of the caller table, else ``None``.

    A client only the operator's allow list names (``TASK_SOURCE_CALLERS``) is
    verified as well; without a name it reads the task routes and nothing else.
    """
    return caller if caller in channel_rules.CALLER_RULES else None


def task_route_allowed(method: str, path: str, query: str, *, caller: str | None) -> bool:
    """Whether ``caller`` of the channel ``tasks`` may send this request to ``/api/v1/<path>``."""
    return channel_rules.channel_allows(
        TASK_CHANNEL, method, path, caller=caller
    ) and channel_rules.caller_query_allowed(TASK_CHANNEL, path, query)


async def _task_caller(
    gateway: Gateway, surface: TaskSourceSurface, bearer: str
) -> TaskCaller | Response:
    """The verified caller of a task route, or the refusal to send."""
    try:
        caller = await surface.auth.authenticate(bearer)
    except TaskSourceError as exc:
        gateway.security.emit("task_source_refused", code=exc.code)
        title = {401: "Unauthorized", 403: "Forbidden"}.get(exc.status, "Service unavailable")
        response = _problem(exc.status, title)
        if exc.status == 401:  # noqa: PLR2004
            response.headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
        return response
    identity = caller.identity
    rate = surface.rate_per_minute
    pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
    taken = await gateway.limiter.take(
        f"tasks:{identity.tenant}:{pseudonym}", BucketSpec(rate=rate / 60, burst=rate)
    )
    if not taken.allowed:
        response = _problem(429, "Too many requests")
        response.headers["Retry-After"] = str(taken.retry_after)
        return response
    return caller


def create_app(gateway: Gateway) -> FastAPI:  # noqa: PLR0915 - route table
    """Build the FastAPI application around ``gateway``."""
    app = FastAPI(
        title="papaia Studio gateway",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/gw/v1/openapi.json",
        lifespan=gateway.lifespan,
    )
    app.state.gateway = gateway

    async def _kiosk_refused(_request: Request, _exc: Exception) -> JSONResponse:
        # The protocol envelope with 403, as the routes' own kiosk refusals answered.
        error = RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        return JSONResponse(error.envelope(), status_code=403, headers=dict(_NO_STORE))

    app.add_exception_handler(KioskRouteRefusedError, _kiosk_refused)
    # Innermost: a write from an app origin is refused as such, also during an
    # update, and the answer carries request and correlation id (ADR-0100).
    app.add_middleware(WriteLock, halt=gateway.halt)
    # Writes from an app origin never reach a route (security §4.1 (3)).
    # Added before the request id so it runs inside it: the 403 and the
    # event carry the gateway's request id.
    app.add_middleware(
        AppOriginGuard,
        app_origin=gateway.config.app_origin,
        security=gateway.security,
        tenant=gateway.claims.default_tenant,
    )
    # The gateway is the edge: it always issues its own request id and
    # forwards it to the control plane and connectors (OPS-05).
    app.add_middleware(RequestIdMiddleware, trust_incoming=False)
    # The correlation id follows the kit's rule: a valid one from the caller is
    # kept, anything else replaced (STU-05, PLT-19). It reaches every connector.
    app.add_middleware(CorrelationIdMiddleware)
    # Outermost: shed before anything else runs (ADR-0067).
    pool = gateway.pool
    app.add_middleware(
        OverloadGuard,
        limits=gateway.overload,
        stats=gateway.overload_stats,
        db_waiting=(
            (lambda: int(pool.get_stats().get("requests_waiting", 0))) if pool is not None else None
        ),
    )
    # Outside the guard: shed requests are counted too (ADR-0069).
    registry = Registry()
    stats = gateway.overload_stats
    registry.gauge(
        "papaia_studio_overload_in_flight", "Requests in flight on this replica.",
        lambda: float(stats.in_flight),
    )  # fmt: skip
    registry.gauge(
        "papaia_studio_overload_shed_total",
        "Requests answered 429 by the overload guard, by reason.",
        lambda: {(reason,): float(count) for reason, count in stats.shed.items()},
        ("reason",),
        monotonic=True,
    )
    if pool is not None:
        registry.gauge(
            "papaia_studio_db_pool_waiting",
            "Requests waiting for a pooled database connection.",
            lambda: float(pool.get_stats().get("requests_waiting", 0)),
        )
    speech_requests = registry.counter(
        "papaia_studio_speech_requests_total",
        "Recordings sent for recognition, by outcome (recognised, refused, failed).",
        ("outcome",),
    )
    app.state.metrics = registry
    app.add_middleware(HttpMetrics, registry=registry)
    config = gateway.config

    # ----------------------------------------------------------------- auth
    @app.get("/gw/v1/auth/login", include_in_schema=True)
    async def login(
        request: Request, return_to: str | None = None, step_up: str | None = None
    ) -> Response:
        try:
            device = await gateway.kiosk_device(request)
        except ControlPlaneError:
            return PlainTextResponse("Sign-in is currently unavailable.", 503, headers=_NO_STORE)
        try:
            # On a kiosk every sign-in is interactive (S9): the next person
            # never continues in the previous person's IdP session.
            auth = await gateway.oidc.authorization_request(
                step_up=step_up == "1" or device is not None,
                acr_values=config.kiosk_acr_values if device is not None else None,
            )
        except OidcError as exc:
            _LOG.warning("login could not start", extra={"error": str(exc)})
            return PlainTextResponse("Sign-in is currently unavailable.", 503, headers=_NO_STORE)
        state = gateway.sealed.seal_json(
            {
                "state": auth.state,
                "nonce": auth.nonce,
                "verifier": auth.verifier,
                "return_to": safe_return_path(return_to),
                "iat": int(gateway.clock().timestamp()),
                "kiosk": device is not None,
                # The device cookie is SameSite=Strict, so the browser does
                # not send it on the IdP's redirect back to the callback, a
                # cross-site navigation (UI-01, third review round). Its
                # value travels in the sealed (encrypted, purpose-bound)
                # login state instead and is verified again at the callback.
                "device": request.cookies.get(DEVICE_COOKIE) if device is not None else None,
            },
            purpose=LOGIN_PURPOSE,
        )
        response = RedirectResponse(auth.url, status_code=302, headers=_NO_STORE)
        set_cookie(response, LOGIN_COOKIE, state, max_age=LOGIN_MAX_AGE)
        return response

    def login_failed(reason: str, request: Request, *, kiosk: bool = False) -> Response:
        gateway.security.emit("login_failure", reason=reason)
        response = HTMLResponse(
            login_failed_page(request.headers.get("accept-language", ""), kiosk=kiosk),
            status_code=400,
            headers=_LOGIN_FAILED_HEADERS,
        )
        clear_cookie(response, LOGIN_COOKIE)
        return response

    @app.get("/gw/v1/auth/callback")
    async def callback(request: Request) -> Response:  # noqa: PLR0911, PLR0912 - one exit per failure
        params = request.query_params
        sealed_state = request.cookies.get(LOGIN_COOKIE)
        if params.get("error") or not sealed_state:
            reason = "provider_error" if params.get("error") else "no_login_state"
            return login_failed(reason, request)
        try:
            saved = gateway.sealed.open_json(sealed_state, purpose=LOGIN_PURPOSE)
        except CryptoError:
            return login_failed("login_state_invalid", request)
        now = gateway.clock()
        if (
            not isinstance(saved, dict)
            or not constant_time_equals(str(saved.get("state", "")), params.get("state", ""))
            or now.timestamp() - int(saved.get("iat", 0)) > LOGIN_MAX_AGE
        ):
            return login_failed("state_mismatch", request)
        code = params.get("code")
        if not code:
            return login_failed("no_code", request)
        try:
            tokens = await gateway.oidc.exchange_code(code, str(saved["verifier"]))
            if tokens.id_token is None:
                return login_failed("no_id_token", request)
            claims = await gateway.oidc.verify_id_token(tokens.id_token, nonce=str(saved["nonce"]))
            userinfo = await gateway.oidc.userinfo(tokens.access_token)
            if userinfo and userinfo.get("sub") != claims["sub"]:
                return login_failed("userinfo_subject_mismatch", request)
            merged = {**userinfo, **claims}
            extra_groups = None
            if has_group_overage(merged, gateway.claims.groups):
                if gateway.claims.entra_group_overage and gateway.graph is not None:
                    extra_groups = await gateway.graph.groups(tokens.access_token)
                else:
                    extra_groups = []
            identity = map_claims(gateway.claims, merged, extra_groups=extra_groups)
        except (OidcError, ClaimMappingError, httpx.HTTPError) as exc:
            _LOG.warning("login failed", extra={"error_type": type(exc).__name__})
            return login_failed(type(exc).__name__, request)

        kiosk = None
        if saved.get("kiosk"):
            # Re-verified at the callback: a device revoked during the sign-in
            # gets no session.
            carried = saved.get("device")
            try:
                device = await gateway.kiosk_device(
                    request, cookie=carried if isinstance(carried, str) else ""
                )
            except ControlPlaneError:
                return login_failed("kiosk_unverifiable", request, kiosk=True)
            if device is None:
                return login_failed("kiosk_device_unknown", request, kiosk=True)
            kiosk = kiosk_info(device)
        session_id, csrf = new_token(), new_token()
        # auth_time of the ID token: when the person last proved presence at
        # the IdP (a silent SSO login keeps the old value). Step-up checks
        # compare against it; the value is capped at "now".
        auth_time = now
        raw_auth_time = claims.get("auth_time")
        if isinstance(raw_auth_time, int | float) and not isinstance(raw_auth_time, bool):
            auth_time = min(now, datetime.fromtimestamp(raw_auth_time, UTC))
        lifetime = config.session_ttl
        if kiosk is not None:
            lifetime = min(lifetime, kiosk.max_session_minutes * 60)
        raw_sid = claims.get("sid")
        session = Session(
            id_hash=token_digest(session_id),
            identity=identity,
            sealed_tokens=seal_tokens(gateway.sealed, tokens),
            csrf_hash=token_digest(csrf),
            created_at=now,
            last_seen=now,
            expires_at=now + timedelta(seconds=lifetime),
            auth_time=auth_time,
            idp_sid=raw_sid if isinstance(raw_sid, str) and 0 < len(raw_sid) <= 255 else None,  # noqa: PLR2004
            kind="kiosk" if kiosk is not None else "personal",
            kiosk=kiosk,
        )
        await gateway.sessions.create(session)
        response = RedirectResponse(str(saved.get("return_to", "/")), 302, headers=_NO_STORE)
        set_cookie(response, SESSION_COOKIE, session_id, max_age=lifetime)
        set_cookie(
            response,
            CSRF_COOKIE,
            csrf,
            max_age=lifetime,
            http_only=False,
            same_site="strict",
        )
        clear_cookie(response, LOGIN_COOKIE)
        return response

    @app.post("/gw/v1/auth/logout")
    async def logout(request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            response: Response = JSONResponse({"logout_url": None}, headers=_NO_STORE)
        else:
            if not gateway.csrf_ok(request, session):
                gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="logout")
                return _error_response(RpcError.gateway(ErrorCode.CSRF_FAILED))
            id_token = None
            with contextlib.suppress(CryptoError, ValueError, KeyError):
                id_token = session.tokens(gateway.sealed).id_token
            await gateway.end_session(session.id_hash)
            url = None
            with contextlib.suppress(OidcError):
                url = await gateway.oidc.logout_url(
                    id_token=id_token, post_logout_redirect=config.post_logout_redirect_url
                )
            response = JSONResponse({"logout_url": url}, headers=_NO_STORE)
        clear_cookie(response, SESSION_COOKIE)
        clear_cookie(response, CSRF_COOKIE, http_only=False)
        forget_on_device(response)
        return response

    @app.get("/gw/v1/halt")
    async def platform_halt(request: Request) -> Response:
        """Whether halt or update is on, for the fixed notice on every page.

        Only the flags: reason and author of the halt and everything about the
        update stay in the platform's files. An open app names itself (``app_id``,
        ``app_slug``, ``version``) and also learns whether it was stopped
        (``app_stopped``, ``null`` while the gateway does not know), so its page
        needs no request of its own.
        """
        session = await gateway.glance_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        asked = request.query_params
        stopped: bool | str | None = _NO_APP
        if "app_id" in asked:
            app_id, slug, version = (asked.get(k, "") for k in ("app_id", "app_slug", "version"))
            stopped = (
                None
                if max(len(app_id), len(slug), len(version)) > _MAX_ID
                else await gateway.rpc.app_stopped(
                    session, app_id=app_id, slug=slug, release_id=version
                )
            )
        return Response(
            _halt_answer(
                halted=gateway.halt.halted(), updating=gateway.halt.updating(), stopped=stopped
            ),
            media_type="application/json",
            headers=_NO_STORE,
        )

    @app.get("/gw/v1/session")
    async def session_info(request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            return JSONResponse({"authenticated": False}, status_code=401, headers=_NO_STORE)
        identity = session.identity
        return JSONResponse(
            {
                "authenticated": True,
                "display_name": identity.display_name,
                "locale": identity.locale or None,
                "expires_at": session.expires_at.isoformat(),
                # UI hints for the console (navigation, "build" buttons). The
                # server enforces every right on every call; these values only
                # decide what the console offers. ``qualification`` is the level
                # the control plane counts: the token's, the base level of the
                # preset and training in Studio.
                "user": {
                    "display_name": identity.display_name,
                    "locale": identity.locale or None,
                    "roles": sorted(identity.roles),
                    "qualification": await person_level(gateway, session),
                    # Reviews may wait for the person without a review role.
                    "reviewer": REVIEWER in await page_roles(gateway, session),
                    "department": identity.attributes.get("department"),
                },
                # Offline queue (C2): entries in the browser are tagged with
                # this keyed hash, so a queue can be matched to the signed-in
                # person without the subject id ever reaching browser storage.
                "person_tag": person_tag(gateway.access_log, identity.tenant, identity.sub),
                # The installation's contact point (PLT-82) for sentences such
                # as "Ansprechstelle: {contact}." (S-26); ``None`` without a
                # usable one. Plain text: the console never renders it as markup.
                "contact": contact_of(
                    gateway.console.current_catalog() if gateway.console is not None else None
                ),
                # Whether speech recognition is set up (ADR-0090): the shell hides
                # the microphone otherwise and keeps the text field.
                "speech": gateway.rpc.speech_available,
                # Kiosk terminal (S9): the console shows "switch person" and
                # the idle countdown; the server enforces both regardless.
                "kiosk": (
                    None
                    if session.kiosk is None
                    else {
                        "device_name": session.kiosk.device_name,
                        "idle_seconds": session.kiosk.idle_seconds,
                        "max_session_minutes": session.kiosk.max_session_minutes,
                        # How many apps the device is limited to (0: none, every
                        # app of the person), so an empty start page can say why.
                        "assigned_apps": len(session.kiosk.allowed_app_ids),
                    }
                ),
            },
            headers=_NO_STORE,
        )

    @app.post("/gw/v1/security-events")
    async def security_event(request: Request) -> Response:
        """Record a bridge observation reported by the shell (spec section 7).

        The shell bridge sees attacks the gateway cannot (forged handshakes,
        malformed port messages). Reports carry a closed set of kinds and no
        payloads; the user is logged as a pseudonym only.
        """
        try:
            body = await read_body(request, _SECURITY_EVENT_MAX_BYTES)
        except BodyTooLargeError:
            return _error_response(RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE))
        session = await gateway.load_session(request)
        if session is None:
            return _error_response(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="security")
            return _error_response(RpcError.gateway(ErrorCode.CSRF_FAILED))
        try:
            report = BridgeSecurityReport.model_validate(parse_strict_json(body))
        except (StrictJsonError, ValueError):
            return _error_response(RpcError.gateway(ErrorCode.INVALID_PARAMS, "security event"))
        identity = session.identity
        gateway.security.emit(
            "bridge_" + report.kind,
            tenant=identity.tenant,
            user=gateway.access_log.pseudonym(identity.tenant, identity.sub),
            app_slug=report.app_slug,
            version=report.version,
            method=report.method,
            api=report.api,
            host=report.host,
        )
        return Response(status_code=204, headers=_NO_STORE)

    # ------------------------------------------------------------------ rpc
    @app.post("/gw/v1/rpc")
    async def rpc(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        try:
            body = await read_body(request, config.rpc_max_body_bytes)
        except BodyTooLargeError:
            return _error_response(RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE))
        session = await gateway.load_session(request)
        if session is None:
            return _error_response(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="rpc")
            return _error_response(RpcError.gateway(ErrorCode.CSRF_FAILED))
        if not request.headers.get("content-type", "").startswith("application/json"):
            return _error_response(RpcError.gateway(ErrorCode.INVALID_PARAMS, "content type"))
        try:
            envelope = RpcEnvelope.model_validate(parse_strict_json(body))
        except (StrictJsonError, ValueError):
            return _error_response(RpcError.gateway(ErrorCode.INVALID_PARAMS, "envelope"))
        try:
            result = await gateway.rpc.handle(
                session, envelope, language=browser_language(request.headers.get("accept-language"))
            )
        except RpcError as exc:
            return _error_response(exc)
        except Exception:
            _LOG.exception("rpc failed", extra={"method": envelope.method})
            return _error_response(RpcError.gateway(ErrorCode.INTERNAL))
        answer: dict[str, Any] = {"ok": True, "result": result.result}
        if result.receipt is not None:
            # Shell state beside ``result``: the bridge keeps it from the app.
            answer["receipt"] = result.receipt
        return JSONResponse(answer, headers=_NO_STORE)

    # --------------------------------------------------------------- frames
    @app.post("/gw/v1/frames")
    async def create_frame(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        """Start a frame for one mounted app iframe (ADR-0020).

        The shell calls this when it mounts an app and sends the returned
        token with every RPC of that iframe. The frame is bound to this
        session and this release and starts with the lowest label.
        """
        try:
            body = await read_body(request, 4096)
        except BodyTooLargeError:
            return _error_response(RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE))
        session = await gateway.load_session(request)
        if session is None:
            return _error_response(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="frames")
            return _error_response(RpcError.gateway(ErrorCode.CSRF_FAILED))
        try:
            spec = FrameRequest.model_validate(parse_strict_json(body))
        except (StrictJsonError, ValueError):
            return _error_response(RpcError.gateway(ErrorCode.INVALID_PARAMS, "frame"))
        try:
            frame = await gateway.rpc.create_frame(
                session, slug=spec.app_slug, release_id=spec.version, task_id=spec.task_id
            )
        except RpcError as exc:
            return _error_response(exc)
        return JSONResponse(
            {
                "frame": frame.key.decode("ascii"),
                "expires_at": frame.expires_at.isoformat(),
                "label": frame.label.to_json(),
            },
            status_code=201,
            headers=_NO_STORE,
        )

    # ------------------------------------------------------------ downloads
    @app.get("/gw/v1/exports/{download_id}")
    async def download(download_id: str, request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None or request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            return PlainTextResponse("Not found.", status_code=404, headers=_NO_STORE)
        item = await gateway.downloads.take(download_id[:128], session.id_hash, gateway.clock())
        if item is None:
            return PlainTextResponse("Not found.", status_code=404, headers=_NO_STORE)
        ascii_name = item.filename.encode("ascii", "replace").decode("ascii").replace('"', "_")
        return Response(
            item.content,
            media_type=item.media_type,
            headers={
                **_NO_STORE,
                "Content-Disposition": (
                    f'attachment; filename="{ascii_name}"; '
                    f"filename*=UTF-8''{quote(item.filename)}"
                ),
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    # Before the proxy: ``POST /api/v1/handover`` is the gateway's own route.
    register_handover_routes(app, gateway)

    # The personal area's module API first: the generic proxy below would
    # otherwise take ``/api/v1/me/section`` as a console request.
    register_me_routes(app, gateway)
    register_flow_routes(app, gateway)
    # A workflow run's own route; the proxy would take it as a console request.
    register_run_routes(app, gateway)

    # ---------------------------------------------------------------- proxy
    @app.api_route(
        "/api/v1/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def proxy(path: str, request: Request) -> Response:  # noqa: PLR0911, PLR0912, PLR0915 - one exit per failure
        session = await gateway.load_session(request)
        task_bearer = (
            _person_token(request) if session is None and gateway.task_source is not None else None
        )
        bearer = _bearer(request) if session is None and task_bearer is None else None
        channel = Channel.SHELL
        channel_name = channel.value
        task_caller: str | None = None
        named_caller: str | None = None
        if session is not None:
            identity = session.identity
            principal = identity.principal(session.created_at)
            auth_time: int | None = int((session.auth_time or session.created_at).timestamp())
            ceiling: str | None = None
        elif task_bearer is not None and gateway.task_source is not None:
            found_task = await _task_caller(gateway, gateway.task_source, task_bearer)
            if isinstance(found_task, Response):
                return found_task
            identity = await gateway.task_source.identity(found_task)
            principal = identity.principal(gateway.clock())
            channel_name = TASK_CHANNEL
            task_caller = found_task.caller
            named_caller = signed_caller(task_caller)
            # The person signed in elsewhere: no sign-in time to vouch for, and
            # the channel reaches no step-up route.
            auth_time = None
            ceiling = None
        elif bearer is not None and gateway.oauth is not None:
            found = await gateway.oauth.introspect(bearer, gateway.clock())
            if found is None or found.token.audience != config.api_audience:
                gateway.security.emit("bearer_rejected", path="api")
                return _problem(401, "Unauthorized")
            grant = found.grant
            identity = grant.identity
            principal = identity.principal(grant.created_at)
            channel = grant.channel
            channel_name = channel.value
            # A grant opened by the platform's person token names its module.
            named_caller = signed_caller(grant.client_id)
            auth_time = int(grant.created_at.timestamp())
            ceiling = grant.ceiling.value
        else:
            return _problem(401, "Unauthorized")
        upstream_path = upstream_api_path(path)
        if upstream_path is None:
            gateway.security.emit("proxy_path_rejected", tenant=identity.tenant, path="api")
            return _problem(404, "Not found")
        relative = upstream_path.removeprefix(_API_PREFIX)
        if channel_name == TASK_CHANNEL:
            if not task_route_allowed(
                request.method, unquote(relative), request.url.query, caller=named_caller
            ):
                # Each caller reads its own few routes and nothing else (ADR-0091).
                gateway.security.emit(
                    "task_source_route_refused",
                    tenant=identity.tenant,
                    caller=task_caller,
                    method=request.method,
                )
                return _problem(403, "Forbidden")
        elif not channel_allows(channel, request.method, unquote(relative)):
            # CLI and builder tokens never publish, approve or read production
            # data, whatever roles the person holds (ADR-0021).
            gateway.security.emit(
                "channel_forbidden",
                tenant=identity.tenant,
                channel=channel.value,
                method=request.method,
                user=gateway.access_log.pseudonym(identity.tenant, identity.sub),
            )
            return _problem(403, "Forbidden")
        elif (
            channel is Channel.BUILDER
            and gateway.oauth is not None
            and not channel_rules.builder_reads(grant.client_id, request.method, unquote(relative))
        ):
            # Asked on every request: tokens issued before the switch was turned
            # off stop with the policy, not at their end.
            clients = await gateway.oauth.client_access(identity.tenant, grant.client_id)
            if clients is not BuilderClients.ON:
                gateway.security.emit(
                    "builder_clients_refused",
                    tenant=identity.tenant,
                    client=grant.client_id,
                    user=gateway.access_log.pseudonym(identity.tenant, identity.sub),
                )
                return _builder_clients_problem(clients, identity.locale)
        if (
            session is not None
            and session.is_kiosk
            and not kiosk_route_allowed(request.method, unquote(relative))
        ):
            gateway.security.emit("kiosk_route_refused", tenant=identity.tenant)
            return _problem(403, "Forbidden")
        if session is not None:
            if request.method not in _SAFE_METHODS and (
                is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session)
            ):
                gateway.security.emit("csrf_failure", tenant=identity.tenant, path="api")
                return _problem(403, "Forbidden")
            if needs_step_up(request.method, unquote(relative)) and not gateway.step_up_fresh(
                session
            ):
                gateway.security.emit("step_up_required", tenant=identity.tenant)
                return gateway.step_up_problem()
        try:
            body = await read_body(request, config.proxy_max_body_bytes)
        except BodyTooLargeError:
            return _problem(413, "Payload too large")
        # The works-council mail digest needs the member's verified address
        # and locale; only those routes receive them (ADR-0056).
        contact = (
            (identity.email, identity.locale)
            if session is not None
            and not session.is_kiosk
            and unquote(relative).startswith(_CONTACT_ROUTE_PREFIX)
            else None
        )
        if gateway.share_notices is not None and session is not None and not session.is_kiosk:
            # Mail goes only to the address the IdP verified (kept in memory).
            gateway.share_notices.addresses.remember(identity.sub, identity.email)
        assertion = gateway.tokens.mint_principal_assertion(
            principal,
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
            channel=channel_name,
            class_ceiling=ceiling,
            auth_time=auth_time,
            contact=contact,
            caller=named_caller,
        )
        headers = {k: v for k, v in request.headers.items() if k.lower() in _PROXY_REQUEST_HEADERS}
        headers["X-Papaia-Studio-Principal"] = assertion
        headers[REQUEST_ID_HEADER] = current_request_id()
        # User-driven traffic never uses the internal client: in mTLS mode that
        # client presents the gateway's certificate, which the control plane
        # accepts for every /internal/v1 route.
        client = gateway.api_http or gateway.control_plane_http
        outgoing = client.build_request(
            request.method,
            upstream_path,
            params=list(request.query_params.multi_items()),
            content=body or None,
            headers=headers,
        )
        expected = client.base_url.path.rstrip("/")
        if not outgoing.url.path.startswith(expected + _API_PREFIX):
            # Defence in depth: the validated path must still be below /api/v1
            # after the client's URL normalisation.
            gateway.security.emit("proxy_path_rejected", tenant=identity.tenant, path="api")
            return _problem(404, "Not found")
        try:
            upstream = await client.send(outgoing)
        except httpx.HTTPError:
            return _problem(502, "Bad gateway")
        out_headers = {
            k: v
            for k, v in upstream.headers.items()
            if k.lower() in _PROXY_RESPONSE_HEADERS
            and not (k.lower() == "location" and not _is_local_path(v))
        }
        out_headers.update(_NO_STORE)
        content = upstream.content
        if session is not None and session.kiosk is not None and upstream.status_code == 200:  # noqa: PLR2004
            limited = _kiosk_answer(unquote(relative), content, session.kiosk.allowed_app_ids)
            if limited is None:
                return _problem(404, "Not found")
            content = limited
            out_headers.pop("content-length", None)
        if (
            session is not None
            and upstream.is_success
            and is_decision_route(request.method, unquote(relative))
        ):
            gateway.after_review_decision(session)
        if channel_name == TASK_CHANNEL and unquote(relative) == channel_rules.APP_LIST_PATH:
            # The workflow module needs what an author chooses by, nothing more.
            choices = app_choices(content) if upstream.status_code == 200 else None  # noqa: PLR2004
            if choices is None:
                refused = 400 <= upstream.status_code < 500  # noqa: PLR2004
                return _problem(upstream.status_code if refused else 502, "Not available")
            return JSONResponse(choices, headers=_NO_STORE)
        return Response(content, status_code=upstream.status_code, headers=out_headers)

    register_oauth_routes(app, gateway)
    register_device_routes(app, gateway, speech_requests)
    register_admin_routes(app, gateway)
    register_model_routes(app, gateway)
    register_builder_routes(app, gateway)
    register_assistant_routes(app, gateway)
    register_scim_routes(app, gateway)

    # ------------------------------------------------------------ well-known
    security_txt = securitytxt.render(config.public_url)

    @app.get("/.well-known/security.txt", include_in_schema=False)
    async def security_txt_file() -> Response:
        return PlainTextResponse(
            security_txt,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/.well-known/jwks.json")
    async def jwks() -> Response:
        return JSONResponse(gateway.keys.jwks(), headers={"Cache-Control": "public, max-age=300"})

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> Response:
        # The kit's form (healthz.v1): the core's doctor reads the state there.
        return JSONResponse({"status": "ok"})

    @app.get("/suitez", include_in_schema=False)
    async def suite_state(request: Request) -> Response:
        """How the links to the other modules stand, for the add-on's ``doctor``.

        States only, no address and no person. Which modules are installed is
        still nobody's business outside: only a call to the service name itself
        is answered, never one a proxy passed on.
        """
        links = gateway.links
        direct = request.url.hostname == SERVICE_NAME and "x-forwarded-for" not in request.headers
        if links is None or not config.suite or not direct:
            return PlainTextResponse("not found", status_code=404, headers=_NO_STORE)
        states = await links.states()
        source = "off" if gateway.task_source is None else "reachable"
        return JSONResponse({**states, "task_source": source}, headers=_NO_STORE)

    @app.get("/metrics", include_in_schema=False)
    async def metrics(request: Request) -> Response:
        # The gateway faces browsers: without a token there is no /metrics.
        if not metrics_endpoint_allowed(
            request.headers.get("authorization"), gateway.metrics_token, public_facing=True
        ):
            return PlainTextResponse("not found", status_code=404, headers=_NO_STORE)
        return PlainTextResponse(
            registry.render(), media_type=METRICS_CONTENT_TYPE, headers=_NO_STORE
        )

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> Response:
        if drain_state().draining:
            return PlainTextResponse("draining", status_code=503)
        ready = gateway.state.healthy
        if ready and gateway.pool is not None:
            try:
                async with gateway.pool.connection() as conn:
                    await conn.execute("SELECT 1")
            except Exception:
                ready = False
        return PlainTextResponse(
            "ready" if ready else "not ready", status_code=200 if ready else 503
        )

    # Last: every route above wins over the console's document route (ADR-0084).
    register_home_screen_routes(app)
    register_console_routes(app, gateway)
    return app
