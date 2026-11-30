"""Prometheus metrics of every papaia Studio service (ADR-0069).

A small, dependency-free registry: counters, histograms and gauges read at
scrape time, rendered in the Prometheus text format. Labels are guarded:

* Only the names in :data:`ALLOWED_LABELS` may be used. No metric can carry a
  person, a pseudonym, an app id, a tenant or a free text, so the metrics
  never become a per-person activity record (works-council promise) and the
  number of series stays bounded.
* :class:`HttpMetrics` labels HTTP requests with the *route template*
  (``/api/v1/apps/{app_id}``), never the concrete path; requests that match
  no route share the value ``unmatched``.

``/metrics`` is served through :func:`metrics_endpoint_allowed`: with
``PAPAIA_STUDIO_METRICS_TOKEN`` set, only a matching bearer token reads it;
without it, services that face browsers answer ``404`` and internal services
serve it openly.
"""

from __future__ import annotations

import hmac
import math
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ALLOWED_LABELS",
    "CONTENT_TYPE",
    "DEFAULT_BUCKETS",
    "Counter",
    "Gauge",
    "Histogram",
    "HttpMetrics",
    "LabelError",
    "Registry",
    "metrics_endpoint_allowed",
]

#: The only label names a papaia Studio metric may use.
ALLOWED_LABELS = frozenset({"route", "method", "status_class", "reason", "outcome", "job"})

#: Latency buckets in seconds (fine below 1 s, where the objectives are).
DEFAULT_BUCKETS: tuple[float, ...] = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0,
)  # fmt: skip

#: Methods outside this set are counted as ``OTHER`` (bounded label values).
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_MAX_SERIES = 2000


class LabelError(ValueError):
    """A metric uses a label that is not allowed, or too many series."""


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(names: Sequence[str], values: Sequence[str], extra: str = "") -> str:
    parts = [f'{n}="{_escape(v)}"' for n, v in zip(names, values, strict=True)]
    if extra:
        parts.append(extra)
    return "{" + ",".join(parts) + "}" if parts else ""


def _number(value: float) -> str:
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return repr(float(value)) if not float(value).is_integer() else str(int(value))


@dataclass
class _Metric:
    name: str
    help: str
    labels: tuple[str, ...] = ()

    kind = "untyped"

    def __post_init__(self) -> None:
        unknown = set(self.labels) - ALLOWED_LABELS
        if unknown:
            raise LabelError(f"{self.name}: label(s) not allowed: {sorted(unknown)}")
        if not self.name.startswith("papaia_studio_"):
            raise LabelError(f"{self.name}: metric names start with papaia_studio_")

    def _key(self, labels: Mapping[str, str]) -> tuple[str, ...]:
        if set(labels) != set(self.labels):
            raise LabelError(f"{self.name}: expects labels {self.labels}, got {sorted(labels)}")
        return tuple(str(labels[n]) for n in self.labels)

    def header(self) -> list[str]:
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.kind}"]

    def samples(self) -> list[str]:  # pragma: no cover - overridden
        raise NotImplementedError


@dataclass
class Counter(_Metric):
    """A monotonically increasing count."""

    kind = "counter"
    _values: dict[tuple[str, ...], float] = field(default_factory=dict)

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = self._key(labels)
        if key not in self._values and len(self._values) >= _MAX_SERIES:
            raise LabelError(f"{self.name}: more than {_MAX_SERIES} series")
        self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: str) -> float:
        return self._values.get(self._key(labels), 0.0)

    def samples(self) -> list[str]:
        if not self._values and not self.labels:
            return [f"{self.name} 0"]
        return [
            f"{self.name}{_labels(self.labels, k)} {_number(v)}"
            for k, v in sorted(self._values.items())
        ]


@dataclass
class Histogram(_Metric):
    """Observations in cumulative buckets (``_bucket``, ``_sum``, ``_count``)."""

    kind = "histogram"
    buckets: tuple[float, ...] = DEFAULT_BUCKETS
    _series: dict[tuple[str, ...], list[float]] = field(default_factory=dict)

    def observe(self, value: float, **labels: str) -> None:
        key = self._key(labels)
        series = self._series.get(key)
        if series is None:
            if len(self._series) >= _MAX_SERIES:
                raise LabelError(f"{self.name}: more than {_MAX_SERIES} series")
            # counts per bucket, then +Inf, then sum
            series = self._series[key] = [0.0] * (len(self.buckets) + 2)
        for index, bound in enumerate(self.buckets):
            if value <= bound:
                series[index] += 1
        series[-2] += 1
        series[-1] += value

    def count(self, **labels: str) -> int:
        series = self._series.get(self._key(labels))
        return int(series[-2]) if series else 0

    def samples(self) -> list[str]:
        lines: list[str] = []
        for key, series in sorted(self._series.items()):
            for index, bound in enumerate(self.buckets):
                le = f'le="{_number(bound)}"'
                lines.append(
                    f"{self.name}_bucket{_labels(self.labels, key, le)} {_number(series[index])}"
                )
            inf = 'le="+Inf"'
            lines.append(
                f"{self.name}_bucket{_labels(self.labels, key, inf)} {_number(series[-2])}"
            )
            lines.append(f"{self.name}_sum{_labels(self.labels, key)} {_number(series[-1])}")
            lines.append(f"{self.name}_count{_labels(self.labels, key)} {_number(series[-2])}")
        return lines


@dataclass
class Gauge(_Metric):
    """A value read at scrape time from ``read`` (``{label values: value}``)."""

    kind = "gauge"
    read: Callable[[], Mapping[tuple[str, ...], float] | float | None] = lambda: None
    #: A total kept elsewhere (for example the overload guard's counts).
    monotonic: bool = False

    def header(self) -> list[str]:
        kind = "counter" if self.monotonic else "gauge"
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {kind}"]

    def samples(self) -> list[str]:
        try:
            value = self.read()
        except Exception:  # noqa: BLE001 - a failing reader drops only its gauge
            return []
        if value is None:
            return []
        if isinstance(value, Mapping):
            return [
                f"{self.name}{_labels(self.labels, k)} {_number(v)}"
                for k, v in sorted(value.items())
            ]
        return [f"{self.name} {_number(value)}"]


class Registry:
    """The metrics of one process."""

    def __init__(self) -> None:
        self._metrics: dict[str, _Metric] = {}

    def register[M: _Metric](self, metric: M) -> M:
        if metric.name in self._metrics:
            raise LabelError(f"{metric.name} is registered twice")
        self._metrics[metric.name] = metric
        return metric

    def counter(self, name: str, help_text: str, labels: Iterable[str] = ()) -> Counter:
        return self.register(Counter(name, help_text, tuple(labels)))

    def histogram(self, name: str, help_text: str, labels: Iterable[str] = ()) -> Histogram:
        return self.register(Histogram(name, help_text, tuple(labels)))

    def gauge(
        self,
        name: str,
        help_text: str,
        read: Callable[[], Mapping[tuple[str, ...], float] | float | None],
        labels: Iterable[str] = (),
        *,
        monotonic: bool = False,
    ) -> Gauge:
        return self.register(Gauge(name, help_text, tuple(labels), read, monotonic))

    @property
    def metrics(self) -> tuple[_Metric, ...]:
        return tuple(self._metrics.values())

    def render(self) -> str:
        lines: list[str] = []
        for metric in self._metrics.values():
            lines += metric.header()
            lines += metric.samples()
        return "\n".join(lines) + "\n"


CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
AsgiApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def _route_template(scope: Scope, prefixes: Sequence[str] = ()) -> str:
    """The template of the matched route; ``unmatched`` when none matched.

    FastAPI records the matched route in the scope; a route of an included
    router carries only its own part of the path, so the static router
    ``prefixes`` the service names are put in front when the request path
    shows them. For plain Starlette applications the routes are matched
    again (cheap; only paths, no I/O). The result never contains a value
    from the concrete path.
    """
    route = scope.get("route")
    path = getattr(route, "path_format", None) or getattr(route, "path", None)
    if isinstance(path, str) and path:
        concrete = str(scope.get("path", ""))
        regex = getattr(route, "path_regex", None)
        if regex is not None and not regex.match(concrete):
            for prefix in prefixes:
                if concrete.startswith(prefix) and regex.match(concrete[len(prefix) :]):
                    return f"{prefix}{path}"
        return path
    app = scope.get("app")
    for candidate in getattr(app, "routes", ()) or ():
        matches = getattr(candidate, "matches", None)
        if matches is None:
            continue
        try:
            match, _ = matches(scope)
        except Exception:  # noqa: BLE001, S112 - a route that cannot match is skipped
            continue
        if getattr(match, "value", 0) == 2:  # noqa: PLR2004 - starlette Match.FULL
            template = getattr(candidate, "path_format", None) or getattr(candidate, "path", "")
            if hasattr(candidate, "routes"):  # a mount: the rest of the path is not a label
                template = f"{template}/{{path}}"
            return template or "unmatched"
    return "unmatched"


class HttpMetrics:
    """Pure ASGI middleware: requests and latency per route template, method, status class."""

    def __init__(self, app: AsgiApp, *, registry: Registry, prefixes: Sequence[str] = ()) -> None:
        self._app = app
        #: Static prefixes of included routers, longest first.
        self._prefixes = tuple(sorted(prefixes, key=len, reverse=True))
        found = {m.name: m for m in registry.metrics}
        requests = found.get("papaia_studio_http_requests_total")
        duration = found.get("papaia_studio_http_request_duration_seconds")
        self._requests = (
            requests
            if isinstance(requests, Counter)
            else registry.counter(
                "papaia_studio_http_requests_total",
                "HTTP requests by route template, method and status class.",
                ("route", "method", "status_class"),
            )
        )
        self._duration = (
            duration
            if isinstance(duration, Histogram)
            else registry.histogram(
                "papaia_studio_http_request_duration_seconds",
                "HTTP request latency by route template and method.",
                ("route", "method"),
            )
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def record(message: MutableMapping[str, Any]) -> None:
            nonlocal status
            if message.get("type") == "http.response.start":
                status = int(message.get("status", 500))
            await send(message)

        try:
            await self._app(scope, receive, record)
        finally:
            method = str(scope.get("method", "GET")).upper()
            method = method if method in _METHODS else "OTHER"
            route = _route_template(scope, self._prefixes)
            self._requests.inc(route=route, method=method, status_class=f"{status // 100}xx")
            self._duration.observe(time.perf_counter() - started, route=route, method=method)


def metrics_endpoint_allowed(
    authorization: str | None, token: str | None, *, public_facing: bool
) -> bool:
    """Whether a ``/metrics`` request may be answered (see the module docstring)."""
    if token:
        expected = f"Bearer {token}".encode()
        return hmac.compare_digest((authorization or "").encode(), expected)
    return not public_facing
