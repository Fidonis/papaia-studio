"""``POST /internal/lifecycle``: the core start gate's actions (sicherheit §4.9 (2a)).

``{"action": "erasure-replay"}`` applies every erasure journal line after the
database's applied seq again; ``{"action": "post-restore"}`` runs the module's
post-restore step (Studio has none, the answer carries no counts). This is the
only route a control plane behind its journal still serves.

Only callers with a verified client certificate (``mtls``, subject CN in
``PAPAIA_STUDIO_CP_LIFECYCLE_CALLERS``, default ``papaia-lifecycle``) are
served: the identity comes from the control plane's own TLS listener, which
removes a header of that name sent by a client. Without mTLS or without a
journal the route does not exist (404). Validation, the caller check and one
``papaia.audit/1`` submission per request come from the kit
(:class:`papaia_kit.erasure.LifecycleHandler`).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from papaia_kit.correlation import CORRELATION_HEADER

from papaia_studio_control_plane.context import ContextDep
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.settings import InternalAuthMode
from papaia_studio_core.internaltls import CLIENT_IDENTITY_HEADER

__all__ = ["LIFECYCLE_PATH", "router"]

LIFECYCLE_PATH = "/internal/lifecycle"

#: Read at most this much of a body; the kit refuses anything over 1 KiB itself.
_READ_LIMIT = 4096

router = APIRouter(tags=["internal"])


@router.post(LIFECYCLE_PATH, include_in_schema=False)
async def lifecycle(request: Request, ctx: ContextDep) -> JSONResponse:
    """Run ``erasure-replay`` or ``post-restore`` for the core."""
    state = ctx.erasure
    if state is None or ctx.settings.internal_auth_mode is not InternalAuthMode.MTLS:
        raise not_found()
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > _READ_LIMIT:
            break  # the kit refuses it as too large; no need to read on
    response = await state.handle_lifecycle(
        ctx,
        body,
        caller=request.headers.get(CLIENT_IDENTITY_HEADER, "").strip() or None,
        correlation_id=request.headers.get(CORRELATION_HEADER),
    )
    headers = {k: v for k, v in response.headers.items() if k.lower() != "content-type"}
    return JSONResponse(
        response.body,
        status_code=response.status,
        headers=headers,
        media_type=response.headers.get("Content-Type", "application/json"),
    )
