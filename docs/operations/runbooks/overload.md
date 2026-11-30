# Runbook: overload

Alert `PapaiaStudioShedding`: the gateway answered `429` with the reason `overloaded` for ten
minutes ([ADR-0067](../../adr/0067-database-resilience-drain-and-load-shedding.md)).

## Check

1. Reason: `sum by (reason) (rate(papaia_studio_overload_shed_total[5m]))`. `in_flight`: too many
   requests on one replica; `db_waiting`: the database pool is the bottleneck.
2. Database load and long statements (`pg_stat_activity`); locks held by a migration.

## Act

* Add a gateway replica (`in_flight`) or raise the pool and check the database (`db_waiting`).
* Raise `PAPAIA_STUDIO_OVERLOAD_MAX_IN_FLIGHT` only when the replica has headroom; the guard
  protects the database, switching it off moves the failure there.
