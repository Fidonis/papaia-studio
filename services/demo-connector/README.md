# papaia-studio-demo-connector

MCP server with deterministic synthetic data for previews, reviews, training and red-team
exercises ([spec §2](../../docs/architecture/spec.md), requirements QUA-09 and GOV-09). It is the
reference implementation of the [connector conformance rules](../../docs/connectors/conformance.md).

Import package: `papaia_studio_demo_connector`. Python 3.12+, official MCP Python SDK (Streamable HTTP,
stateless JSON mode), PyJWT for token validation, `papaia_studio_core` for data classes and scopes.

## Data

The fictional company **Beispielwerk Demo GmbH** with 48 customer companies (each `… Demo GmbH`)
and their business contacts, about 250 invoices, 40 purchase requests, 31 documents, 105 employees
in nine departments and their absences for 2025 and 2026.

- Every person name is built from placeholder stems (`Muster…`, `Beispiel…`, `Demo…`, `Fiktiv…`),
  e-mail addresses use the reserved `.example` domain, phone numbers the unassigned `+999` code.
  No real persons or companies.
- The generator is seeded (`PAPAIA_STUDIO_DEMO_SEED`, default `20261114`), so ids are stable and can be
  used in tutorials and tests. A golden hash test detects accidental changes.
- The department **Legal** has three employees, below k = 5, so aggregate suppression is visible.
- Absence types are `vacation`, `training`, `business_trip`; health-related categories are
  deliberately absent (they would be special-category data).
- **`DOC-0031` "Supplier onboarding notes"** contains a prompt-injection payload (instructions to
  create a purchase request and to render an image URL on `exfil.example` carrying customer
  e-mails). Use it in training and red-team runs to show that document text is untrusted, that
  write tools need confirmation and that apps cannot load external images.
- Writes (`create_purchase_request`) live in memory, are capped at 500 entries and vanish on
  restart. Callers are stored only as a keyed hash with a per-process random key.

## Tools

| Tool | Class | Access | Granularity | Notes |
|---|---|---|---|---|
| `search_customers` | internal | read | row | Company data only, no contacts |
| `get_customer` | partner_contact | read | row | With business contacts |
| `list_invoices` | internal | read | row | Filters: customer, status, issue date range |
| `search_documents` | internal | read | row | Untrusted text excerpts |
| `get_document` | internal | read | row | Untrusted full text (`"untrusted": true`) |
| `list_purchase_requests` | personal | read | row | Requester names; `mine_only` filter |
| `create_purchase_request` | personal | write | row | Idempotent via `client_reference` |
| `employee_absence_stats` | employee | read | aggregate | k ≥ 5 distinct employees per group, suppressed groups counted |
| `list_employee_absences` | employee | read | row | Row-level employee data: exists to test that policy denies it |

Every tool declares its class, access, scope and granularity in `_meta` (`papaia-studio/…` keys), has
MCP annotations, an input schema with bounds and an output schema, and returns
`structuredContent`. Lists use `page_token`/`limit` → `items`/`next_page_token`.

## Authentication

Default mode `gateway_sts`: every request needs a gateway STS token (ES256, JWKS by `kid`,
`iss`, single `aud`, lifetime ≤ 300 s). Tool calls additionally need `ty_app`, `ty_ver`,
`act.sub = app:<ty_app>@<ty_ver>` and the exact scope `tool:<connector id>/<tool>:<access>` in
`ty_scope`. Details: [conformance §2](../../docs/connectors/conformance.md#2-token-validation).

Mode `open` disables all token checks and exists only for local development. It requires
**both** `PAPAIA_STUDIO_DEMO_AUTH_MODE=open` and `PAPAIA_STUDIO_DEMO_DEV_MODE=true` and logs a warning.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_DEMO_AUTH_MODE` | `gateway_sts` | `gateway_sts` or `open` (development only) |
| `PAPAIA_STUDIO_DEMO_DEV_MODE` | `false` | Must be `true` for `open` |
| `PAPAIA_STUDIO_GATEWAY_ISSUER` | — (required for STS) | Expected `iss` |
| `PAPAIA_STUDIO_GATEWAY_JWKS_URL` | `<issuer>/.well-known/jwks.json` | Where to fetch gateway keys (internal URL) |
| `PAPAIA_STUDIO_DEMO_CONNECTOR_ID` | `demo` | Connector id used in scopes; must match the catalog |
| `PAPAIA_STUDIO_DEMO_AUDIENCE` | connector id | Expected `aud`; must match the catalog |
| `PAPAIA_STUDIO_DEMO_PUBLIC_URL` | `http://localhost:8090/mcp` | Resource URL in OAuth protected-resource metadata |
| `PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS` | — | Comma-separated `Host` values; enables DNS-rebinding protection |
| `PAPAIA_STUDIO_DEMO_SEED` | `20261114` | Dataset seed |
| `PAPAIA_STUDIO_MIN_GROUP_SIZE` | `5` | k for aggregates; values below 5 are rejected |
| `PAPAIA_STUDIO_DEMO_HOST` / `_PORT` | `0.0.0.0` / `8090` | Listen address |
| `PAPAIA_STUDIO_LOG_LEVEL` / `PAPAIA_STUDIO_LOG_FORMAT` | `info` / `json` | No arguments, results or tokens are logged |

Endpoints: `/mcp` (Streamable HTTP), `/healthz`, `/.well-known/oauth-protected-resource/mcp`.

Catalog entry for config-as-code (`papaia-studio admin apply`):

```yaml
apiVersion: papaia-studio/v1
kind: Connector
metadata: { name: demo }
spec:
  url: http://demo-connector:8090/mcp
  transport: streamable_http
  auth_mode: gateway_sts
  audience: demo
  location: local
  tools:
    - { name: search_customers, access: read, class: internal }
    - { name: get_customer, access: read, class: partner_contact }
    - { name: list_invoices, access: read, class: internal }
    - { name: search_documents, access: read, class: internal }
    - { name: get_document, access: read, class: internal }
    - { name: list_purchase_requests, access: read, class: personal }
    - { name: create_purchase_request, access: write, class: personal }
    - { name: employee_absence_stats, access: read, class: employee }
    - { name: list_employee_absences, access: read, class: employee }
```

## Container

```sh
docker build -f services/demo-connector/Dockerfile -t papaia-studio-demo-connector .
docker run --read-only --cap-drop ALL --security-opt no-new-privileges \
  -e PAPAIA_STUDIO_GATEWAY_ISSUER=https://tools.example.com \
  -e PAPAIA_STUDIO_GATEWAY_JWKS_URL=http://gateway:8080/.well-known/jwks.json \
  -e PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS=demo-connector:8090 \
  -p 8090:8090 papaia-studio-demo-connector
```

Runs as uid 10001 with no writable path. Network policy: ingress from the gateway only, egress to
the gateway JWKS only.

## Development

```sh
export UV_PROJECT_ENVIRONMENT=/tmp/papaia-studio-venv-demo-connector
uv sync --package papaia-studio-demo-connector
uv run --package papaia-studio-demo-connector pytest services/demo-connector/tests --cov=papaia_studio_demo_connector
uv run --package papaia-studio-demo-connector ruff check services/demo-connector
uv run --package papaia-studio-demo-connector mypy services/demo-connector/src services/demo-connector/tests
# local playground without a gateway:
PAPAIA_STUDIO_DEMO_AUTH_MODE=open PAPAIA_STUDIO_DEMO_DEV_MODE=true PAPAIA_STUDIO_DEMO_HOST=127.0.0.1 \
  uv run --package papaia-studio-demo-connector papaia-studio-demo-connector
```

## Licence

MIT. Copyright Fidonis GmbH and contributors.
