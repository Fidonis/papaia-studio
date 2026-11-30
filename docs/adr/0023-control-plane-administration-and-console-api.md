---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §5, §6, §7, §8, §11, §14; ADR-0008, ADR-0013, ADR-0018, ADR-0019, ADR-0020, ADR-0022
informed: maintainers of the gateway, the console, the CLI and the app-host
---

# Control plane closes the console and CLI gaps and adds an administration API built on the gateway's own policy evaluation

## Context and problem statement

ADR-0018 listed 23 console endpoint functions and the ADR-0013 CLI routes that the
control plane did not serve, and ADR-0019 ran the control plane under a coverage
waiver. Administrators also had no way to answer the central question of the
platform: *can data leave through an app, and who can see what?* The information
flow labels of ADR-0020 existed in the gateway but nothing on the control-plane
side showed or used them.

How does the control plane serve the console, the CLI and administrators without
inventing a second policy engine that could disagree with the gateway?

## Decision drivers

- Every answer about access must come from the same evaluation the gateway runs
  (`papaia_studio_core.policy.evaluate`); a simulator that disagrees with enforcement
  is worse than none.
- No data leaves through an app unnoticed: denials and anomalies are visible,
  flows are registered, kill switches show their impact before they are pulled.
- Configuration as code must be idempotent and reviewable (dry run, diff, trail),
  and changes that grant power need a second person.
- Closed gateway models (`extra=forbid`) are not changed from this side.
- Typed responses everywhere, so the console can later generate its types.

## Considered options

- A. Add the missing routes one by one inside the existing routers.
- B. Group them by audience (runner, builder, operations, administration,
  configuration) in new routers that reuse the services and the core policy
  evaluation, plus new internal routes for what the gateway reports.
- C. Let the console talk to the gateway for access questions.

## Decision outcome

Chosen option: B. It keeps each router small, reuses the typed route functions
(configuration as code calls the same functions as the catalog routes, with the
same checks and trail events), and keeps the gateway the only enforcement point
while the control plane explains its decisions. C would mix the enforcement path
with administrative reads and expose policy internals on the gateway.

### Routes

| Audience | Routes (under `/api/v1`) |
|---|---|
| Runner | `GET /apps/{slug or id}/launch`, `GET /apps/facets`, `GET /apps/similar?purpose=`, `POST|GET /apps/{id}/problem-reports`, `POST /apps/{id}/problem-reports/{rid}:resolve`, `GET /apps?view=mine|catalog|all&slug=&q=` |
| Builder and CLI | `GET /apps/{id}/drafts/current`, `GET /apps/{id}/drafts/{draft}`, `GET /apps/{id}/drafts/{draft}/files[?path=]`, `GET /apps/{id}/drafts/{draft}/files/{path}`, `PUT /apps/{id}/drafts/{draft}/files?path=`, `GET /apps/{id}/drafts/{draft}/bundle`, `POST /apps/{id}/drafts/{draft}/commits` (sha256-verified), `POST /apps/{id}/drafts/{draft}/preview`, `GET /apps/{id}/drafts/{draft}/publish-preview`, `GET /apps/{id}/commits/{sha}/diff`, `POST /apps/{id}/commits/{sha}:restore` |
| Operations | `GET /quotas`, `PUT /quotas/{id}`, `GET /compliance/works-council`, `GET /subjects/requests`, `POST /subjects/requests/{id}:approve|:reject`, `GET /trail/verify`, `GET /qualifications/self`, `POST /quiz/{id}/answers`, `POST /killswitches:preview`, `POST /connectors/{c}/tools/{t}:pin` |
| Administration | `GET /admin/dashboard`, `GET /admin/rbac`, `POST /admin/access-simulations`, `GET /admin/data-flows`, `GET /apps/{id}/data-flows`, `GET /admin/security-events`, `POST /admin/security-events/{id}:acknowledge`, `GET /admin/anomalies`, `GET|PUT /admin/settings`, `POST /admin/settings/preset`, `GET /admin/users`, `GET /admin/users/{sub}`, `POST /admin/users/{sub}/qualifications`, `POST /admin/users/{sub}/qualifications/{id}:revoke` |
| Configuration | `PUT /config/{collection}/{name}?dry_run=`, `GET /config/{collection}`, `GET /config-changes`, `POST /config-changes/{id}:approve|:reject` |
| Gateway (internal) | `POST /internal/v1/tenants/{t}/security-events`, `POST /internal/v1/tenants/{t}/flow-observations`, `GET /internal/v1/tenants/{t}/role-mappings`, `GET /internal/v1/tenants/{t}/builder-clients`, `GET /internal/v1/tenants/{t}/previews/{id}`, `POST /internal/v1/launch-descriptors:verify` |

### Access is explained, never decided twice

`services/access.py` loads the cached principal (signature-checked attributes),
the release facts and the catalog, then calls the core `evaluate` for every
scope. The access simulator, the launch descriptor, the RBAC overview and the
data-flow register all use it. Each scope decision carries a rule trace (tenant,
kill switches, visibility, qualification, groups, data class, drift) in the
order the gateway checks them. The simulator is restricted to platform
administrators, the helpdesk and inventory administrators, and writes an
`admin.access_simulated` trail event, because it reveals another person's
effective rights. It makes no call and reads no data.

### Launch descriptor

The launch descriptor names the release, its bundle path on the app-host
(`/a/{tenant}/{digest}/{entry}`), the frame policy (sandbox without
`allow-same-origin`, no network), the granted scopes and the session's label
ceiling. Denied resources appear without a name (spec 5.3). The descriptor is an
HMAC over its security-relevant fields, domain-separated by purpose, valid for
`PAPAIA_STUDIO_CP_LAUNCH_TTL_SECONDS`; the gateway may verify it, but it grants
nothing by itself.

### Information flows

The data-flow register shows, per app, its sources with their classes, its sinks
(LLM models, exports, egress channels, sharing) with the policy for the app's
highest label, and what the gateway observed in the last 30 days. A sink whose
observed class exceeds what the policy allows is a `violation`; one the policy
blocks is `blocked_by_policy`. An unknown class name in a report counts as the
highest class (spec 5.1), so a newer gateway cannot hide a flow by naming a class
this version does not know.

Subject search and export read the ADR-0020 row labels: store tables may carry
`_label` and `_readers` (the gateway's store columns; an earlier draft of this
record named them `_ty_label_class` and `_ty_label_readers`, which no component
writes); the result per table records the highest row label (falling back to
the table's catalog class), and the export strips the label columns, `_tenant`
and `_created_by`. Erasure can start directly (`kind: erasure`) and is
approved or rejected by a second privacy coordinator.

### Security events and anomaly response

The gateway reports denials, sink refusals and anomalies; a `suspicious` problem
report raises one too. High and critical events notify the kill-switch role.
`anomaly.*` events of severity high or critical about an app trigger the
tenant's `anomaly_response`: notify the owners (always), freeze the app, or raise
an app kill switch that a person must confirm. Archived or already-killed apps
are left alone.

### Configuration as code

`PUT /config/{collection}/{name}` validates the document with the typed model,
compares canonical YAML with what is in force and answers `unchanged` (no
write, no trail event), `dry_run` (diff only), `applied`, or
`pending_confirmation` (HTTP 202). Collections that grant power (role mappings,
builder clients, egress targets, clearances) and presets need a second
administrator; four eyes compare identity keys (person, else subject), as for
reviews. Typed collections (connectors, data sources, views, LLM models) are
written through the catalog route functions so the same checks and trail events
apply.

Builder clients are served at their own internal route instead of in the policy
bundle: the gateway's `PolicyBundle` is closed and has no member for them. The
bundle's existing members `budgets`, `egress_targets` and `clearances` are now
filled from quotas and configuration documents.

### Coverage

The waiver of ADR-0019 ends: the control plane measures 86 % and its floor in
`scripts/coverage-floor.sh` is 85 %. The earlier figure was partly a measurement
error; SQLAlchemy's asyncio layer runs ORM code in greenlets, which coverage now
traces (`concurrency = ["greenlet", "thread"]` in `pyproject.toml`).

### Consequences

- Good: the console's route contract has a single remaining gap (`builderChat`,
  served by the gateway).
- Good: administrators can see who can reach which data, simulate a person's
  access, see where data flows and what was refused, and preview a kill switch's
  impact before pulling it.
- Good: configuration can be applied repeatedly from a repository without noise
  in the trail.
- Bad: the gateway must report security events, flow observations, LLM token
  usage and observed tool definitions, and must write the label columns, before
  the register and the anomaly response show real traffic.
- Neutral: daily row budgets in the tenant settings are enforced by the gateway;
  the control plane only stores them.

### Confirmation

- `services/control-plane/tests/test_console_routes.py` and
  `test_admin_and_flows.py` cover the routes above against a real PostgreSQL.
- `apps/console/test/contract.test.ts` fails if a console endpoint has no route.
- `test_consumer_contracts.py` validates the policy bundle with the gateway's
  closed model.
- `make test-py` enforces the 85 % floor.

## Pros and cons of the options

### A. Routes inside the existing routers

- Good, because fewer files.
- Bad, because the apps and catalog routers would mix four audiences and grow
  beyond review size.

### B. Routers by audience on shared services

- Good, because each router has one audience and one set of role checks.
- Good, because every access answer comes from the core evaluation.
- Bad, because some routes call functions of other routers (configuration as
  code reuses catalog routes), which couples them.

### C. Access questions answered by the gateway

- Good, because the answer is by construction the enforced one.
- Bad, because administrative reads would run on the enforcement path and the
  gateway would expose policy internals.

## More information

Deferred:

- Typed response models for the internal gateway routes that still return plain
  documents (policy bundle, resolve, store schema, usage, drift).
- Tool pins as configuration documents (pins stay on `/connectors/{c}/tools`).
- Recording a works-council objection through the API.
- A dedicated administration view of the review queue (`/reviews` serves it).
