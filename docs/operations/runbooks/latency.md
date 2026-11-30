# Runbook: latency

Alert `PapaiaStudioLatencyHigh`: for 15 minutes, 95 % of gateway requests took longer than 1 s
([ADR-0069](../../adr/0069-metrics-slo-and-tracing.md)).

## Check

1. Slow routes: `histogram_quantile(0.95, sum by (le, route) (rate(papaia_studio_http_request_duration_seconds_bucket{job="papaia-studio-gateway"}[10m])))`.
2. Model and connector calls dominate `/gw/v1/rpc`; compare with the backends' own latency.
3. Requests waiting for a database connection: `papaia_studio_db_pool_waiting`.

## Act

* Raise the pool size or add a replica when the pool is exhausted.
* Lower `PAPAIA_STUDIO_LLM_TIMEOUT` or the connector timeout when one backend hangs.
