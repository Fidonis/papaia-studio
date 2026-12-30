# papaia Studio — Technical Specification

> Status: Draft 1 · Binding for all components. Changes go through an ADR (`docs/adr/`).

papaia Studio is a self-hosted platform on which employees build, share and run small
internal applications ("apps": dashboards, forms, calculators, assistants) under
central governance. It replaces uncontrolled spreadsheet macros, desktop
databases and ad-hoc web tools with apps that are inventoried, versioned,
reviewed by risk, bound to the qualification of their authors, and that reach
company data only through one policy-enforcing gateway.

It runs standalone with any OpenID Connect provider (Keycloak, Microsoft Entra
ID, Authentik, ZITADEL, ADFS) and ships an add-on bundle for the papAIa stack.

---

## 1. Principles (non-negotiable)

1. **Enforcement, not declaration.** Every permission is enforced in the gateway. App code is untrusted.
2. **No credentials in apps, no IdP token in the browser.** Apps cannot perform network requests at all; they talk to the platform through a `postMessage` bridge.
3. **Effective rights = user rights ∩ app permissions ∩ data-class policy ∩ (author ceiling while unreviewed).**
4. **Every egress channel is its own, classified permission** (LLM, export, web search, workflow webhook, mail).
5. **Risk-based review.** Review depth derives from data class × reach × capabilities. Only capability diffs require a new human review; every change is a new immutable version.
6. **Qualification is a permission dimension.** Author actions are checked server-side against the actor's qualification level on every path (UI, CLI, builder MCP).
7. **Works-council-ready by design.** No content logging; pseudonymous access logs; aggregated usage only (k ≥ 5); break-glass re-identification with notification.
8. **One history.** All changes (UI, CLI, builder) are commits in an internal Git repository per app with the human as author. Publishing is always a human click in the platform UI.
9. **Open formats, no lock-in.** Manifest and SDK protocol are versioned public specs; apps, data, approvals and logs export to open formats.
10. **Multi-tenant data model from day one** (`tenant_id` on every row), even when a deployment runs one tenant.

---

## 2. Components and repository layout

```
papaia-studio/
├── packages/
│   ├── core/            Python lib `papaia_studio_core`: manifest, scopes, data classes, risk, qualification,
│   │                    effective-rights evaluation, presets, capability diff, bundle checks. Pure, no I/O.
│   ├── sdk/             TypeScript `@papaia-studio/sdk`: in-app client (postMessage RPC) + typings
│   ├── cli/             Python `papaia-studio` CLI: init, dev (local runner + mock gateway), check, login, push, versions
│   └── builder-mcp/     Python MCP server for chat clients: drafts, patches, templates, publish *request*
├── services/
│   ├── control-plane/   FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL: registry, versions, reviews,
│   │                    qualification, inventory, lifecycle, kill switches, governance trail, connectors,
│   │                    data views, presets, exports, compliance roles
│   ├── gateway/         FastAPI: BFF session, STS + JWKS, SDK RPC endpoint, connector proxy (MCP + data views),
│   │                    LLM routing, app table storage, platform exporter, rate limits, access log
│   ├── app-host/        Static content server for app bundles (separate origin), strict security headers
│   ├── demo-connector/  MCP server with synthetic data (customers, invoices, employees) for preview/training
│   └── postgres/        Dockerfile of the PostgreSQL 16 image (official Alpine image without gosu)
├── apps/
│   └── console/         React + Vite + TypeScript: shell (app runner + frame bar + SDK bridge), catalog,
│                        builder, reviews, inventory, admin, qualification, compliance views. i18n de/en, WCAG 2.1 AA
├── templates/           Starter apps (see §11)
├── deploy/
│   ├── compose/         Standalone Docker Compose (+ .env.example)
│   ├── helm/papaia-studio/   Helm chart
│   └── papaia-addon/    papAIa add-on bundle (papaia-app.yaml, compose fragment, Keycloak/LibreChat integration)
├── docs/                architecture, adr, security (threat model), requirements, operations, compliance kit, guides
├── tests/e2e/           Playwright end-to-end + cross-browser sandbox tests
└── .github/             CI, templates, release-drafter, dependabot
```

Toolchains: Python ≥ 3.12 with a **uv workspace** at the repo root (members: `packages/core`,
`packages/cli`, `packages/builder-mcp`, `services/*`). Node ≥ 22 with an **npm workspace**
(`packages/sdk`, `apps/console`, `tests/e2e`). Lint/type: ruff + mypy (strict) for Python;
eslint + `tsc --noEmit` for TS. Tests: pytest, vitest, Playwright.

Python import packages: `papaia_studio_core`, `papaia_studio_cli`, `papaia_studio_builder_mcp`,
`papaia_studio_control_plane`, `papaia_studio_gateway`, `papaia_studio_app_host`, `papaia_studio_demo_connector`.

---

## 3. Browser architecture (ADR-0003)

```
 user ──► console (shell origin, e.g. https://tools.example.com)
           │  first-party HttpOnly session cookie (SameSite=Lax) ──► gateway (same site, /gw)
           │
           └─ <iframe sandbox="allow-scripts allow-forms allow-modals" name="ty:<nonce>"
                       src="https://usercontent.example-apps.com/a/<tenant>/<digest>/index.html">
                 app code (opaque origin, no cookies, no storage, no network)
                 ▲ │ postMessage RPC (SDK ↔ shell bridge, MessageChannel)
```

- The **shell** (console) is the only place with a session. It renders the non-overlayable
  **frame bar** (app name, owner, status draft/team/reviewed, data access summary, "report problem").
- The **app-host** serves bundles under a content-addressed path on a **separate registrable domain**.
  Bundles are immutable; the path contains the release digest.
- The iframe sandbox omits `allow-same-origin` → opaque origin: no cookies, no localStorage,
  no IndexedDB, no service workers. Persistent state goes through `studio.store`.
- App-host response headers for every bundle file (ADR-0025):
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; connect-src 'none';
  form-action 'none'; frame-src 'none'; child-src 'none'; worker-src 'none'; object-src 'none';
  manifest-src 'none'; base-uri 'none'; require-trusted-types-for 'script'; trusted-types 'none';
  frame-ancestors <shell-origin>` (HTML documents additionally `sandbox allow-scripts allow-forms
  allow-modals`), a `Permissions-Policy` denying every powerful feature,
  `Cross-Origin-Embedder-Policy: require-corp`, `Cross-Origin-Opener-Policy: same-origin`,
  `Cross-Origin-Resource-Policy: cross-origin`,
  `X-DNS-Prefetch-Control: off`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`
  and `Access-Control-Allow-Origin: *` (ADR-0014).
  The CSP is a tenant-configurable template, but `default-src`, `connect-src`, `form-action`,
  `frame-src`, `child-src`, `worker-src`, `object-src`, `manifest-src` and `base-uri` MUST stay `'none'`.
- The sandbox has no `allow-popups`, `allow-top-navigation*`, `allow-downloads` or
  `allow-same-origin` (ADR-0010). `allow-forms` stays so that `submit` events fire;
  `form-action 'none'` stops every submission. External links go through `studio.ui.openLink()`:
  tenant allowlist, shell confirmation dialog, opened with `noopener,noreferrer`, logged.
- The app-host inserts the **platform prelude** (`/_ty/prelude-<hash>.js`) as the first script of
  every HTML document. It disables the browser APIs CSP cannot govern (WebRTC, fresh realms through
  nested frames), reports every blocked attempt and CSP violation to the shell, and performs the
  bridge handshake with the frame nonce and the bundle id. HTML documents requested with a query,
  outside an iframe, or containing frame markup get 404; the app-host logs no paths or queries.
- The shell's CSP names exactly the app-host origin in `frame-src` and `child-src`.
- The iframe gets `allow` with `'none'` for every powerful feature and `referrerpolicy="no-referrer"`.
- Only the shell bridge can reach the gateway. The bridge validates `event.source === iframe.contentWindow`,
  accepts exactly one handshake carrying the frame nonce and the framed bundle's `<tenant>/<digest>`,
  uses a dedicated `MessageChannel` port after it, enforces schema, size, rate and replay limits, and
  attaches `app_id`/`version` from the shell's own state (never from the app message).
- Downloads, clipboard and printing go through SDK calls (`studio.export`, `studio.ui.copy`).
- Deep links: `https://<shell>/a/<app-slug>[/<inner-path>]#<inner-state>` — work from Teams, mail, bookmarks.
- Cross-browser behaviour (Chromium, Firefox, WebKit, mobile viewports) is verified by `tests/e2e/sandbox.spec.ts`;
  the channel-by-channel exfiltration guarantee by `tests/e2e/exfil/` against the real app-host
  (see [data exfiltration](../security/data-exfiltration.md)).

---

## 4. Identity, sessions, tokens (ADR-0002)

- **OIDC login** at the shell via Authorization Code + PKCE handled by the gateway (BFF).
  Gateway stores IdP tokens server-side (encrypted at rest, AES-GCM, key from env/KMS); the browser only
  holds an opaque session id cookie `__Host-ty_session` (HttpOnly, Secure, SameSite=Lax) + CSRF token
  (double submit, header `X-Papaia-Studio-CSRF`).
- **Claim mapping** (config): `groups`, `roles`, qualification (`ty_qual` or group pattern),
  department, tenant. Entra group overage handled via Graph (`_claim_names`). No local user database
  beyond a `principal` cache row (sub, tenant, display name, groups snapshot, last_seen).
- **Gateway STS**: for every downstream call the gateway mints a JWT:
  `iss=<gateway>`, `aud=<connector audience>`, `sub=<user sub>`, `act={"sub":"app:<app_id>@<version>"}`,
  `ty_app`, `ty_ver`, `ty_scope` (space-separated tool scopes granted for this call), `exp ≤ 300 s`,
  ES256, keys rotated (JWKS at `/.well-known/jwks.json`, kid, 2 active keys during rotation).
- Connectors declare `auth_mode`:
  `gateway_sts` (default; MCP server trusts gateway JWKS and checks aud + ty_app + ty_scope),
  `token_exchange` (RFC 8693 / Entra OBO for downstreams that require IdP tokens),
  `service_view` (data views: credential only in connector config, never exposed),
  `legacy_passthrough` (flagged red in inventory, forbidden for classes ≥ `personal`).
- **Role deny-list**: configured admin/break-glass roles are never copied into STS tokens.

---

## 5. Data classes, scopes, effective rights

### 5.1 Data classes (ordered, `papaia_studio_core.classes.DataClass`)

`public < internal < partner_contact < personal < employee < confidential < special < professional_secret`

- `partner_contact`: business contact data of external partners (low-risk personal data).
- `employee`: personal data of employees (works-council relevant).
- `special`: GDPR Art. 9. `professional_secret`: § 203 StGB.
Presets may hide classes from the UI but the enum is fixed. Unknown class ⇒ treat as highest.

Classes attach to **connector tools, data views, and Qdrant collections / Paperless tag sets**
(not to whole connectors). App storage tables inherit the highest class of data written into them
(`effective_class = max(declared, observed)`), tracked by the gateway.

### 5.2 Permission grammar (manifest `spec.permissions[]`)

```yaml
- kind: tool            # MCP tool on a registered connector
  connector: paperless
  tools: [search_documents, get_document]
  access: read          # read | write | delete
  constraints:          # optional, evaluated by gateway against call arguments
    tag: { in: [purchasing] }
- kind: view            # admin-curated data view
  view: open-orders
  params: { region: { from_claim: department } }
- kind: llm
  models: [default]     # logical model aliases from the LLM catalog
  with_data: true       # whether connector/view data may be passed into prompts
  company_memory: false # whether the platform adds what the company keeps (ADR-0102)
- kind: store
  tables: [requests]
- kind: export
  formats: [xlsx, csv, pdf]
- kind: egress          # later releases: workflow webhooks, mail, web search
  channel: workflow
  targets: [n8n:purchase-approval]
```

Canonical scope strings (used in tokens, logs, diffs):
`tool:<connector>/<tool>:<access>`, `view:<view>`, `llm:<model>[:data]`, `store:<table>`,
`export:<format>`, `egress:<channel>/<target>`.

### 5.3 Effective rights (`papaia_studio_core.policy.evaluate`)

Input: principal (sub, groups, roles, qualification, attributes), app release (manifest, review state,
author principal snapshot), connector catalog entry, call (scope, arguments), active preset.
Output: `Decision(allow: bool, reason_code: str, obligations: list[Obligation])`
(obligations e.g. `route_llm_local_only`, `aggregate_min_k=5`, `confirm_destructive`, `log_detail`).

Rules in order (first deny wins):
1. Kill switch active for tenant / app / version / owner / connector / view / scope ⇒ deny `killed`.
2. Scope not declared in the release manifest ⇒ deny `undeclared`.
3. Scope not approved for this release (release approval covers a scope set) ⇒ deny `unapproved`.
4. User lacks the downstream right (connector ACL mapping / group requirement) ⇒ deny `user_forbidden`.
5. Release unreviewed and author lacks the right ⇒ deny `author_ceiling`.
6. Data-class policy (preset) forbids channel for class (e.g. `special` → only `local` LLMs) ⇒ deny or obligation.
7. Constraint mismatch on arguments ⇒ deny `constraint`.
8. Rate limit exceeded ⇒ deny `rate_limited` (gateway-side).
User-facing messages are produced from `reason_code` in plain language and never reveal resource
names the user cannot see.

---

## 6. Governance model

### 6.1 Qualification levels (`papaia_studio_core.qualification`)

| Level | May | Typical evidence | Default validity |
|---|---|---|---|
| Q0 use | run released apps, catalog, sandbox with demo data | none | — |
| Q1 private builder | build private apps; demo data, own uploads (private, expiring), read ≤ internal | automatic for employees (preset `strict`: 15-min module) | unlimited |
| Q2 team builder | share with team/department; internal + partner_contact; views of class internal; export internal; fork templates | 30-min module + first team app review, or placement test | 24 months |
| Q3 data builder | personal, employee, confidential; write scopes; LLM with data; egress; org-wide reach; special/§203 only with extra attribute | advanced modules; evidence from IdP/LMS only | 12–24 months |
| Q4 reviewer | approve up to own class; never own versions/forks/team-role detours | reviewer module + nomination | 12 months |

Evidence sources: IdP claim/group, LMS webhook/SCIM/CSV import, built-in quiz (max Q2, stored in a
signed attribute store). Stored per principal: level, achieved_at, source, module_version, valid_until.
Nothing else (no scores, attempts, durations). On expiry: change/publish freeze, apps keep running;
reminders at 30 and 7 days; grace period (default 30 days).

### 6.2 Risk tiers and review matrix (`papaia_studio_core.risk.classify`)

| Tier | Trigger (any) | Approval | Target SLA |
|---|---|---|---|
| G green | private, or template without new scopes, class ≤ internal | none (auto-inventoried) | instant |
| T team | team/department reach, class ≤ partner_contact | supervisor or champion (Q4) | 2 working days |
| H high | personal/confidential, write, egress, LLM with data, org-wide, reach > 25, view beyond author rights | data owner (+ ISO for egress) | 5 working days |
| K critical | employee, special, professional_secret, write-capable LLM tools, report-relevant | data owner + DPO (+ ISO) ; works council per framework agreement | 10 working days |

Separation of duties: approver ≠ any commit author since the last version a review approved ≠ release requester (checked by `sub`).
Preset `small` allows post-review within N days for T/H (never K).

Works-council channel (preset-driven): categories `allowed` (info feed with objection period, deemed
consent), `case_by_case` (active approval), `forbidden` (hard block, e.g. ranking/scoring employees,
LLM evaluation of employees). Employee data reaches apps only through **aggregating views** (k ≥ 5).

### 6.3 Capability diff (`papaia_studio_core.diff.capability_diff`)

Compares two releases: permissions, constraints, LLM system prompts, dependencies (lockfile),
store schema, form fields writing to store, visibility/reach, egress targets. Non-empty ⇒ human review
at the computed tier. Empty ⇒ auto-promotion (with sampling: preset `review_sample_rate`, default 0.1;
1.0 for report-relevant apps).

### 6.4 Lifecycle

States: `draft → in_review → released → (frozen | archived | killed)`; releases are immutable.
Owner model: team (container) + accountable person + deputy, both ≥ required level; platform checks
continuously that ≥ 2 qualified owners exist for shared apps. Leaver/mover from IdP (SCIM endpoint or
periodic sync) ⇒ handover task ⇒ freeze after deadline. Recertification: G/T yearly, H/K half-yearly.
Inactivity: 90 days ⇒ reminder with "seasonal" option. Criticality field (low/medium/high) from tier T up:
shown in kill-switch impact preview; high ⇒ notification contact + read-only emergency export.

### 6.5 Kill switch

Hierarchy: tenant, app, release, owner, connector, view, scope. Effective in the gateway within ≤ 2 s
(gateway polls `/internal/v1/killswitch/version` every second and refetches on change). Triggers
session revocation for the app context and shows a plain-language notice in the shell. Requires
`killswitch` role; no four-eyes to trigger, mandatory confirmation within 48 h (by a second person
while the platform setting `approvals.four_eyes` is on, see docs/governance/four-eyes.md).

---

## 7. Logging and privacy

Two log classes:
- **Governance trail** (control plane): create/update/fork/scope change/review/publish/visibility/owner change/
  kill/freeze/archive/policy change/schema drift. Append-only table, hash-chained per tenant
  (`hash = sha256(prev_hash || canonical_json(event))`), daily anchor exported to syslog/SIEM.
  Actors stored as pseudonym; mapping table encrypted with a separate key (crypto-shredding after retention).
- **Access log** (gateway): pseudonymous user id (`HMAC-SHA256(k_pseudo, tenant|sub)`), app, release,
  scope, decision, reason_code, result size, latency; **no payloads, no arguments** (only argument hash).
  Reads aggregated per app/tool/minute; writes, denies, egress, LLM-with-data in detail. Retention 90 days, then aggregated.
- **Security events** (deny bursts, kill, anomaly thresholds) go to SIEM with longer retention per framework agreement.
- Break-glass re-identification: role `iso_breakglass`, justification required, DPO and works council notified automatically.
- Export: syslog (RFC 5424), JSON lines, OpenTelemetry logs.
- No vendor telemetry.

---

## 8. Control-plane API (REST, `/api/v1`, JSON, OpenAPI generated)

Auth: shell session via gateway (gateway forwards an internal signed principal assertion header
`X-Papaia-Studio-Principal` — JWT from gateway STS with `aud=control-plane`). CLI/builder use OAuth device
code → gateway session token (`Authorization: Bearer <opaque>`).

Resources (all tenant-scoped):
- `apps`, `apps/{id}/drafts`, `apps/{id}/commits`, `apps/{id}/releases`, `apps/{id}/releases/{rid}:promote|rollback`
- `reviews` (queue, claim, approve, reject with reason, delegate), `reviews/{id}/diff`
- `qualifications` (self, admin import), `quiz` (built-in module ≤ Q2)
- `inventory` (apps + legacy tools), `legacy-tools` (register Excel/Access/Power Apps/external tools without hosting)
- `owners`, `handover-tasks`, `recertifications`
- `connectors`, `connectors/{id}/tools` (pinned tool schemas + drift reports), `views`
- `killswitches`, `presets`, `policies` (versioned, four-eyes change)
- `trail` (governance trail, filter/export), `exports/vvt`, `exports/inventory`, `reports/metrics`
- `subjects/search` + `subjects/erase` (GDPR Art. 15/17; role `privacy_coordinator`, four-eyes before export)
- `internal/v1/*` (gateway-only, mTLS or shared secret): release resolution, policy bundle, kill-switch version, app store schemas
Errors: RFC 9457 problem+json. Pagination: opaque page token (`page_token` request, `next_page_token` response), oldest first or newest first with `order=desc`. Idempotency-Key header for POSTs.

## 9. Gateway SDK RPC

`POST /gw/v1/rpc` (shell bridge only; session cookie + CSRF; body includes `app_slug`, shell resolves release).
Methods: `data.call(connector, tool, args)`, `data.view(view, params)`, `llm.chat(model, messages, opts)`,
`store.query/insert/update/delete(table, …)`, `store.aggregate(table, queries, time_zone)`, `export.create(format, rows|table, meta)`,
`user.me()` (display name, locale only), `app.info()`. Responses: `{ok, result}` or `{ok:false, error:{code, message_key, retry_after?}}`.
MCP client: Streamable HTTP transport, tools pinned per release (schema hash); drift ⇒ deny `schema_drift` until re-pinned.
LLM: chat completions compatible backends registered in an LLM catalog with `location` (local/eu/third_country) and
`max_class`; gateway routes by the highest class present in the request context; per-app/team budgets.
Store: PostgreSQL schema per app (`app_<id>`), tables declared in manifest (`spec.store.tables[].columns[]`
with `class` and `personal` flag), forward-only migrations, retention enforcement job.
Figures (ADR-0096): `store.aggregate` counts, adds up and groups over every row the caller may read, with the rights, row filter
and label of `store.query`; a closed form (manifest columns, fixed periods, bounded groups and time), no query language.
Exporter: server-generated XLSX/CSV/PDF with formula/CSV injection escaping and a metadata sheet/cover.

## 10. App manifest (`papaia-studio.yaml`, JSON Schema in `packages/core/src/papaia_studio_core/schema/manifest.v1.json`)

```yaml
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests        # [a-z0-9-]{3,40}
  name: Purchase requests
  description: Collect and approve purchase requests
  team: purchasing
  purpose: Internal purchase approvals   # required from tier T
  retention_days: 365                    # required when store holds personal data
  criticality: low                       # low | medium | high
  report_relevant: false
  labels: [procurement]
spec:
  runtime: static                        # static (v1); python-wasm, server (later)
  entry: index.html
  sdk: "^1.0"
  visibility: { reach: team, groups: [purchasing] }   # private | testgroup | team | department | org
  permissions: [...]                     # §5.2
  store:
    tables:
      - name: requests
        columns:
          - { name: title, type: text }
          - { name: amount, type: decimal }
          - { name: requester, type: principal, personal: true }
        class: personal
  llm:
    system_prompts: [prompts/summary.md]  # versioned, part of review
  tests:
    expectations: [tests/expectations.csv] # calculator target-value tables
  home_screen: { name: Purchases, icon: inbox, color: teal }  # optional; appearance only (ADR-0105)
```

## 11. Builder paths

- **Console builder**: chat panel (LLM via gateway, local/EU only per preset) + file tree + preview against
  demo connector; produces commits; "Request publish" opens native dialog with capability diff and data sheet.
- **CLI**: `papaia-studio init --template`, `papaia-studio dev` (local runner serving shell + iframe with identical CSP,
  mock gateway from manifest fixtures or recorded responses), `papaia-studio check` (same pipeline as server),
  `papaia-studio login` (device code), `papaia-studio push` (creates commits/draft), `papaia-studio versions`, `papaia-studio rollback`.
- **Builder MCP server**: tools `list_templates`, `create_draft`, `read_file`, `apply_patch`, `get_manifest_schema`,
  `run_check`, `request_publish` (returns a console link; never publishes). External chat clients get demo data,
  schemas and fixtures only up to class `internal`.

Templates (MVP): `form-approval`, `kpi-dashboard`, `calculator` (with expectation table),
`document-search` (Paperless/Qdrant), `checklist`, `summary-assistant` (LLM).

## 12. Check pipeline (`papaia_studio_core.checks`)

Manifest lint (schema, over-broad scopes, missing purpose/retention), capability diff, secret scan
(entropy + patterns), forbidden patterns (`eval`, `new Function`, dynamic `import()`, `document.domain`,
external URLs, `<form action=http`, password inputs / IdP-like login forms, service worker registration,
large base64 blobs), dependency allowlist (bundle lockfile vs. mirror), license compatibility, SBOM (CycloneDX),
bundle size limit, accessibility hints (axe in CLI), personal data in fixtures (pattern scan).
Result: `CheckReport(findings[severity: info|warn|block, code, file, line, message_key])`.
`block` prevents promotion.

## 13. Deployment

- Images: `ghcr.io/<org>/papaia-studio-{control-plane,gateway,app-host,console,demo-connector,builder-mcp,postgres}`,
  non-root, read-only rootfs, distroless/slim, SBOM + cosign signature in CI.
- Standalone Compose: postgres, control-plane, gateway, app-host, console, demo-connector, optional redis
  (rate limits; in-memory fallback), reverse proxy example (Caddy) for shell + usercontent domains.
- Helm chart: same components, NetworkPolicies (app-host has no egress; gateway egress only to connectors),
  PodSecurity restricted, HPA for gateway, external Postgres supported.
- papAIa add-on: manifest per papaia-addons contract (`papaia-app.yaml`, `requires.addon_api`), Keycloak client
  exports, registration of papAIa MCP servers (Paperless, Qdrant, MediaWiki) as connectors, LiteLLM as LLM backend.
- Config: environment variables `PAPAIA_STUDIO_*` (documented in `.env.example`), policy/preset/catalog as YAML files
  (config-as-code) importable via CLI `papaia-studio admin apply`.
- HA: stateless gateway/control-plane replicas; Postgres is the single state store (+ object storage optional for bundles,
  filesystem default). Backups: `pg_dump` + bundle volume; documented restore runbook; deletion journal re-applied after restore.

## 14. Quality bar

- Python: ruff, mypy strict, pytest with ≥ 85 % line coverage for `core`, `gateway`, `control-plane`.
- TS: eslint, tsc strict, vitest; Playwright e2e for sandbox, bridge, kill switch, publish flow.
- Security tests: CSP/sandbox escape attempts, confused deputy, token audience, CSRF, SoD bypass via fork/team.
- Supply chain: dependabot, pinned actions by SHA, SBOM, image scan, license check.
- Docs: every public API in OpenAPI; ADRs for every architectural decision; threat model kept current.
