"""Metrics registry, label guard and route templates; W3C trace context (ADR-0069)."""

from __future__ import annotations

import re

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from papaia_studio_core.metrics import (
    ALLOWED_LABELS,
    HttpMetrics,
    LabelError,
    Registry,
    metrics_endpoint_allowed,
)
from papaia_studio_core.observability import (
    RequestIdMiddleware,
    current_traceparent,
    inject_trace_headers,
)

SAMPLE = re.compile(r"^(?P<name>[a-z_]+)(?:\{(?P<labels>.*)\})? (?P<value>\S+)$")
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def label_names(text: str) -> set[str]:
    """Every label name used in a Prometheus text exposition."""
    names: set[str] = set()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        match = SAMPLE.match(line)
        assert match, line
        names.update(name for name, _ in LABEL.findall(match.group("labels") or ""))
    return names


def test_label_guard_refuses_identifying_labels() -> None:
    registry = Registry()
    for label in ("user", "tenant", "app", "path", "sub"):
        with pytest.raises(LabelError):
            registry.counter(f"papaia_studio_x_{label}_total", "x", (label,))
    with pytest.raises(LabelError):
        registry.counter("other_total", "x")
    counter = registry.counter("papaia_studio_x_total", "x", ("reason",))
    with pytest.raises(LabelError):
        counter.inc(route="/a")
    with pytest.raises(LabelError):
        registry.counter("papaia_studio_x_total", "twice")


def test_histogram_renders_cumulative_buckets() -> None:
    registry = Registry()
    hist = registry.histogram("papaia_studio_t_seconds", "t", ("method",))
    for value in (0.003, 0.2, 7.0):
        hist.observe(value, method="GET")
    text = registry.render()
    assert 'papaia_studio_t_seconds_bucket{method="GET",le="0.005"} 1' in text
    assert 'papaia_studio_t_seconds_bucket{method="GET",le="0.25"} 2' in text
    assert 'papaia_studio_t_seconds_bucket{method="GET",le="+Inf"} 3' in text
    assert 'papaia_studio_t_seconds_count{method="GET"} 3' in text
    assert "# TYPE papaia_studio_t_seconds histogram" in text


async def test_http_metrics_label_route_templates_only() -> None:
    async def item(request: Request) -> PlainTextResponse:
        return PlainTextResponse(request.path_params["item_id"])

    registry = Registry()
    app = Starlette(routes=[Route("/items/{item_id}", item)])
    app.add_middleware(HttpMetrics, registry=registry)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        await client.get("/items/4711")
        await client.get("/items/alice@example.com")
        await client.get("/nothing/here")
        await client.request("BREW", "/items/1")
    text = registry.render()
    assert (
        'papaia_studio_http_requests_total{route="/items/{item_id}",method="GET",'
        'status_class="2xx"} 2' in text
    )
    assert 'route="unmatched"' in text
    assert 'method="OTHER"' in text
    assert "4711" not in text and "alice" not in text
    assert label_names(text) <= ALLOWED_LABELS | {"le"}


def test_endpoint_access() -> None:
    assert metrics_endpoint_allowed(None, None, public_facing=False)
    assert not metrics_endpoint_allowed(None, None, public_facing=True)
    assert metrics_endpoint_allowed("Bearer s3cret", "s3cret", public_facing=True)
    assert not metrics_endpoint_allowed("Bearer wrong", "s3cret", public_facing=False)
    assert not metrics_endpoint_allowed(None, "s3cret", public_facing=False)


TRACE = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


async def _seen(trust: bool, headers: dict[str, str]) -> str:
    async def echo(request: Request) -> PlainTextResponse:
        outbound = httpx.Request("GET", "http://downstream")
        await inject_trace_headers(outbound)
        assert outbound.headers["traceparent"] == current_traceparent()
        return PlainTextResponse(current_traceparent())

    app = Starlette(routes=[Route("/", echo)])
    app.add_middleware(RequestIdMiddleware, trust_incoming=trust)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        return (await client.get("/", headers=headers)).text


async def test_traceparent_is_adopted_only_from_trusted_callers() -> None:
    trusted = await _seen(True, {"traceparent": TRACE})
    assert trusted.startswith("00-4bf92f3577b34da6a3ce929d0e0e4736-")
    assert trusted != TRACE  # this service's own span id
    edge = await _seen(False, {"traceparent": TRACE})
    assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", edge)
    assert "4bf92f3577b34da6a3ce929d0e0e4736" not in edge
    for invalid in ("garbage", "00-" + "0" * 32 + "-00f067aa0ba902b7-01"):
        assert "0" * 32 not in await _seen(True, {"traceparent": invalid})
