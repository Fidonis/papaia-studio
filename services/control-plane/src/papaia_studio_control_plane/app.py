"""Application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cache

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.routing import BaseRoute

from papaia_studio_control_plane import __version__
from papaia_studio_control_plane.api import (
    admin,
    app_catalog,
    app_catalog_internal,
    approval_rules,
    apps,
    block_runtime,
    branding,
    build_requests,
    builder,
    catalog,
    co_authors,
    config,
    data_handovers,
    deputies,
    flow_links,
    governance,
    health,
    identity,
    imports,
    integration_requests,
    internal,
    inventory,
    kiosk,
    lifecycle,
    manifest_options,
    me_apps,
    me_section,
    my_data,
    notice_mail,
    operations,
    people,
    platform_sources,
    policy_editor,
    profile,
    reviews,
    runner,
    scim,
    security_sheet,
    setup,
    shares,
    studio_notices,
    tasks,
    works_council,
)
from papaia_studio_control_plane.api.health import metrics_registry
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.errors import install_error_handlers
from papaia_studio_control_plane.idempotency import IdempotencyMiddleware
from papaia_studio_control_plane.jobs import Scheduler, catalog_scheduler
from papaia_studio_control_plane.middleware import (
    BodySizeLimitMiddleware,
    SecurityHeadersMiddleware,
    StartCheckMiddleware,
)
from papaia_studio_control_plane.services.catalog_seed import apply_seed_dir
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.metrics import HttpMetrics
from papaia_studio_core.observability import RequestIdMiddleware

__all__ = ["create_app"]

API_DESCRIPTION = """\
Registry, releases, reviews, qualification, inventory and governance trail.

Every `/api/v1` request carries `X-Papaia-Studio-Principal`, a short-lived JWT
signed by the gateway and verified against its JWKS. Errors use RFC 9457
problem details. List endpoints return `next_page_token`. POST requests
accept `Idempotency-Key`.
"""


@cache
def _routes() -> tuple[BaseRoute, ...]:
    """The route table, assembled once per process.

    Routes hold no state of an application: handlers read the container from
    ``request.app``. FastAPI analyses the signature of every endpoint and its
    dependencies when a router is included and keeps the result with the
    inclusion, so a further application in the same process starts without
    repeating that work: the test suite starts one for almost every test. The
    routes belong to no application, so ``dependency_overrides`` does not reach them.
    """
    root = APIRouter()
    api = APIRouter(prefix="/api/v1")
    # Literal paths first: ``/builder/prompt-pack`` and ``/presets:validate``.
    api.include_router(policy_editor.builder_router)
    api.include_router(manifest_options.router)
    api.include_router(policy_editor.router)
    # Imports before ``builder``: ``drafts/{draft}:import`` must not be read as a draft name.
    api.include_router(imports.router)
    # Before ``apps``: ``/apps/{app_id}/catalog-origin:update`` (ADR-0116).
    api.include_router(app_catalog.router)
    api.include_router(app_catalog.app_router)
    # Before ``apps`` and ``inventory``: ``/apps/{app_id}/block-runtime:upgrade`` (ADR-0119).
    api.include_router(block_runtime.app_router)
    api.include_router(block_runtime.router)
    # ``runner`` first: its literal paths (``/apps/facets``) must win over
    # ``/apps/{app_id}``.
    for module in (runner, apps, builder, reviews, people, inventory, catalog, governance):
        api.include_router(module.router)
    # ``/apps/{app_id}/co-authors`` (S-14 Nr. 2).
    api.include_router(co_authors.router)
    # ``/apps/{app_id}/handover`` and ``/handovers/{id}:draft`` (S-15).
    api.include_router(data_handovers.router)
    # ``/apps/{app_id}/security-sheet``: the app's security and data-protection sheet.
    api.include_router(security_sheet.router)
    for router in (
        operations.router,
        tasks.router,
        admin.router,
        branding.router,
        branding.admin_router,
        identity.admin_router,
        works_council.router,
        profile.router,
        setup.router,
        deputies.router,
        deputies.admin_router,
        kiosk.admin_router,
        my_data.router,
        me_section.router,
        me_apps.router,
        admin.app_router,
        approval_rules.router,
        config.router,
        config.changes_router,
        platform_sources.router,
        shares.router,
        build_requests.router,
        integration_requests.router,
        flow_links.router,
        flow_links.app_router,
    ):
        api.include_router(router)
    for router in (
        api,
        internal.router,
        data_handovers.internal_router,
        lifecycle.router,
        build_requests.internal_router,
        identity.internal_router,
        kiosk.internal_router,
        notice_mail.internal_router,
        app_catalog_internal.internal_router,
        studio_notices.internal_router,
        scim.router,
        health.router,
    ):
        root.include_router(router)
    return tuple(root.routes)


def create_app(settings: Settings | None = None, *, context: AppContext | None = None) -> FastAPI:
    """Build the ASGI application (``context`` lets tests inject collaborators)."""
    ctx = context or build_context(settings or Settings())  # type: ignore[call-arg]
    scheduler = Scheduler(ctx)
    catalog_loop = catalog_scheduler(ctx)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Start check first (sicherheit §4.9 (2)): a database behind the erasure
        # journal serves nothing and runs no job until the core replays it.
        if ctx.erasure is not None:
            await ctx.erasure.check(ctx)
        # Operator-provided catalog entries (B-4EYES); never overwrites. Not while
        # behind the journal: no work of its own until the core has replayed.
        if ctx.erasure is None or ctx.erasure.ready:
            await apply_seed_dir(ctx)
        if ctx.settings.scheduler_enabled:
            scheduler.start()
            if ctx.settings.platform_services_file is not None:
                catalog_loop.start()
        try:
            yield
        finally:
            await catalog_loop.stop()
            await scheduler.stop()
            await ctx.db.dispose()

    app = FastAPI(
        title="papaia Studio control plane",
        version=__version__,
        description=API_DESCRIPTION,
        license_info={"name": "MIT", "identifier": "MIT"},
        lifespan=lifespan,
        routes=list(_routes()),
    )
    app.state.ctx = ctx
    install_error_handlers(app)

    @app.exception_handler(scim.ScimError)
    async def _scim_error(_: Request, exc: scim.ScimError) -> JSONResponse:
        return scim.scim_error_response(exc)

    app.add_middleware(IdempotencyMiddleware)
    if ctx.erasure is not None:
        app.add_middleware(StartCheckMiddleware, gate=ctx.erasure.gate)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, limit=ctx.settings.max_request_bytes)
    # Outermost: adopt the gateway's request id so one request can be followed
    # across components (OPS-05). The control plane is reachable only from
    # the gateway network, so the incoming id is trusted.
    app.add_middleware(RequestIdMiddleware, trust_incoming=True)
    app.state.metrics = metrics_registry(ctx)
    app.add_middleware(HttpMetrics, registry=app.state.metrics, prefixes=("/api/v1",))
    return app
