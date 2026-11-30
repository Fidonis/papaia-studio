"""At-least-once export of the governance trail to the SIEM (ADR-0068)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.services.trail_export import FORMAT, export_trail

SIEM = "https://siem.example.test/ingest"


async def _append(ctx: AppContext, count: int, tenant: str = "acme") -> None:
    async with ctx.db.session() as session:
        for index in range(count):
            await ctx.trail.append(
                session,
                tenant=tenant,
                event_type=TrailEventType.APP_UPDATED,
                actor_sub="u-alice",
                now=ctx.clock(),
                subject={"n": index},
            )


class _Siem:
    """Records batches; fails the requests whose numbers are in ``fail``."""

    def __init__(self, fail: set[int] | None = None) -> None:
        self.batches: list[dict[str, Any]] = []
        self.calls = 0
        self.fail = fail or set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.calls in self.fail:
            return httpx.Response(503)
        self.batches.append(json.loads(request.content))
        return httpx.Response(202)


@pytest.fixture
def siem_ctx(ctx: AppContext) -> AppContext:
    ctx.settings = ctx.settings.model_copy(update={"siem_url": SIEM, "siem_batch_size": 2})
    return ctx


async def _run(ctx: AppContext, siem: _Siem) -> int:
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(siem)) as http,
        ctx.db.session() as session,
    ):
        return await export_trail(ctx, session, ctx.clock(), http=http)


async def test_exports_in_order_from_the_stored_position(siem_ctx: AppContext) -> None:
    ctx = siem_ctx
    await _append(ctx, 5)
    siem = _Siem()
    assert await _run(ctx, siem) == 5  # noqa: PLR2004
    seqs = [e["seq"] for b in siem.batches for e in b["events"]]
    assert seqs == [1, 2, 3, 4, 5]
    first = siem.batches[0]
    assert first["format"] == FORMAT and first["tenant"] == "acme"
    event = first["events"][0]
    # Pseudonyms only, never the subject.
    assert event["actor"] and "u-alice" not in json.dumps(siem.batches)
    assert ctx.trail_export.backlog == 0
    # Nothing new: nothing sent again.
    assert await _run(ctx, _Siem()) == 0
    await _append(ctx, 1)
    again = _Siem()
    assert await _run(ctx, again) == 1
    assert [e["seq"] for e in again.batches[0]["events"]] == [6]


async def test_a_failed_batch_is_sent_again_and_counted_as_backlog(
    siem_ctx: AppContext, api: Any
) -> None:
    ctx = siem_ctx
    await _append(ctx, 5)
    flaky = _Siem(fail={2})
    with pytest.raises(RuntimeError, match="503"):
        await _run(ctx, flaky)
    # The first batch was acknowledged and stays acknowledged.
    assert [e["seq"] for b in flaky.batches for e in b["events"]] == [1, 2]
    assert ctx.trail_export.backlog == 3  # noqa: PLR2004
    assert ctx.trail_export.failures == 1
    metrics = (await api.client.get("/metrics")).text
    assert "papaia_studio_trail_export_backlog_events 3" in metrics
    assert "papaia_studio_trail_export_failures_total 1" in metrics
    healed = _Siem()
    assert await _run(ctx, healed) == 3  # noqa: PLR2004
    assert [e["seq"] for b in healed.batches for e in b["events"]] == [3, 4, 5]
    assert ctx.trail_export.backlog == 0


async def test_without_a_siem_nothing_is_exported(ctx: AppContext) -> None:
    await _append(ctx, 1)
    assert await _run(ctx, _Siem()) == 0


async def test_metrics_label_route_templates(api: Any) -> None:
    await api.request("GET", "/api/v1/apps/does-not-exist", "u-alice")
    text = (await api.client.get("/metrics")).text
    assert 'route="/api/v1/apps/{app_id}"' in text
    assert "does-not-exist" not in text
