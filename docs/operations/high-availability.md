# High availability and sizing

A single-host Compose deployment is right for pilots and small organisations. When apps become
part of critical processes (shift handovers, goods receipt, approvals), a failed host stops all of
them, because the gateway fails closed (residual risk R9 in the
[threat model](../security/threat-model.md)). This page is the reference architecture for running
papaia Studio with replicas on Kubernetes (contract §6 C1).

## Topology

```
                 ingress (TLS)  shell host + user-content host
                        │
     ┌──────────────────┼───────────────────────────┐
     ▼                  ▼                           ▼
 console ×2        gateway ×2..n  ◄──── Redis/Valkey (rate limits)
                        │  │
                        │  └──► connectors, data sources, LLM backends
                        ▼
                 control plane ×2  (one job leader)
                        │
       ┌────────────────┼──────────────────┐
       ▼                ▼                  ▼
  PostgreSQL (HA)   shared RWX volume   app-host ×2
                    (bundles, Git)
```

| Component | Replicas | State | What makes replicas safe |
|---|---|---|---|
| Console | 2+ | none | Static files |
| Gateway | 2+ (`gateway.replicas`, optional autoscaling) | sessions, grants, frames, offline receipts in PostgreSQL; rate limits in Redis | Redis is **required** above one replica (the chart refuses otherwise): per-replica limits would multiply every limit by the replica count |
| Control plane | 2 (`controlPlane.replicas`) | PostgreSQL, Git repositories and bundles on the shared volume | Git writes per app take a PostgreSQL advisory lock for the whole commit (one writer per app); the jobs runner runs only on the replica holding the `papaia-studio:jobs` lock, the others retry every 30 s |
| App host | 2+ (`appHost.replicas`) | bundles (read) on the shared volume | Read-only |
| Builder MCP server | 1–2 | none | Stateless |

Every component gets a `PodDisruptionBudget`, and replicas are spread over nodes
(`highAvailability.podAntiAffinity: preferred` by default; `required` refuses to co-locate and needs
as many nodes as replicas). The shared volumes need `ReadWriteMany` (`storage.sharedClass`).

## PostgreSQL

The platform needs one PostgreSQL primary for writes. High availability of PostgreSQL is the
operator's choice; the platform makes no assumption beyond "one writable endpoint":

| Option | Typical failover | Data loss on failover (RPO) | Notes |
|---|---|---|---|
| Kubernetes operator with streaming replication (for example CloudNativePG, Patroni-based operators) | 10–60 s automatic | 0 with synchronous replication, seconds with asynchronous | Point the platform at the operator's read-write service |
| Managed PostgreSQL of a cloud or hosting provider | provider-specific, usually < 2 min | provider-specific | Check the location against your data classes |
| Single instance with backups | manual restore | up to the last backup | Acceptable only without critical apps |

During a failover the gateway answers `unavailable` (fail closed) and the console shows "service not
reachable"; nothing is served from stale state. Sessions survive, because they are in the database.
Plan RTO and RPO with the backup procedure in [backup-restore.md](backup-restore.md).

Without a read-write service in front of the database, list every host in the database URL
(gateway: `postgresql://u:p@db-a:5432,db-b:5432/db`; control plane:
`postgresql+asyncpg://u:p@/db?host=db-a:5432&host=db-b:5432`). The services then prefer the
writable host (`target_session_attrs=read-write`), retry the first connection for up to
`..._DATABASE_CONNECT_DEADLINE_S` (120 s) while the database fails over, and bound every session
with a statement and a lock limit, so a lock held during an incident stalls no replica
([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)).

## Kill switches with replicas

Every gateway replica polls the control plane's kill-switch version every second and applies new
switches and revocations within one poll cycle. With replicas, the time until a kill switch takes
effect everywhere is therefore still **about 2 seconds**: each replica polls independently (every second), and a replica that has not
reached the control plane for longer than the maximum staleness (10 seconds by default) refuses
requests (fail closed). Test it after every topology change: set a kill switch and watch a running app
on each replica stop.

## Redis (Valkey)

Used only for rate limits and short-lived counters shared by gateway replicas; it holds no
sessions and no data. Losing it resets counters (limits apply again from zero); the gateway keeps
working with per-replica limits until it returns and raises a security event. Use the chart's
`redis` (Valkey) or an external instance (`redis.external`) with TLS and a password.

## Sizing

Sizing figures are published **only** from measured runs of the load test in
[`deploy/loadtest/`](../../deploy/loadtest/README.md) (k6: sign-in, catalog, launch, `data.call`
on the demo connector, `store.insert`; thresholds p95 < 500 ms, errors < 0.5 %).

| Topology | Hardware | Peak concurrent users | RPC p95 | Status |
|---|---|---|---|---|
| Compose, one host, 1 gateway | 4 vCPU / 8 GB | – | – | not measured |
| Compose, one host, 1 gateway | 8 vCPU / 16 GB | – | – | not measured |
| Helm, 3 nodes, 2 gateways + Redis | 3 × 4 vCPU / 8 GB | – | – | not measured |
| Helm, 3 nodes, 3 gateways + autoscaling + Redis | 3 × 8 vCPU / 16 GB | – | – | not measured |

### Laptop measurement (2026-11-16)

Not a sizing row: one developer laptop, not production hardware. It shows where the stack
saturates first and gives the table a reference point, nothing more.

- Host: Apple M3 Max laptop, Docker Desktop (Docker 29.2.1, VM with 16 vCPU / 31 GB), stack
  `deploy/compose` profile `dev`, images built from the working tree of 2026-11-16, fresh volumes,
  six synthetic users, demo connector registered.
- Method as below: `PROFILE=load` (peak held 3 minutes), three runs at the passing step, the
  median of the three p95 values; then one step up.

| Peak virtual users | Requests/s | RPC p95 (median of 3) | API p95 (median of 3) | Error rate | Result |
|---|---|---|---|---|---|
| 30 | 52 (51.8–54.4) | 452 ms (418 / 452 / 465) | 300 ms (198 / 300 / 327) | 0 % (one run 0.06 %) | pass |
| 40 | 62 | 559 ms (one run) | 291 ms | 0 % | **fails** RPC p95 < 500 ms |

CPU (100 % = one core) and memory per service in the median 30-user run, sampled every 5 s with
`docker stats`:

| Service | CPU mean | CPU max | Memory max |
|---|---|---|---|
| gateway | 37 % | 91 % | 141 MiB |
| control-plane | 25 % | 67 % | 144 MiB |
| postgres | 11 % | 33 % | 138 MiB |
| keycloak | 2 % | 27 % | 593 MiB |
| demo-connector | 5 % | 21 % | 58 MiB |
| identity-probe, app-host, caddy, mailpit, console | ≤ 2 % | ≤ 16 % | ≤ 45 MiB each |

At 40 users the gateway reached 100 % of one core while the host stayed mostly idle: the single
gateway process is the first limit, so the next step is more gateway replicas (C1), not a bigger
host. Virtual users run one iteration per second and more; they are not the same as named people
of an organisation.

Until a row is measured, the figure in [installation.md](installation.md) (pilot up to 500 people:
4 vCPU, 8 GB) is an estimate. LLM latency is excluded: it depends on the model server, not on the
platform. Report measured rows with stack version, hardware and the k6 summary file.

## Checklist

- [ ] PostgreSQL with a tested failover and backups (restore tested)
- [ ] `gateway.replicas ≥ 2` with Redis, `controlPlane.replicas = 2`, PDBs present
- [ ] Shared `ReadWriteMany` volume for bundles and Git repositories, included in backups
- [ ] Nodes in at least two failure domains (anti-affinity `required` if nodes allow)
- [ ] Kill-switch latency measured on every replica after deployment
- [ ] Load test run on the target topology and the sizing row filled in
