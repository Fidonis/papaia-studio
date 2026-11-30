"""Liveness and readiness probes (unauthenticated, no data)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from papaia_studio_control_plane import __version__
from papaia_studio_control_plane.context import AppContext, ContextDep
from papaia_studio_core.metrics import CONTENT_TYPE, Registry, metrics_endpoint_allowed
from papaia_studio_core.serving import drain_state

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """The process is alive (does not touch the database)."""
    return {"status": "ok", "version": __version__}


@router.get("/readyz", response_model=None)
async def readyz(ctx: ContextDep) -> JSONResponse:
    """The database answers and is not behind the erasure journal; otherwise 503."""
    # A draining process (stop signal received, ADR-0067) answers 503 ``draining``.
    if drain_state().draining:
        return JSONResponse({"status": "draining"}, status_code=503)
    # Behind the erasure journal (sicherheit §4.9 (2)): not ready until the core replays.
    gate = ctx.erasure.gate if ctx.erasure is not None else None
    if gate is not None and not gate.ready:
        state = gate.last.state.value if gate.last is not None else "unknown"
        return JSONResponse({"status": f"state_epoch_{state}"}, status_code=503)
    if await ctx.db.ping():
        return JSONResponse({"status": "ready"})
    return JSONResponse({"status": "unavailable"}, status_code=503)


def metrics_registry(ctx: AppContext) -> Registry:
    """The control plane's metrics: HTTP (added by the middleware) and the trail export."""
    registry = Registry()
    stats = ctx.trail_export
    registry.gauge(
        "papaia_studio_trail_export_backlog_events",
        "Trail events the SIEM has not acknowledged yet.",
        lambda: float(stats.backlog),
    )
    registry.gauge(
        "papaia_studio_trail_export_events_total",
        "Trail events the SIEM acknowledged.",
        lambda: float(stats.exported),
        monotonic=True,
    )
    registry.gauge(
        "papaia_studio_trail_export_failures_total",
        "Batches the SIEM did not acknowledge.",
        lambda: float(stats.failures),
        monotonic=True,
    )
    registry.gauge(
        "papaia_studio_trail_export_last_success_timestamp_seconds",
        "Time of the last acknowledged batch.",
        lambda: stats.last_success,
    )
    return registry


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request, ctx: ContextDep) -> PlainTextResponse:
    """Prometheus text format (ADR-0069); internal port, optional bearer token."""
    token = ctx.settings.metrics_token
    if not metrics_endpoint_allowed(
        request.headers.get("authorization"),
        token.get_secret_value() if token else None,
        public_facing=False,
    ):
        return PlainTextResponse("not found", status_code=404)
    registry: Registry = request.app.state.metrics
    return PlainTextResponse(registry.render(), media_type=CONTENT_TYPE)
