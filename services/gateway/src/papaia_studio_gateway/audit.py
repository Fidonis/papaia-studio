"""Pseudonymous access log and security events (spec section 7).

**Access log.** One record per decided call, with the user only as a keyed
pseudonym (``HMAC-SHA256(k_pseudo, tenant|sub)``), the app, release, scope,
decision, reason code, result size, latency and a keyed hash of the
arguments. Never payloads, never arguments, never display names.

* Writes, denials, egress and LLM-with-data calls (everything carrying the
  ``log_detail`` obligation or denied) are logged per call.
* Allowed reads are aggregated per tenant/app/release/scope/minute and
  emitted when the minute is over, which keeps the log small and avoids
  per-person activity trails for ordinary reading (works-council requirement).

**Security events.** Deny bursts (many denials for one pseudonym and app in a
short window), kill switches observed, schema drift, CSRF failures,
mismatching app ids from the shell and failed logins. They go to a separate
logger so that operators can route them to the SIEM with a different
retention.

Sinks: JSON lines on stdout (always), RFC 5424 syslog over UDP, TCP or TLS
(``PAPAIA_STUDIO_SYSLOG_TARGET``) and OpenTelemetry logs over OTLP/HTTP JSON
(``PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT``). No vendor telemetry.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import socket
import ssl
import sys
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from papaia_studio_core.pseudonym import Pseudonymizer

__all__ = [
    "ControlPlaneEventSink",
    "control_plane_event",
    "AccessLog",
    "AccessRecord",
    "AuditSink",
    "OtlpSink",
    "SecurityEvents",
    "StdoutSink",
    "SyslogSink",
    "build_sinks",
]

_LOG = logging.getLogger("papaia_studio.gateway.audit")


class AuditSink(Protocol):
    """Receives finished records (``stream`` is ``access`` or ``security``)."""

    def emit(self, stream: str, record: Mapping[str, Any]) -> None:
        """Deliver one record; must not raise."""
        ...


def _now_iso(now: datetime) -> str:
    return now.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class StdoutSink:
    """JSON lines on a text stream (stdout by default)."""

    def __init__(self, stream: Any = None) -> None:
        self._stream = stream if stream is not None else sys.stdout

    def emit(self, stream: str, record: Mapping[str, Any]) -> None:
        """Write one JSON line."""
        line = json.dumps({"log": stream, **record}, separators=(",", ":"), sort_keys=True)
        try:
            self._stream.write(line + "\n")
            self._stream.flush()
        except (OSError, ValueError):  # pragma: no cover - closed stdout
            pass


class SyslogSink:
    """RFC 5424 messages over UDP, TCP (octet counting, RFC 6587) or TLS (RFC 5425).

    Target syntax: ``udp://host:514``, ``tcp://host:601`` or
    ``tcp+tls://host:6514``. Facility is ``local0``; access records use
    severity *informational*, security events *warning*.
    """

    _FACILITY = 16  # local0

    def __init__(
        self, target: str, *, hostname: str | None = None, tls: ssl.SSLContext | None = None
    ) -> None:
        parts = urlsplit(target)
        if parts.scheme not in {"udp", "tcp", "tcp+tls"} or not parts.hostname:
            raise ValueError("syslog target must be udp://, tcp:// or tcp+tls://host:port")
        self._scheme = parts.scheme
        self._address = (parts.hostname, parts.port or (6514 if parts.scheme == "tcp+tls" else 514))
        self._hostname = (hostname or socket.gethostname())[:255] or "-"
        self._sock: socket.socket | None = None
        #: Context of ``tcp+tls`` (private CA, client certificate; ADR-0068).
        self._tls = tls

    def format(self, stream: str, record: Mapping[str, Any], now: datetime) -> bytes:
        """One RFC 5424 message (without transport framing)."""
        severity = 4 if stream == "security" else 6
        pri = self._FACILITY * 8 + severity
        body = json.dumps(record, separators=(",", ":"), sort_keys=True)
        header = f"<{pri}>1 {_now_iso(now)} {self._hostname} papaia-studio-gateway - {stream} -"
        return f"{header} {body}".encode()

    def _connect(self) -> socket.socket:
        if self._sock is not None:
            return self._sock
        if self._scheme == "udp":
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        else:
            sock = socket.create_connection(self._address, timeout=2)
            if self._scheme == "tcp+tls":
                context = self._tls or ssl.create_default_context()
                sock = context.wrap_socket(sock, server_hostname=self._address[0])
        self._sock = sock
        return sock

    def close(self) -> None:
        """Close the socket (reopened on the next message)."""
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.close()
            self._sock = None

    def emit(self, stream: str, record: Mapping[str, Any]) -> None:
        """Send one message; on failure drop it and reconnect next time."""
        message = self.format(stream, record, datetime.now(UTC))
        try:
            sock = self._connect()
            if self._scheme == "udp":
                sock.sendto(message, self._address)
            else:
                sock.sendall(f"{len(message)} ".encode() + message)
        except OSError:
            _LOG.warning("syslog delivery failed")
            self.close()


class OtlpSink:
    """OpenTelemetry logs over OTLP/HTTP with JSON encoding, sent in batches."""

    def __init__(
        self, http: httpx.AsyncClient, endpoint: str, *, flush_interval: float = 2.0
    ) -> None:
        self._http = http
        self._url = endpoint.rstrip("/") + "/v1/logs"
        self._interval = flush_interval
        self._queue: deque[tuple[str, Mapping[str, Any], int]] = deque(maxlen=10_000)
        self._task: asyncio.Task[None] | None = None

    def emit(self, stream: str, record: Mapping[str, Any]) -> None:
        """Queue a record for the next batch."""
        self._queue.append((stream, record, time.time_ns()))

    @staticmethod
    def _value(value: Any) -> dict[str, Any]:
        if isinstance(value, bool):
            return {"boolValue": value}
        if isinstance(value, int):
            return {"intValue": str(value)}
        if isinstance(value, float):
            return {"doubleValue": value}
        if isinstance(value, str):
            return {"stringValue": value}
        return {"stringValue": json.dumps(value, separators=(",", ":"), sort_keys=True)}

    def payload(self, batch: list[tuple[str, Mapping[str, Any], int]]) -> dict[str, Any]:
        """OTLP ``ExportLogsServiceRequest`` for a batch."""
        records = [
            {
                "timeUnixNano": str(ts),
                "severityText": "WARN" if stream == "security" else "INFO",
                "severityNumber": 13 if stream == "security" else 9,
                "body": {"stringValue": stream},
                "attributes": [
                    {"key": f"papaia_studio.{k}", "value": self._value(v)}
                    for k, v in sorted(record.items())
                ],
            }
            for stream, record, ts in batch
        ]
        return {
            "resourceLogs": [
                {
                    "resource": {
                        "attributes": [
                            {
                                "key": "service.name",
                                "value": {"stringValue": "papaia-studio-gateway"},
                            }
                        ]
                    },
                    "scopeLogs": [
                        {"scope": {"name": "papaia_studio.gateway"}, "logRecords": records}
                    ],
                }
            ]
        }

    async def flush(self) -> None:
        """Send everything queued (dropped on failure; logs must not block calls)."""
        if not self._queue:
            return
        batch = list(self._queue)
        self._queue.clear()
        try:
            response = await self._http.post(self._url, json=self.payload(batch))
            if response.status_code >= 400:  # noqa: PLR2004
                _LOG.warning("OTLP export rejected", extra={"status": response.status_code})
        except httpx.HTTPError:
            _LOG.warning("OTLP export failed")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            await self.flush()

    def start(self) -> None:
        """Start periodic flushing."""
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="papaia-studio-otlp")

    async def stop(self) -> None:
        """Stop and flush once more."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.flush()


def build_sinks(
    *,
    syslog_target: str | None,
    otlp: OtlpSink | None,
    stdout: AuditSink | None = None,
    tls: ssl.SSLContext | None = None,
) -> list[AuditSink]:
    """Sinks for the configured targets (stdout always first)."""
    sinks: list[AuditSink] = [stdout or StdoutSink()]
    if syslog_target:
        sinks.append(SyslogSink(syslog_target, tls=tls))
    if otlp is not None:
        sinks.append(otlp)
    return sinks


@dataclass(frozen=True, slots=True)
class AccessRecord:
    """One decided call, already pseudonymous."""

    tenant: str
    user: str
    app: str
    release: str
    method: str
    scope: str | None
    decision: str
    reason_code: str
    result_size: int
    latency_ms: int
    arg_hash: str | None
    detail: bool
    obligations: tuple[str, ...] = ()


@dataclass(slots=True)
class _Aggregate:
    calls: int = 0
    result_size: int = 0
    latency_ms_total: int = 0
    latency_ms_max: int = 0


class AccessLog:
    """Routes access records to sinks; aggregates allowed reads per minute."""

    def __init__(
        self,
        sinks: list[AuditSink],
        pseudonymizer: Pseudonymizer,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sinks = sinks
        self._pseudo = pseudonymizer
        self._clock = clock
        self._aggregates: dict[tuple[str, str, str, str, str], _Aggregate] = defaultdict(_Aggregate)

    def pseudonym(self, tenant: str, sub: str) -> str:
        """Pseudonym of a user (never the subject itself)."""
        return self._pseudo.pseudonym(tenant, sub)

    def argument_hash(self, arguments: Mapping[str, Any]) -> str | None:
        """Keyed hash of call arguments (``None`` if they have no canonical form)."""
        try:
            return self._pseudo.argument_hash(arguments)
        except ValueError:
            return None

    def _emit(self, stream: str, record: Mapping[str, Any]) -> None:
        for sink in self._sinks:
            sink.emit(stream, record)

    def record(self, entry: AccessRecord) -> None:
        """Log one call (detailed or aggregated)."""
        now = self._clock()
        if entry.detail or entry.decision != "allow":
            self._emit(
                "access",
                {
                    "ts": _now_iso(now),
                    "tenant": entry.tenant,
                    "user": entry.user,
                    "key_id": self._pseudo.key_id,
                    "app": entry.app,
                    "release": entry.release,
                    "method": entry.method,
                    "scope": entry.scope,
                    "decision": entry.decision,
                    "reason_code": entry.reason_code,
                    "result_size": entry.result_size,
                    "latency_ms": entry.latency_ms,
                    "arg_hash": entry.arg_hash,
                    "obligations": list(entry.obligations),
                },
            )
            return
        minute = now.replace(second=0, microsecond=0).isoformat().replace("+00:00", "Z")
        key = (minute, entry.tenant, entry.app, entry.release, entry.scope or entry.method)
        aggregate = self._aggregates[key]
        aggregate.calls += 1
        aggregate.result_size += entry.result_size
        aggregate.latency_ms_total += entry.latency_ms
        aggregate.latency_ms_max = max(aggregate.latency_ms_max, entry.latency_ms)

    def flush(self, *, force: bool = False) -> int:
        """Emit aggregates of finished minutes (all of them with ``force``)."""
        current = self._clock().replace(second=0, microsecond=0).isoformat().replace("+00:00", "Z")
        emitted = 0
        for key in sorted(self._aggregates):
            minute, tenant, app, release, scope = key
            if minute >= current and not force:
                continue
            aggregate = self._aggregates.pop(key)
            self._emit(
                "access",
                {
                    "ts": minute,
                    "aggregate": "minute",
                    "tenant": tenant,
                    "app": app,
                    "release": release,
                    "scope": scope,
                    "decision": "allow",
                    "calls": aggregate.calls,
                    "result_size": aggregate.result_size,
                    "latency_ms_avg": aggregate.latency_ms_total // max(1, aggregate.calls),
                    "latency_ms_max": aggregate.latency_ms_max,
                },
            )
            emitted += 1
        return emitted


@dataclass(slots=True)
class SecurityEvents:
    """Security events with deny-burst detection."""

    sinks: list[AuditSink]
    burst_threshold: int = 20
    burst_window: float = 60.0
    monotonic: Callable[[], float] = time.monotonic
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    _denies: dict[tuple[str, str, str], deque[float]] = field(default_factory=dict)
    _reported: dict[tuple[str, str, str], float] = field(default_factory=dict)

    def emit(self, kind: str, *, tenant: str | None = None, **fields: Any) -> None:
        """Emit one event; ``fields`` must not contain payloads or subjects."""
        record = {"ts": _now_iso(self.clock()), "event": kind, "tenant": tenant, **fields}
        for sink in self.sinks:
            sink.emit("security", record)

    def observe_deny(self, *, tenant: str, user: str, app: str, reason: str) -> None:
        """Count a denial; emit ``deny_burst`` once per window when the threshold is hit."""
        key = (tenant, user, app)
        now = self.monotonic()
        window = self._denies.setdefault(key, deque())
        window.append(now)
        while window and now - window[0] > self.burst_window:
            window.popleft()
        last = self._reported.get(key)
        if len(window) >= self.burst_threshold and (last is None or now - last > self.burst_window):
            self._reported[key] = now
            self.emit(
                "deny_burst",
                tenant=tenant,
                user=user,
                app=app,
                count=len(window),
                window_s=self.burst_window,
                last_reason=reason,
            )
        if len(self._denies) > 50_000:  # noqa: PLR2004 - memory bound
            self._denies.clear()
            self._reported.clear()


#: Severity per event kind for the control plane's security view; anything
#: not listed is ``info``. ``high`` anomalies trigger the tenant's automatic
#: response there (notify, freeze or kill switch, ADR-0023).
_SEVERITY: dict[str, str] = {
    "anomaly.volume": "high",
    "deny_burst": "high",
    "ifc_frame_replay": "high",
    "ifc_frame_cross_app": "high",
    "oauth_refresh_reuse": "high",
    "app_auto_frozen": "high",
    "ifc_denied": "warn",
    "ifc_frame_unknown": "warn",
    "ifc_frame_missing": "warn",
    "file_infected": "warn",
    "channel_forbidden": "warn",
    "csrf_failure": "warn",
    "app_origin_write": "warn",
    "bearer_rejected": "warn",
    "builder_scope_beyond_ceiling": "warn",
    "builder_proposal_foreign": "warn",
    "admin_forbidden": "warn",
    "schema_drift": "warn",
}
_KIND_ALIASES = {"volume_anomaly": "anomaly.volume"}
_SINK_OF_REASON = {
    "ifc_llm_label": "llm",
    "ifc_export_label": "export",
    "ifc_egress_label": "egress",
    "ifc_egress_restricted": "egress",
    "ifc_egress_target": "egress",
    "ifc_label_above_clearance": "read",
    "ifc_reader_groups_missing": "read",
    "ifc_tool_argument_label": "read",
    "ifc_store_write_down": "store",
    "ifc_store_above_clearance": "store",
}
_PSEUDONYM = re.compile(r"^[0-9a-f]{64}$")
_UUID = re.compile(r"^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$", re.I)


def control_plane_event(record: Mapping[str, Any]) -> dict[str, Any]:
    """Translate a gateway security record into the control plane's event schema.

    Known fields move to their typed slots (pseudonymous actor, app, release,
    reason, sink); everything else becomes a flat ``details`` map of scalar
    values. Plain subject ids never occur in gateway records, and a value that
    does not look like a pseudonym is not sent as one.
    """
    kind = _KIND_ALIASES.get(str(record.get("event")), str(record.get("event")))
    reasons = record.get("reasons")
    reason = (
        reasons[0]
        if isinstance(reasons, list) and reasons
        else record.get("reason") or record.get("last_reason")
    )
    if isinstance(reasons, list):
        reason = next((r for r in reasons if str(r).startswith(("ifc_", "volume_"))), reason)
    event: dict[str, Any] = {
        "occurred_at": record.get("ts"),
        "kind": kind[:64],
        "severity": _SEVERITY.get(kind, "info"),
    }
    if reason:
        event["reason_code"] = str(reason)[:48]
        if str(reason) in _SINK_OF_REASON:
            event["sink"] = _SINK_OF_REASON[str(reason)]
    user = record.get("user")
    if isinstance(user, str) and _PSEUDONYM.match(user):
        event["actor_pseudonym"] = user
    app = record.get("app")
    if isinstance(app, str) and _UUID.match(app):
        event["app_id"] = app
    if isinstance(record.get("release"), str):
        event["release_id"] = str(record["release"])[:128]
    if isinstance(record.get("count"), int) and record["count"] >= 1:
        event["count"] = record["count"]
    skip = {"ts", "event", "tenant", "user", "reasons", "reason", "release", "count"}
    details: dict[str, str | int | bool | None] = {}
    for key, value in record.items():
        if key in skip or len(details) >= 32:  # noqa: PLR2004 - control-plane limit
            continue
        if isinstance(value, list):
            details[key] = ",".join(str(v) for v in value)[:300]
        elif isinstance(value, bool | int) or value is None:
            details[key] = value
        else:
            details[key] = str(value)[:300]
    event["details"] = details
    return event


class ControlPlaneEventSink:
    """Buffers security events and forwards them to the control plane (ADR-0020).

    The administrators' console shows security events next to kill switches,
    so information-flow denials, frame replays, volume anomalies and freezes
    must reach the control plane, not only the log pipeline. Events are
    batched per tenant and sent by :meth:`flush` (a background job); the
    buffer is bounded and drops the oldest events first, because a flood of
    events must never exhaust gateway memory. Events without a tenant stay in
    the log streams only.
    """

    def __init__(self, max_buffer: int = 5_000) -> None:
        self._buffer: deque[Mapping[str, Any]] = deque(maxlen=max_buffer)

    def emit(self, stream: str, record: Mapping[str, Any]) -> None:
        """Queue security events that belong to a tenant."""
        if stream == "security" and record.get("tenant"):
            self._buffer.append(dict(record))

    @property
    def pending(self) -> int:
        """Events waiting to be forwarded."""
        return len(self._buffer)

    async def flush(self, send: Callable[[str, list[dict[str, Any]]], Awaitable[bool]]) -> int:
        """Send queued events per tenant; events of failed tenants are re-queued."""
        batch = list(self._buffer)
        self._buffer.clear()
        by_tenant: dict[str, list[dict[str, Any]]] = {}
        for record in batch:
            by_tenant.setdefault(str(record["tenant"]), []).append(dict(record))
        # Sent in the control plane's schema; the raw records stay queued on failure.
        sent = 0
        for tenant, events in by_tenant.items():
            for start in range(0, len(events), 500):
                chunk = events[start : start + 500]
                if await send(tenant, [control_plane_event(r) for r in chunk]):
                    sent += len(chunk)
                else:
                    self._buffer.extend(chunk)
        return sent
