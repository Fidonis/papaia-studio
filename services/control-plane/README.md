# papaia-studio-control-plane

The control plane is the system of record for papaia Studio. It handles:

- the app registry
- drafts and commits
- immutable releases
- reviews with separation of duties
- qualifications
- the inventory (including legacy tools)
- ownership lifecycle (SCIM)
- the connector, view and LLM catalogs
- kill switches
- presets and policies
- the hash-chained governance trail
- data-subject requests
- the administration API: RBAC overview, access simulator, data-flow register,
  security events and anomaly response, tenant settings, users, quotas
- configuration as code with server-side dry run and diff

The binding requirements are in [spec §6–§8](../../docs/architecture/spec.md). The decisions
that the specification left open are recorded in [ADR-0017](../../docs/adr/0017-control-plane-implementation-refinements.md);
the console, CLI and administration routes in [ADR-0023](../../docs/adr/0023-control-plane-administration-and-console-api.md).

Import package: `papaia_studio_control_plane`. Entry point: `papaia-studio-control-plane [serve|migrate|openapi]`.

## Architecture

- **Database.** FastAPI and SQLAlchemy 2 (async, asyncpg) on PostgreSQL 15 or later. Every table
  carries `tenant_id`. Alembic migrations ship inside the package and are forward-only. `serve`
  applies them under an advisory lock unless `PAPAIA_STUDIO_CP_RUN_MIGRATIONS=false`.
- **Storage.** App sources live in one bare git repository per app, under `PAPAIA_STUDIO_CP_GIT_ROOT`.
  Commit authors are trail pseudonyms, never names. Releases are content-addressed bundles, stored
  read-only under `PAPAIA_STUDIO_CP_BUNDLE_ROOT/<tenant>/<sha256>` together with their SBOM.
- **Trail.** The governance trail is append-only, which database triggers enforce. Each event
  carries `prev_hash` and `hash`, and actors appear as keyed pseudonyms. The pseudonym-to-person
  mapping is encrypted, and only the ISO break-glass role can re-identify a pseudonym. Every
  re-identification is itself recorded in the trail and notified.
- **Scheduler.** Background jobs run on the leader only, elected with `pg_try_advisory_lock`. Each
  job runs in its own transaction, so replicas can be scaled freely. The jobs are:
  - qualification lapse
  - handover expiry
  - recertification
  - inactivity
  - review SLA
  - kill-switch escalation
  - trail anchoring
  - idempotency purge

## APIs

The full machine-readable contract is [`openapi.json`](openapi.json). A test fails when the
committed file is stale. To regenerate it, run
`uv run --package papaia-studio-control-plane python services/control-plane/scripts/export_openapi.py`.

### Public API (`/api/v1`)

The public API is reached through the gateway. Every request carries `X-Papaia-Studio-Principal`, an
ES256 JWT signed by the gateway and verified against `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL` (or `_FILE`).

**Conventions** ([ADR-0015](../../docs/adr/0015-console-api-conventions.md)):

- Errors are RFC 9457 problem documents.
- Lists are paginated with `limit`, `page_token` and `next_page_token`, oldest first;
  `order=desc` reads them newest first (a token only continues the order it came from).
- `Idempotency-Key` makes any `POST` safely repeatable. A replayed response carries
  `Idempotent-Replayed: true`.

**Endpoints:**

| Area | Endpoints |
|---|---|
| Apps | `/apps` (`view=mine|catalog|all`, `slug`, `q`), `/apps/{id}`, drafts, commits, files, releases, `:promote`, `:rollback`, `:withdraw`, `:fork`, owners, freeze |
| Runner | `/apps/{slug}/launch` (signed launch descriptor), `/apps/facets`, `/apps/similar`, `/apps/{id}/problem-reports` |
| Builder | `/apps/{id}/drafts/{draft}` (`current` = `main`), `/files`, `/bundle`, `/commits`, `/preview`, `/publish-preview`, `/apps/{id}/commits/{sha}/diff`, `:restore` |
| Reviews | `/reviews`, `/reviews/{id}`, `/diff`, `:claim`, `:approve`, `:reject`, `:delegate` |
| People | `/me`, `/notifications`, `/qualifications/me`, `/qualifications/self`, `/qualifications:import`, `/qualifications:import-csv`, `/quiz`, `/quiz/{id}/answers` |
| Inventory | `/inventory`, `/legacy-tools`, `/owners`, `/handover-tasks`, `/recertifications` |
| Catalog | `/connectors`, `/connectors/{name}/tools`, `/connectors/{name}/drift`, `/data-sources`, `/views`, `/llm-models` |
| Governance | `/killswitches`, `/presets`, `/policies` (four eyes), `/trail`, `/trail:verify`, `/trail/export`, `/trail:reidentify` |
| Compliance | `/exports/inventory`, `/exports/vvt`, `/reports/metrics` (k ≥ 5), `/subjects/search`, `/subjects/erase`, `/subjects/requests` (`:approve`, `:reject`), `/compliance/works-council`, `/trail/verify` |
| Operations | `/quotas`, `/killswitches:preview`, `/killswitches:targets` (names and ids for the role `killswitch`), `/connectors/{c}/tools/{t}:pin` |
| Administration | `/admin/dashboard`, `/admin/rbac`, `/admin/access-simulations`, `/admin/data-flows`, `/apps/{id}/data-flows`, `/admin/security-events`, `/admin/anomalies`, `/admin/settings`, `/admin/users` |
| Configuration | `PUT /config/{collection}/{name}?dry_run=`, `GET /config/{collection}`, `/config-changes` (four eyes) |

### Internal API (`/internal/v1`)

The gateway and the app-host call the internal API. Callers authenticate with
`Authorization: Bearer <PAPAIA_STUDIO_CP_INTERNAL_SECRET>`, or with an mTLS client-certificate
fingerprint when `PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE=mtls_header`.

| Endpoint | Consumer | Contract |
|---|---|---|
| `GET /killswitch/version` | gateway, app-host | `{version, policy_version}`, polled every second |
| `GET /killswitch` | gateway | Active switches |
| `GET /killswitch/releases` | app-host | Killed tenants and bundle digests |
| `GET /policy-bundle?tenant=` | gateway | Preset, connectors, data sources, views, LLM aliases, budgets, egress targets, clearances |
| `GET /releases/resolve?tenant=&slug=&release=` | gateway | Release document, after a visibility check for the user in `X-Papaia-Studio-Principal` |
| `POST /drift-reports` | gateway | Tool-definition drift against a pin |
| `GET /tenants/{t}/apps/{id}/store-schema` | app-host | Store tables of the current release |
| `POST /tenants/{t}/usage` | app-host | Daily usage aggregates (they feed inactivity detection and quotas) |
| `POST /tenants/{t}/security-events` | gateway | Denials, sink refusals, anomalies (pseudonymous, no payloads) |
| `POST /tenants/{t}/flow-observations` | gateway | Daily counts per app, sink and source class |
| `GET /tenants/{t}/role-mappings` | gateway | Approved IdP group to role mappings |
| `GET /tenants/{t}/builder-clients` | gateway | Approved builder client registrations |
| `GET /tenants/{t}/previews/{id}` | gateway | Builder preview (demo data only) |
| `POST /launch-descriptors:verify` | gateway | Checks a launch descriptor's signature and expiry |

The contracts are defined in [ADR-0012](../../docs/adr/0012-app-host-kill-list-and-revalidation.md),
[ADR-0016](../../docs/adr/0016-gateway-implementation-refinements.md) and ADR-0017.
`tests/test_consumer_contracts.py` validates the responses against the consumers' own closed models
when those packages are installed.

### SCIM 2.0 (`/scim/v2`)

The SCIM API provides `Users`, `Groups` and `ServiceProviderConfig`. Each tenant has its own bearer
token, set in `PAPAIA_STUDIO_CP_SCIM_TOKENS`. Deactivating or deleting a user triggers the leaver
process: their apps get handover tasks, private apps are archived, and shared apps freeze after the
deadline. A change of department triggers the mover process.

## Configuration

All variables use the prefix `PAPAIA_STUDIO_CP_`. Secrets can be supplied as `<NAME>_FILE`, which points
to a mounted file. The complete table is in
[configuration.md](../../docs/operations/configuration.md#control-plane).

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_CP_DATABASE_URL` | required | `postgresql+asyncpg://…` |
| `PAPAIA_STUDIO_CP_PRINCIPAL_ISSUER` | required | Expected `iss` of the principal assertion |
| `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL` / `_FILE` | one required | The gateway's public keys |
| `PAPAIA_STUDIO_CP_INTERNAL_SECRET` | required in `secret` mode | At least 32 characters |
| `PAPAIA_STUDIO_CP_TRAIL_PSEUDONYM_KEY` | required | Base64, at least 32 bytes |
| `PAPAIA_STUDIO_CP_TRAIL_MAPPING_KEY` | required | Base64, at least 32 bytes. Encrypts the pseudonym mapping |
| `PAPAIA_STUDIO_CP_ATTRIBUTE_SIGNING_KEY` | required | Base64, at least 32 bytes. Signs qualification evidence |
| `PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY` | required | Base64, at least 32 bytes |
| `PAPAIA_STUDIO_CP_SCIM_TOKENS` | none | `tenant=token,…` |
| `PAPAIA_STUDIO_CP_APP_HOST_URL` / `_CONSOLE_URL` | none | Origins for absolute bundle and draft links |
| `PAPAIA_STUDIO_CP_LAUNCH_TTL_SECONDS` | `300` | Lifetime of a launch descriptor |
| `PAPAIA_STUDIO_CP_PREVIEW_TTL_MINUTES` | `60` | Lifetime of a builder preview |

The four keys must all be different.

## Development

```sh
export UV_PROJECT_ENVIRONMENT=/tmp/papaia-studio-venv-control-plane
uv run --package papaia-studio-control-plane pytest services/control-plane/tests
uv run --package papaia-studio-control-plane mypy services/control-plane/src services/control-plane/tests
```

The tests start an ephemeral `postgres:17-alpine` container through the local docker daemon. Each
test gets a fresh database cloned from a migrated template.

To build the image (the build context is the repository root):

```sh
docker build -f services/control-plane/Dockerfile -t papaia-studio-control-plane .
```
