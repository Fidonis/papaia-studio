# Runbook: error budget burn

Alerts `PapaiaStudioErrorBudgetBurnFast`, `…Medium` (page) and `…Slow`, `…Steady` (ticket) from
`deploy/monitoring/prometheus-rules.yaml` ([ADR-0069](../../adr/0069-metrics-slo-and-tracing.md)).
The gateway answers more server errors (`5xx`) than the objective of 99.95 % allows.

## Check

1. Which routes fail: `sum by (route, status_class) (rate(papaia_studio_http_requests_total{job="papaia-studio-gateway",status_class="5xx"}[15m]))`.
2. Readiness of every service (`/readyz`); a `503 draining` during a rolling update is expected.
3. Database: `papaia_studio_db_pool_waiting` and the logs for `lock_timeout` or
   `statement_timeout` (ADR-0067). A migration that cannot get its lock names itself in the log.
4. Control plane: `papaia_studio_http_requests_total{job="papaia-studio-control-plane",status_class="5xx"}`.
5. Follow one failing request across services by its `request_id` or `trace_id` in the logs.

## Act

* A release caused it: roll back (docs/operations/upgrades.md).
* The database is the bottleneck: see [overload.md](overload.md).
* A connector or model backend fails: these answer `502`/`504` per call; switch the connector or
  model alias off in the catalog if it keeps failing.

Close the ticket alerts after the cause is known; they need no immediate action.
