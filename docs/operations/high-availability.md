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
| Compose, one host, 1 gateway | 4 vCPU / 8 GB (server) | – | – | not measured; for a laptop limited to 4 vCPU see [below](#laptop-limited-to-4-vcpu-2026-12-26) |
| Compose, one host, 1 gateway | 8 vCPU / 16 GB | – | – | not measured |
| Helm, 3 nodes, 2 gateways + Redis | 3 × 4 vCPU / 8 GB | – | – | not measured |
| Helm, 3 nodes, 3 gateways + autoscaling + Redis | 3 × 8 vCPU / 16 GB | – | – | not measured |

### Laptop measurement (2026-11-16)

Not a sizing row: one developer laptop, not production hardware. It shows where the stack
saturates first and gives the table a reference point, nothing more.

- Host: Apple M3 Max laptop, Docker Desktop (Docker 29.2.1, VM with 16 vCPU / 31 GB), stack
  `deploy/compose` profile `dev`, images built from the working tree of 2026-11-16, fresh volumes,
  six synthetic users, demo connector registered.
- Method: `PROFILE=load` (rises to the peak over 3 minutes, does not hold it), three runs at the passing step, the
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
gateway process was the first limit. The section below shows why, and what removed it. Virtual
users run one iteration per second and more; they are not the same as named people of an
organisation.

### Laptop limited to 4 vCPU (2026-12-26)

Not a sizing row either: the processor is a laptop's, and other work ran on the machine.

- Host: Apple M6 laptop, Docker Desktop (Docker 29.9.3, VM with 12 vCPU / 15.4 GiB), stack
  `deploy/compose` profile `dev`, images built from the 0.3.0 release branch.
- Limit: every container of the stack had `cpuset: "0-3"`, so together they had 4 vCPU; the
  `cpus` limits of the Compose file stayed (gateway 2, control plane 1). The memory limits of the
  running services add up to 5.4 GiB; about 1.6 GiB were used. k6 ran on the other 8 vCPU. Containers of other
  projects could also use the 4 vCPU.
- "Before" is the release branch, "after" the same with one change: the gateway no longer reads the
  trusted root certificates again for every connector call.
- "Apps" is the number of published apps during the run. Up to 40 virtual users share 6 development
  users, from 50 on 13 (`LOADTEST_USERS`), because of the rate limit per person.

`PROFILE=load` rises to the peak and leaves it at once, so its p95 covers the whole rise:

| Gateway | Peak virtual users | Apps | RPC p95 | API p95 | Error rate | Load average of the host | Result |
|---|---|---|---|---|---|---|---|
| before | 30 (3 runs) | 12–36 | 300 ms (262 / 300 / 320) | 133 ms (129 / 133 / 146) | 0 % | 2.3–14.9 | pass |
| before | 40 (2 runs) | 6, 18 | 397 and 622 ms | 160 and 319 ms | 0 and 0.03 % | 3.8–13.2 | one **fails** RPC p95 |
| after | 30 (1 run) | 48 | 42 ms | 64 ms | 0 % | 1.9–3.4 | pass |
| after | 40 (1 run) | 42 | 61 ms | 86 ms | 0 % | 2.3–5.1 | pass |
| after | 90 (3 runs) | 45–50 | 161 ms (158 / 161 / 166) | 399 ms (365 / 399 / 411) | 0 % | 2.6–6.5 | pass |
| after | 100 (2 runs) | 45, 58 | 173 and 149 ms | 404 and 641 ms | 0 % | 2.3–7.4 | one **fails** API p95 |

`PROFILE=hold` stays at the peak for four of five minutes and is the harder and more useful figure:

| Gateway | Virtual users | Apps | RPC p95 | API p95 | Requests/s | Error rate | Load average of the host | Result |
|---|---|---|---|---|---|---|---|---|
| after | 60 (1 run) | 45 | 192 ms | 387 ms | 186 | 0.02 % | 3.6–7.0 | pass |
| after | 70 (2 runs) | 45 | 174 and 183 ms | 348 and 481 ms | 224 and 208 | 0 and 0.06 % | 3.7–6.7 | pass, close to the limit |
| after | 80 (1 run) | 45 | 236 ms | 532 ms | 216 | 0.15 % | 3.6–6.3 | **fails** API p95 |

There is no reliable `hold` figure for "before" and only two runs at 70, one short of the method.
The few errors that were looked into were `429` answers of the overload guard: for a moment too
many requests waited for one of the gateway's ten database connections.

**What took the time.** A profile of the gateway at 30 virtual users showed 51 % of all samples in
one place: `data.call` made a new HTTP client per call, and every new client read the system's root
certificates from disk (about 12 ms of CPU, also for plain `http://` connectors). The gateway runs
on one event loop, so every other request waited as well. The roots are now read at most once a
minute. No check changed: every call still opens its own session to the connector, compares the
tool with its pin and passes the policy.

**What was the limit after that.** The control plane, also one process with one core, reached its
limit together with the gateway. Its largest part was `GET /api/v1/apps/catalog`: each request read
and checked the manifests of all published apps of the organisation. With about 100 apps instead of
45, `PROFILE=load` failed at 80 virtual users (API p95 573 ms) and passed at 70 (426 ms).

A published version never changes, so its manifest is now parsed once per process (the 2000 most
recently used versions stay in memory, about 8 KiB each for the manifests of the templates). Who may
see an app, owners, shares, state and reviews are still read for each request. Measured without
Docker in one process on the same laptop (test client, local PostgreSQL 16, manifests of the 14 app
templates, half of the apps visible, page size 200; no other request at the same time):

| Published apps | CPU per catalog request before | after | Requests per CPU second before | after |
|---|---|---|---|---|
| 100 | 19.0 ms | 3.3 ms | 53 | 307 |
| 500 | 57.0 ms | 10.7 ms | 18 | 94 |

**The tables above were measured before this change.** How many virtual users the stack holds with it
has not been measured.

**What the figures do not cover:** language models, reading documents, speech, real connectors and
data sources (the demo connector answers from memory), file downloads, large tables, a server's
processor, disk and network, and more than about 100 apps.

### More than one gateway on a Compose host

Not offered: no measurement shows yet that a second gateway helps on one host. The chart runs several
gateways with Redis. What several gateways need:

- Without `PAPAIA_STUDIO_REDIS_URL` every rate limit counts once per gateway. The add-on ships no Redis.
- Gateways that start at the same moment on an empty key volume take turns under a database lock, so
  that they share one first signing key.
- The address for a notice by mail comes from the person's running session when this gateway has not
  seen the person itself. Without a running session the notice takes the fallback channel, as before.
- A burst of refusals is counted per gateway, so the security event comes later. This also applies to
  several gateways on Kubernetes.

Budgets, sessions, frames, data volumes, one-time tokens, usage counts and retention are kept in
PostgreSQL. This was read in the code, not tested under load with two gateways.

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
