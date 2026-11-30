"""Global overload guard (ADR-0067): 429 with Retry-After before the database."""

from __future__ import annotations

import asyncio
from collections.abc import MutableMapping
from typing import Any

import httpx
from gateway_testkit import Harness

from papaia_studio_gateway.overload import OverloadGuard, OverloadLimits, OverloadStats


def _guarded(
    limits: OverloadLimits, stats: OverloadStats, waiting: list[int] | None = None
) -> tuple[OverloadGuard, asyncio.Event]:
    release = asyncio.Event()

    async def app(scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope["path"] == "/slow":
            await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def db_waiting() -> int:
        if waiting is None:
            raise RuntimeError("no sample")
        return waiting[0]

    return OverloadGuard(app, limits=limits, stats=stats, db_waiting=db_waiting), release


async def test_sheds_above_the_in_flight_bound_and_never_health() -> None:
    stats = OverloadStats()
    guard, release = _guarded(OverloadLimits(max_in_flight=2, retry_after_s=7), stats)
    transport = httpx.ASGITransport(app=guard)
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
        slow = [asyncio.create_task(client.get("/slow")) for _ in range(2)]
        await asyncio.sleep(0.05)
        assert stats.in_flight == 2
        shed = await client.post("/gw/v1/rpc")
        assert shed.status_code == 429
        assert shed.headers["retry-after"] == "7"
        assert shed.headers["cache-control"] == "no-store"
        body = shed.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "rate_limited"
        assert body["error"]["reason_codes"] == ["overloaded"]
        # Probes, keys and sign-out pass even now.
        for path in ("/healthz", "/readyz", "/.well-known/jwks.json", "/gw/v1/auth/logout"):
            assert (await client.get(path)).status_code == 200, path
        release.set()
        assert [r.status_code for r in await asyncio.gather(*slow)] == [200, 200]
    assert stats.in_flight == 0
    assert stats.shed == {"in_flight": 1, "db_waiting": 0}


async def test_sheds_while_too_many_wait_for_the_database() -> None:
    stats = OverloadStats()
    waiting = [40]
    guard, _ = _guarded(OverloadLimits(max_db_waiting=32), stats, waiting)
    transport = httpx.ASGITransport(app=guard)
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
        assert (await client.get("/api/v1/apps")).status_code == 429
        waiting[0] = 3
        assert (await client.get("/api/v1/apps")).status_code == 200
    assert stats.shed["db_waiting"] == 1


async def test_a_failed_sample_and_zero_bounds_shed_nothing() -> None:
    stats = OverloadStats()
    guard, _ = _guarded(OverloadLimits(max_in_flight=0, max_db_waiting=1), stats, None)
    transport = httpx.ASGITransport(app=guard)
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
        assert (await client.get("/gw/v1/rpc")).status_code == 200
    assert stats.shed == {"in_flight": 0, "db_waiting": 0}


async def test_the_gateway_installs_the_guard(harness: Harness) -> None:
    harness.gateway.overload_stats.in_flight = 10_000
    try:
        shed = await harness.client.get("/gw/v1/session")
        assert shed.status_code == 429
        assert shed.headers["retry-after"] == "5"
        assert (await harness.client.get("/healthz")).status_code == 200
    finally:
        harness.gateway.overload_stats.in_flight = 0


async def test_metrics_need_the_token_and_count_shed_requests(harness: Harness) -> None:
    gateway = harness.gateway
    assert (await harness.client.get("/metrics")).status_code == 404
    gateway.metrics_token = "m"
    try:
        gateway.overload_stats.in_flight = 10_000
        await harness.client.get("/gw/v1/session")
        gateway.overload_stats.in_flight = 0
        scraped = await harness.client.get("/metrics", headers={"Authorization": "Bearer m"})
    finally:
        gateway.metrics_token = None
        gateway.overload_stats.in_flight = 0
    assert scraped.status_code == 200
    text = scraped.text
    assert 'papaia_studio_overload_shed_total{reason="in_flight"}' in text
    assert 'route="/gw/v1/session",method="GET",status_class="4xx"' in text
    assert "papaia_studio_http_request_duration_seconds_bucket" in text


async def test_gateway_metrics_use_only_allowed_labels(harness: Harness) -> None:
    import re  # noqa: PLC0415

    from papaia_studio_core.metrics import ALLOWED_LABELS  # noqa: PLC0415

    harness.gateway.metrics_token = "m"
    try:
        await harness.client.get("/gw/v1/apps/some-app-id/launch")
        text = (await harness.client.get("/metrics", headers={"Authorization": "Bearer m"})).text
    finally:
        harness.gateway.metrics_token = None
    names = set(re.findall(r'[{,](\w+)="', text))
    assert names <= ALLOWED_LABELS | {"le"}
    assert "some-app-id" not in text
