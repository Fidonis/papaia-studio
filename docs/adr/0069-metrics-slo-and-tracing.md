---
status: proposed
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: papaia Flow maintainers (the suite's availability target)
informed: operators of the add-on and of the Helm chart, works councils
---

# Metrics, availability objective and trace context

## Context and problem statement

The suite's availability target is 99.95 % a month for size class L (ADR-0067). papaia Studio had
health probes and logs, but no metrics an operator could alert on, and a request could be followed
across services only by the request id in the logs. Metrics are also a privacy risk: a label with a
person, an app or a concrete path turns a counter into an activity record and lets the number of
series grow without bound.

## Decision drivers

* Alerts on the error budget, not on single errors; few false pages.
* No metric may identify a person or reveal what someone works on (works-council promise).
* No new runtime dependency; the same rules in all four Python services.
* A request can be followed across services with the open W3C standard.

## Decision outcome

### 1. `/metrics` on every service

The gateway, the control plane, the app-host and the builder MCP server serve `/metrics` in the
Prometheus text format, from a small registry in `papaia_studio_core.metrics`:

* `papaia_studio_http_requests_total{route, method, status_class}` and the histogram
  `papaia_studio_http_request_duration_seconds{route, method}` (buckets 5 ms to 30 s) for every
  request, measured outside every other middleware, so shed requests count too.
* Gateway: `papaia_studio_overload_in_flight`, `papaia_studio_overload_shed_total{reason}`,
  `papaia_studio_db_pool_waiting`. Control plane: the trail export (ADR-0068).

`route` is the **route template** (`/api/v1/apps/{app_id}`), never the concrete path; a request
that matches no route is `unmatched`; app bundle paths of the app-host are one template
(`/{bundle}/{path}`). Methods outside the usual set are `OTHER`, status codes are classes (`2xx`).

**Label guard.** Only `route`, `method`, `status_class`, `reason`, `outcome` and `job` are allowed
label names; any other name (`user`, `tenant`, `app`, `path`, …) refuses the registration, and a
metric with more than 2000 series refuses new ones. Tests check every service's output against the
allowed names and that concrete path values never appear.

**Access.** With `PAPAIA_STUDIO_METRICS_TOKEN` (control plane `PAPAIA_STUDIO_CP_METRICS_TOKEN`)
set, only `Authorization: Bearer <token>` reads `/metrics`. Without it, the services that face
browsers or MCP clients (gateway, app-host, builder) answer `404`; the control plane, reachable
only from the internal network, serves it openly. `/metrics` is never shed.

### 2. Availability objective and burn-rate alerts

`deploy/monitoring/prometheus-rules.yaml` defines the objective on the gateway: at most 0.05 % of
requests (without probes and `/metrics`) end in a `5xx`; `429` and other client errors are not
errors of the objective. Multi-window burn-rate alerts:

| Alert | Long / short window | Burn rate | Severity |
|---|---|---|---|
| `PapaiaStudioErrorBudgetBurnFast` | 1 h / 5 min | 14.4 | page |
| `PapaiaStudioErrorBudgetBurnMedium` | 6 h / 30 min | 6 | page |
| `PapaiaStudioErrorBudgetBurnSlow` | 1 d / 2 h | 3 | ticket |
| `PapaiaStudioErrorBudgetBurnSteady` | 3 d / 6 h | 1 | ticket |

Further alerts: 95th percentile above 1 s for 15 minutes, load shedding for ten minutes, trail
export behind for 15 minutes. Every alert links a runbook in `docs/operations/runbooks/`. Size
class M (99.9 %) replaces the budget `0.0005` by `0.001`.

### 3. W3C trace context

The middleware that binds the request id also binds a `traceparent`. Internal services (control
plane) adopt the caller's trace id and add their own span id; the edge services (gateway, builder
MCP server) start a new trace for every request, as they already ignore a browser's request id, so
a browser can neither choose nor join a trace. Outbound HTTP clients of the gateway (control plane,
connectors, model backends) and of the builder add the header through an `httpx` request hook. Log
lines carry `trace_id`. Trace ids are random and carry no user information. Exporting spans is
left to an operator's collector; the services send none.

### Consequences

* Good, because operators page on budget burn, not on single errors, and the alerts name a
  runbook.
* Good, because metrics cannot identify people or apps by construction, checked by tests.
* Bad, because per-app metrics (which app fails) are not available; the pseudonymous access log
  answers that question with its own retention.
* Neutral, because the registry is small and hand-written; a client library could replace it if
  needs grow, keeping the label guard.

### Confirmation

`packages/core/tests/test_metrics.py` (label guard, histogram buckets, route templates, endpoint
access, trace context), the services' `/metrics` tests, and `deploy/tests/test_monitoring_rules.py`
(burn factors and windows against the 99.95 % budget, runbooks exist, rules use exposed metrics and
skip probes).
