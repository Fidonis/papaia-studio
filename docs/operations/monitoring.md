# Monitoring

papaia Studio exposes health endpoints and structured logs without user-identifying labels (OPS-05).
Monitoring must not become employee monitoring: never add user ids as log fields or metric labels.

## Health endpoints

| Component | Liveness | Readiness |
|---|---|---|
| gateway | `/healthz` | `/readyz` (database, control plane, kill-switch version fresh) |
| control-plane | `/healthz` | `/readyz` (database, migrations current) |
| app-host | `/healthz` | `/readyz` (bundle store readable) |
| builder-mcp | `/healthz` | `/readyz` (not draining) |

Every readiness probe answers `503` with `draining` once the process received its first stop
signal; the listener closes `PAPAIA_STUDIO_DRAIN_DELAY_S` (5 s) later and requests in flight
finish within `PAPAIA_STUDIO_SHUTDOWN_TIMEOUT_S` (20 s). The add-on and the Compose stack give
these services `stop_grace_period: 30s`, the Helm chart `terminationGracePeriodSeconds: 30`
([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)).

The gateway reports *not ready* if it cannot refresh the kill-switch version for longer than
10 seconds; it fails closed rather than serving with stale kill-switch state.

## Metrics (Prometheus)

Every service serves `/metrics` ([ADR-0069](../adr/0069-metrics-slo-and-tracing.md)). It is off
until you set a token; without one, gateway, app-host and builder answer `404`, and **the
availability alerts have no data and stay silent**.

1. Set the token (`openssl rand -hex 32`):
   - Compose stack and add-on: `PAPAIA_STUDIO_METRICS_TOKEN` in `.env`. It applies to all four services,
     the control plane included. Create the containers again afterwards (`docker compose up -d`,
     `papaia-ctl addon start papaia-studio`).
   - Helm: `PAPAIA_STUDIO_METRICS_TOKEN` through `extraEnv` of gateway, app-host and builder, and
     `PAPAIA_STUDIO_CP_METRICS_TOKEN` through that of the control plane.
2. The services publish no port. Connect Prometheus to their Compose network, or allow it in the
   network policies.
3. Scrape with `Authorization: Bearer <token>` and name the gateway's job `papaia-studio-gateway`.
4. Check it: the target of the gateway is up, and `papaia_studio_http_requests_total` has values.

| Metric | Labels | Service |
|---|---|---|
| `papaia_studio_http_requests_total` | route (template), method, status_class | all |
| `papaia_studio_http_request_duration_seconds` (histogram) | route, method | all |
| `papaia_studio_overload_in_flight`, `papaia_studio_overload_shed_total` | reason | gateway |
| `papaia_studio_db_pool_waiting` | — | gateway |
| `papaia_studio_speech_requests_total` | outcome (`recognised`, `refused`, `failed`) | gateway |
| `papaia_studio_trail_export_backlog_events`, `_events_total`, `_failures_total`, `_last_success_timestamp_seconds` | — | control plane |

Labels never carry a person, tenant, app or concrete path. Load the alert rules from
`deploy/monitoring/prometheus-rules.yaml`: burn-rate alerts on the 99.95 % objective, latency,
shedding and the trail export, each with a runbook in [runbooks/](runbooks/).

## Logs

- All Python components log JSON lines to stdout (`PAPAIA_STUDIO_LOG_FORMAT=json`, control plane
  `PAPAIA_STUDIO_CP_LOG_FORMAT=json`). Each line carries `ts`, `level`, `logger`, `msg` and the
  `request_id` of the request it belongs to. The gateway generates the id and ignores one sent by
  the browser; it forwards it as `X-Request-Id` to the control plane and connectors, which reuse
  it, so one id follows a call through every component. A W3C `traceparent` travels the same way
  (new at the gateway, adopted by the control plane); log lines carry its `trace_id`.
- Exceptions are logged with their type and location only, never with their message or traceback,
  because messages can contain payload fragments. The web servers' own access logs are switched
  off; the gateway's pseudonymous access log replaces them.
- Application logs never contain payloads, tokens or arguments.
- Governance trail, access log and security events are exported separately via syslog (RFC 5424),
  JSON lines or OpenTelemetry logs ([security-model.md](../security/security-model.md#logging-classes)).

## Trail anchor

The control plane exports a daily anchor (latest hash per tenant) to syslog/SIEM. Monitor that it
arrives; a missing anchor means tampering cannot be detected for that day. Chain verification
against exported anchors runs on control-plane start. On demand, `GET /api/v1/trail:verify` checks the
chain (roles `auditor`, `dpo_reader`, `iso_breakglass`, `platform_admin`; not in the papaia stack, where the
suite's audit module holds the rows).

## SIEM integration

Tested formats: syslog RFC 5424 and JSON lines; OpenTelemetry logs for collectors.

The governance trail itself reaches the SIEM through the control plane's at-least-once export
(`PAPAIA_STUDIO_CP_SIEM_URL`, ADR-0068): batches of `papaia.trail/1` over HTTPS with mTLS, sent
again until acknowledged. Alert when `papaia_studio_trail_export_backlog_events` keeps growing or
`papaia_studio_trail_export_last_success_timestamp_seconds` is older than 15 minutes; the control
plane serves both on `/metrics` (internal port only). Suggested
correlation rules: deny bursts per app, kill-switch events, break-glass events, `schema_drift`
denies, egress denies. Per-pseudonym rules use only absolute thresholds (LOG-05).
