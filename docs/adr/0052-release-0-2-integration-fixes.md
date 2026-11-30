---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: backlog-0.2 contract; ADR-0023, ADR-0029, ADR-0035, ADR-0038, ADR-0046, ADR-0048, ADR-0049, ADR-0050, ADR-0051
informed: all component maintainers
---

# Fixes and choices from the release 0.2 integration run

## Context and problem statement

Each component of release 0.2 was built and tested on its own. The integration run put all of
them together on one Compose stack and ran the full-stack suites in three engines, the
exfiltration suite, the accessibility audit, the identity suite with token refresh, and the
rights proof against real Paperless and Qdrant servers. It found defects that no component's
own tests could see, and a few gaps where a choice had to be made. This record lists them so
that the reasons survive.

## Decision outcome

1. **Lock order for the tenant counters.** A request that appended a trail event first (trail
   advisory lock, then the `kill_switch_state` row) and one that bumped the policy version first
   (row, then trail lock) deadlocked when two catalog changes ran in parallel; PostgreSQL aborted
   one and the administrator saw a 500. Both counter bumps now take the tenant's trail lock
   before the row (`lock_tenant_state`). Advisory transaction locks are re-entrant, so the
   later append does not wait on itself. Alternative considered: retry on deadlock. Rejected,
   because a fixed order removes the cause and a retry hides it.
2. **The trail names deputies by pseudonym.** `deputy.added` stored the deputy's subject in
   clear while the actor was pseudonymised. The full-stack check "the trail names nobody"
   caught it. The deputy now goes through the same pseudonym and sealed mapping as the actor.
3. **Drift reports carry the live definition.** The control plane's `:pin` action (ADR-0023)
   accepts a drifted tool's observed definition, but the gateway never sent it, so the action
   always answered `409 definition_not_observed`. The gateway now reports `description`,
   `inputSchema` and `outputSchema` with the drift. The rights proof uses exactly this path to
   pin what the real servers serve.
4. **HTTP refusals of a source are `downstream_denied`.** The MCP SDK (2.x) turns a 401 or 403
   answer into a JSON-RPC error without the status, so the gateway's status check never fired
   and the Qdrant server's refusal read as `unavailable`. The MCP client now records 401/403
   answers with an HTTP response hook. A source that hides what a person may not see
   (Paperless answers `not_found`, as for a missing document) stays `unavailable`: the gateway
   cannot tell hiding from absence, and reading every `not_found` as a refusal would mislabel
   real misses. The rights proof accepts both answers for such a source and proves the right by
   the owner reading the same id.
5. **The identity probe checks the canonical scope.** `ty_scope` is
   `tool:<connector>/<tool>:<access>` (ADR-0046); the probe compared a suffix and refused every
   assertion. It now parses the canonical form.
6. **End-to-end seeding settles four eyes.** On a fresh volume, new connectors, data sources
   and views wait for a second administrator (ADR-0035). The shared `putCatalog` helper
   approves pending changes as the second development administrator and retries while another
   engine's creation is still pending. Without this, the suites only passed on volumes that
   predated four eyes.
7. **Screenshots per locale.** `docs/screenshots/en/` and `docs/screenshots/de/` replace the flat
   folder; German guides embed German screens. A deploy test fails on any missing embedded
   image and on screenshots left in the flat folder.
8. **Integration-built pieces** recorded in their own records: the M5 import routes (ADR-0049),
   the SCIM pass-through at `/scim/v2/` (ADR-0050 item 5), and the refusal of MS SQL
   `encrypt=strict` when a data source is saved (ADR-0051).

### Consequences

- Good: the defects are covered by tests at the level where they occur (lock order and trail
  pseudonym in the control plane, drift definition and HTTP refusals in the gateway), not only end to end.
- Neutral: the rights proof now depends on the drift-accept path; a regression there fails it
  early with a clear message instead of a wall of `schema_drift` denials.
- Open, reported with the release: in the development realm no person holds the platform role
  `team_reviewer` (the realm role is `reviewer`, which the role mapping does not translate), so
  team reviews there rely on Q4 champions; and a Q4 champion, who may decide team reviews,
  cannot be named deputy for `team_reviewer`, because deputies are checked against stored roles
  only. Both need a decision on how qualifications are cached for other people.
