---
status: proposed
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: papaia Flow maintainers (the suite's availability target and its operations hardening)
informed: operators of the add-on and of the Helm chart
---

# Database resilience, graceful drain and load shedding

## Context and problem statement

The suite's availability target is 99.95 % a month for size class L (RPO 0, RTO at most two
minutes) and 99.9 % for size class M. papaia Studio loses availability in ways where no component
is down:

* A session waits without limit behind a lock (an `ALTER` of a migration, an app release that
  changes an app table, a manual `LOCK TABLE`); requests pile up behind it.
* A migration that waits for its lock queues every later statement on that table behind it.
* The database URL names one host; after a fail-over, the services keep connecting to the old
  primary, and a database that is still starting makes the services exit.
* The gateway's statement limit existed only as a role setting of the add-on's init script, so
  the Helm chart and external databases had none.

## Decision drivers

* Bounded waits everywhere: a stall costs a bounded time and an error, not an outage.
* Several replicas start at once and must not fight over migrations.
* No new runtime dependency; one rule set shared by both services that use the database.

## Decision outcome

### 1. Time limits of every database session

Every session of the control plane and of the gateway carries `statement_timeout` and
`lock_timeout`:

| Service | Statement limit | Lock limit |
|---|---|---|
| Control plane | `PAPAIA_STUDIO_CP_DATABASE_STATEMENT_TIMEOUT_MS` (30 s; `0` disables) | `PAPAIA_STUDIO_CP_DATABASE_LOCK_TIMEOUT_MS` (5 s) |
| Gateway | `PAPAIA_STUDIO_DATABASE_STATEMENT_TIMEOUT_MS` (30 s, 1 s to 1 h) | `PAPAIA_STUDIO_DATABASE_LOCK_TIMEOUT_MS` (5 s) |

The control plane passes them as asyncpg server settings; the gateway sets them on every new
pooled connection. The lock limit may not exceed the statement limit; an invalid combination
refuses the start. The add-on's role settings stay as a second line.

### 2. Bounded lock waits of migrations, with retry

Migrations first wait for another replica's migration by polling the advisory lock, at most the
migration statement limit (`..._DATABASE_MIGRATION_STATEMENT_TIMEOUT_MS`, 30 min). They then run
with `SET LOCAL statement_timeout` and `SET LOCAL lock_timeout`
(`..._DATABASE_MIGRATION_LOCK_TIMEOUT_MS`, 5 s). A run whose statement does not get its lock is
rolled back (all pending migrations of a service run in one transaction) and retried after half
to all of 1, 2, 4, … s (at most 30 s, random jitter so that replicas drift apart), at most
`..._DATABASE_MIGRATION_ATTEMPTS` times (5). Then the start is refused, and the error names the
migration (control plane: its revision and title; gateway: its step number). The advisory lock is
released in every case.

App-store DDL of the gateway (per-app schemas, columns added on release) runs in the pooled
sessions and therefore under the session lock limit of section 1.

### 3. Several database hosts and reconnect

Both drivers (libpq through psycopg, asyncpg) try the hosts of a multi-host URL in order and
understand `target_session_attrs`. When the URL names more than one host and no session
attribute, the services add `target_session_attrs=read-write`; an attribute the operator chose
stays. At start, the first connection is retried for transient failures (refused, unreachable,
starting up, not yet writable) with jittered, doubling backoff from 0.5 s up to 10 s until
`..._DATABASE_CONNECT_DEADLINE_S` (120 s, the RTO of size class L). A refused login, an unknown
database or a missing privilege is not retried: waiting does not heal it.

### 4. Readiness and graceful drain

The first `SIGTERM` or `SIGINT` marks the gateway, the control plane, the app-host and the builder
MCP server *draining*: `/readyz` answers `503` with `draining`, while the process keeps serving.
After `PAPAIA_STUDIO_DRAIN_DELAY_S` (control plane `PAPAIA_STUDIO_CP_DRAIN_DELAY_S`, 5 s, 0 to
60 s) the listener closes and the requests in flight are finished, at most
`..._SHUTDOWN_TIMEOUT_S` (20 s). A second signal stops at once. The ASGI server would otherwise
take the signal itself and close its listener at once, so a caller still routed to the process
met refused connections; the services therefore take the signal handling over
(`papaia_studio_core.serving`). The Compose files give these services `stop_grace_period: 30s`,
the Helm chart `terminationGracePeriodSeconds: 30`.

The builder MCP server gains `/readyz`. It keeps no state, and every call needs the gateway and
the control plane, whose readiness the orchestrator checks itself; its readiness therefore only
says "not going away". The demo connector (development only) keeps its liveness probe.

### 5. Load shedding

Per-person and per-app rate limits protect against one noisy caller, not against overload of the
whole platform. The gateway therefore sheds globally, in front of every other middleware: while
`PAPAIA_STUDIO_OVERLOAD_MAX_IN_FLIGHT` (512) requests are in flight on the replica, or more than
`PAPAIA_STUDIO_OVERLOAD_MAX_DB_WAITING` (32) requests wait for a pooled database connection, a
new request is answered `429` with `Retry-After` (`PAPAIA_STUDIO_OVERLOAD_RETRY_AFTER_S`, 5 s,
1 to 60 s) before it touches the database. The body is the protocol's `rate_limited` envelope
with the reason code `overloaded`, so the SDK's retry policy and the console's message apply
unchanged. `0` disables a bound; a failed sample of the pool sheds nothing. Health probes,
metrics, the published keys (connectors verify tokens with them) and sign-out are never shed.
Shed requests are counted per reason (`in_flight`, `db_waiting`) and are no error of the
availability objective.

### Consequences

* Good, because a lock or a slow statement costs a bounded time and an error instead of a stalled
  service, migrations no longer block the application behind them, and after a fail-over every
  service finds the new primary.
* Bad, because a statement that legitimately runs longer than 30 s now fails; such work belongs
  in jobs with their own limits. The limits are configurable.
* Good, because a restart or a rolling update no longer cuts requests: the balancer sees the
  failed probe before the listener closes.
* Neutral, because the gateway in development mode without a database is unaffected.

### Confirmation

Tests against a throw-away PostgreSQL: every session reports both limits; a migration blocked by
a table lock is retried and then refused with its name; a migration waits out a short lock held
by another replica; a multi-host URL gains `target_session_attrs=read-write`; unreachable
databases are retried until the deadline, a refused login once only
(`services/*/tests/test_db_resilience.py`, `packages/core/tests/test_dbresilience.py`).
A stop signal turns readiness to `503 draining`, finishes a request in flight and stops after the
delay (`packages/core/tests/test_serving.py`); every service's probe reports draining; the Compose
files and the Helm chart carry the grace periods (`deploy/tests`). The guard sheds above both
bounds, never health or sign-out, and is installed in the gateway
(`services/gateway/tests/test_overload.py`).

## Pros and cons of the options

### Role settings only (`ALTER ROLE … SET`)

* Good, because no code change.
* Bad, because only the add-on's init script sets them; Helm and external databases miss them,
  and they cannot be checked at start.

### Session settings from the services (chosen)

* Good, because every deployment gets them and the start validates them.
* Bad, because two code paths (asyncpg, psycopg); the shared rules live in
  `papaia_studio_core.dbresilience`.

## More information

The limits follow the same rules as the suite's other modules, so an operator configures the
suite one way.
