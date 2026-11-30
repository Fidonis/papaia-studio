"""In the papaia stack, Studio has no audit read route of its own (GV-01, ISB-P16, PLT-64-A1).

``papaia-audit`` is the one place audit rows are read. Studio's governance trail
stays as the origin store (reconcile and restore) but answers no read, verify,
export or re-identification request while the mode is ``suite``. A
Studio running on its own (``standalone``, governance GE-17) keeps the routes.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.settings import Settings

AUDITOR = {"roles": ("auditor",)}
BREAKGLASS = {"roles": ("iso_breakglass",)}

#: Every route of the module that hands out trail rows or their verification.
READ_ROUTES: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("GET", "/api/v1/trail", AUDITOR),
    ("GET", "/api/v1/trail?actor=x&order=desc", AUDITOR),
    ("GET", "/api/v1/trail:verify", AUDITOR),
    ("GET", "/api/v1/trail/verify", AUDITOR),
    ("GET", "/api/v1/trail/export", AUDITOR),
    ("POST", "/api/v1/trail:reidentify", BREAKGLASS),
)


async def _append(ctx: AppContext) -> None:
    async with ctx.db.session() as session:
        await ctx.trail.append(
            session,
            tenant="acme",
            event_type=TrailEventType.APP_UPDATED,
            actor_sub="u-alice",
            now=ctx.clock(),
            subject={"n": 1},
        )


@pytest.fixture
async def suite_api(
    settings_for: Callable[..., Settings], database: str, clock: Any, flow_for: Any
) -> AsyncIterator[tuple[AppContext, Any]]:
    context = build_context(settings_for(database, mode="suite"))
    context.clock = clock
    app = create_app(context=context)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://cp.test"
    ) as client:
        yield context, flow_for(client).api
    await context.db.dispose()


async def _send(api: Any, method: str, path: str, claims: dict[str, Any]) -> httpx.Response:
    body = {"pseudonyms": ["p-1"], "reason": "case 2026-17"} if method == "POST" else None
    response: httpx.Response = await api.request(method, path, "u-audit", claims=claims, json=body)
    return response


@pytest.mark.parametrize(("method", "path", "claims"), READ_ROUTES)
async def test_suite_mode_answers_no_trail_read(
    suite_api: tuple[AppContext, Any], method: str, path: str, claims: dict[str, Any]
) -> None:
    ctx, api = suite_api
    await _append(ctx)
    response = await _send(api, method, path, claims)
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "not_found"
    assert "u-alice" not in response.text


async def test_suite_mode_tells_the_console_to_hide_the_audit_page(
    suite_api: tuple[AppContext, Any],
) -> None:
    _, api = suite_api
    me = await api.request("GET", "/api/v1/me", "u-audit", claims=AUDITOR)
    assert me.status_code == 200, me.text
    assert me.json()["ui_profile"]["module_audit_view"] is False


async def test_standalone_mode_keeps_the_trail_routes(api: Any, ctx: AppContext) -> None:
    """GE-17: without the platform core there is no papaia-audit, so the module reads its own."""
    assert ctx.settings.mode == "standalone"
    await _append(ctx)
    page = await api.request("GET", "/api/v1/trail", "u-audit", claims=AUDITOR)
    assert page.status_code == 200, page.text
    me = await api.request("GET", "/api/v1/me", "u-audit", claims=AUDITOR)
    assert me.json()["ui_profile"]["module_audit_view"] is True


def test_the_mode_accepts_only_known_values(
    settings_for: Callable[..., Settings], database: str
) -> None:
    with pytest.raises(ValidationError):
        settings_for(database, mode="hybrid")
