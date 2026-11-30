# Release 0.2 implementation contract

> Status: **binding** for every component of release 0.2. Accepted with
> [ADR-0033](../adr/0033-release-0-2-contract-and-ownership.md). Date: 2026-11-15.
> Changes to this document go through a new ADR that names the section it changes.

This contract lets several builders implement release 0.2 in parallel without talking to each
other. For every backlog item it fixes the purpose, the owner, the API routes and schemas, the
database changes, the environment variables, the manifest and preset fields, the reason codes and
message keys, the screens and the tests that prove the item. When this document and the code
disagree, this document wins until an ADR says otherwise. When this document is silent, the
specification ([spec.md](spec.md)) and the accepted ADRs apply.

Inputs: the five workshop simulations with medium-sized organisations (backlog M1–M9, S1–S12,
C1–C9, size profiles, the proposal "user rights down to the MCP server"), the product sheet of
release 0.1 and the integration analysis for the papaia knowledge map. These are internal working
papers; everything binding from them is restated here.

## Contents

- [0. Rules for every builder](#0-rules-for-every-builder)
- [1. Ownership](#1-ownership)
- [2. Shared vocabulary (core, wave 0)](#2-shared-vocabulary-core-wave-0)
- [3. Bugs and security findings](#3-bugs-and-security-findings)
- [4. Must](#4-must)
- [5. Should](#5-should)
- [6. Could](#6-could)
- [7. Knowledge-map integration](#7-knowledge-map-integration)
- [8. External MCP repositories](#8-external-mcp-repositories)
- [9. Integration order, acceptance and deferred register](#9-integration-order-acceptance-and-deferred-register)

Item identifiers used throughout: `B-*` (bugs and security findings), `M*`, `S*`, `C*` (backlog),
`KM-*` (knowledge map), `EXT-*` (external repositories).

---

## 0. Rules for every builder

### 0.1 Product non-negotiables

1. **Data never leaves through apps.** Every new sink (upload, attachment, mail, offline queue,
   PDF, kiosk) is checked against the frame label of ADR-0020/ADR-0030 before data moves. A new
   sink without a label check is a defect, not a gap.
2. **Always the signed-in person's rights** (user ∩ app ∩ data class) down to the MCP server or
   data source, never the platform's own. Where the platform must use its own identity
   (`service_view`), the UI says so (S5) and the preset caps it.
3. **Excellent UI**: WCAG 2.2 AA (axe `wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`), German and
   English for every user-facing string, light and dark, usable from 320 px width.
4. **Enterprise quality**: mypy strict and TypeScript strict, ruff and eslint clean, tests for
   everything, docstrings that explain *why*, ADRs for decisions.

### 0.2 Repository rules

- Vendor-neutral wording: write "LLM", "assistant" or "chat client" instead of vendor or product
  names; prefer "browser identification string" and "page token" over their common synonyms.
- English in repository files; user-facing strings in `de` and `en`.

### 0.3 Conventions

| Topic | Convention |
|---|---|
| Control-plane routes | `/api/v1/...`, reached through the gateway; problem+json errors with stable snake-case `code` (`errors.py`); `Idempotency-Key` on every new `POST` that creates something; page token pagination (`page_token` / `next_page_token`). |
| Gateway routes | `/gw/v1/...`; session cookie plus `X-Papaia-Studio-CSRF` for every state change; RPC errors `{ok:false, error:{code, message_key, retry_after?}}`. |
| Internal routes | `/internal/v1/...` on the control plane, gateway credential only (`auth.check_internal`). |
| Step-up | Every new route that approves, redirects a data flow, grants power or reads personal data across apps is added to `papaia_studio_core.channels.STEP_UP_RULES` (owner core-cli-mcp; the route owner lists it in §2.7). |
| Channel table | CLI and builder bearer tokens reach only routes in `channels._SHARED` / `_CLI_ONLY`. New routes are shell-only unless §2.7 says otherwise. |
| Message keys | Core: `policy.<reason>`, `check.<check code>`, `preset.<code>`; gateway: `gateway.<error code>`; control-plane problem codes map to console `errors.codes.<code>`. Every key exists in `de` and `en` (tests enforce this per catalog). Messages never interpolate resource names. |
| Console i18n | New feature namespaces get their own `i18n/de.ts` + `i18n/en.ts` pair under the feature folder (pattern of `features/admin/i18n`), keys listed per item below. |
| Environment | Gateway and builder MCP server: `PAPAIA_STUDIO_*`; control plane: `PAPAIA_STUDIO_CP_*`. Every new variable goes into `deploy/compose/.env.example`, the Compose file, the Helm values and templates, the add-on `docker-compose.yml` where relevant, and `docs/operations/configuration.md` (owners: deploy and docs-templates; the service owner lists it in the item). `deploy/tests/test_env_consumers.py` and `test_env_examples.py` must stay green. |
| Trail events | Snake-case `<area>.<verb>` (`wc.objection_raised`); every state change of a governance object writes one. |
| Docstrings | Explain why a rule exists, not what the next line does. |
| Tests | pytest for Python (async tests with the existing fixtures), vitest for the console and SDK, Playwright for browser behaviour. A test name states the behaviour it proves. |

### 0.4 Database migrations

- **Control plane** (Alembic, `services/control-plane/src/papaia_studio_control_plane/migrations/versions/`):
  only the control-plane builder writes migrations. Numbers `0005` to `0012` are reserved for
  release 0.2 in this order: `0005_subject_revocations`, `0006_works_council_feed`,
  `0007_reviewer_deputies`, `0008_kiosk_devices`, `0009_app_and_catalog_fields`,
  `0010_subject_request_origin`, `0011_bundle_imports`, `0012_git_write_locks` (may stay empty if
  advisory locks need no table; keep the number to avoid renumbering). Forward and backward
  migration both tested (`test_migrations_roundtrip`).
- **Gateway** (`services/gateway/src/papaia_studio_gateway/db.py`, `MIGRATIONS` tuple): only the
  gateway builder adds entries; version `4` holds every 0.2 change (§2.6).

### 0.5 Generated artefacts

| Artefact | Regenerated by | Consumed by |
|---|---|---|
| `services/control-plane/openapi.json` | control-plane (`scripts/` export) after every route change | console (`npm run api:generate -w @papaia-studio/console`) |
| `apps/console/src/i18n/core-messages.json` | core-cli-mcp (`npm run messages:sync -w @papaia-studio/console`) | console |
| `packages/core/src/papaia_studio_core/schema/manifest.v1.json` | core-cli-mcp (`gen_schema.py`) | CLI, console manifest editor, docs |

Builders that consume a generated artefact code against the schemas in this contract and run the
generator at integration (§9). They do not hand-edit generated files.

### 0.6 Python environments and locks

Each builder exports `UV_PROJECT_ENVIRONMENT=/tmp/psb-venv-<builder>` and retries on `uv.lock` or
`package-lock.json` races. New dependencies: one line in the owning member's `pyproject.toml`,
then `uv lock`. Root files (`pyproject.toml`, `Makefile`, `package.json`) receive only additive,
minimal edits by the builder named in §1.

---

## 1. Ownership

A builder edits only its own paths. Where an item needs a change in someone else's path, the item
lists it as that builder's work. Items span builders; every builder implements its slice from the
same section.

| Builder | Owned paths | Items (primary) | Items (slice) |
|---|---|---|---|
| **control-plane** | `services/control-plane/**` (models, migrations 0005–0012, API, services, jobs, quiz content, `openapi.json`, tests) | B-DEPT, B-BADGE, B-4EYES (catalog side), M6 (SCIM, revocation feed), M8, S2, S10, S11 (gate), C6 (validation and diff routes) | M5 (import API), M7 and S5 (data-source and view validation), M9 (tenant settings, role minimums, profile routes), S6 (store column type), S9 (device registry), S12 (mail target spec), C1 (advisory locks, job leader), KM-4 |
| **gateway** | `services/gateway/**`, `services/app-host/**`, `services/demo-connector/**` | M7 (SQL drivers, MS SQL), S1 (assertion minting), S4 (document classification), S5 (identity modes, RLS context), S12 (mail delivery), C3 (file views), C9 (Power BI driver), KM-5 (hint endpoint) | B-DEPT (list-valued claim), B-4EYES (token-endpoint allowlist), M2 (`downstream_denied`), M6 (back-channel logout, revocation polling, grant refresh), S6 (attachments, PDF form layout), S7 (subject claim), S9 (kiosk sessions), C2 (idempotent offline inserts), C4 (OData dialect) |
| **core-cli-mcp** | `packages/core/**`, `packages/cli/**`, `packages/builder-mcp/**`, new `packages/context-verifier/**`, generated `apps/console/src/i18n/core-messages.json`; additive edits to root `pyproject.toml` and `Makefile` (`PY_MEMBERS`) for the new package | §2 shared vocabulary (wave 0), M4 (loader refusal), M5 (`js.inner_html` check, fix engine), M9 (preset model, four profile presets, floors), S3 (vetted-library allowlist and check), S8 (protocol tests), S11 (diff rule), KM-2 (`find_apps`), KM-6 (class mapping constant) | S1 (verifier package and test vectors), S4 (catalog model), S5 (policy rule), S6 (manifest `media`), C2 (manifest `offline`), C6 (field metadata for the editor) |
| **console** | `apps/console/**` (except generated `core-messages.json`), `packages/sdk/**`, `tests/e2e/**` except the paths owned by deploy and docs-templates | B-SHOT, B-BADGE (UI), M5 (upload UI), M8 (feed UI), M9 (profile UI, hidden areas), S6 (capture dialog, SDK `media`), S9 (kiosk shell), S10 (My data), C2 (PWA shell, offline queue), C6 (editor), C8 (screenshot locales) | B-DEPT (column check), B-4EYES (pending creation UI), M6 (admin revoke action), M7 (source form), S2 (deputies, capacity panel), S5 (platform-identity badge), S11 (flags), S12 (SDK `egress.send` typing), KM-5 (hint block) |
| **deploy** | `deploy/**` (Compose, Helm, add-on, Keycloak templates, `deploy/tests/**`, scripts, config examples, new `deploy/loadtest/**`, new `deploy/compose/rights-proof/**`, new `deploy/compose/mock-entra/**`), `tests/e2e/rights-proof/**`, `tests/e2e/entra/**`, `tests/smoke/**`, `.github/workflows/**` (additive jobs only) | M2 (harness), M3 (connector file, Keycloak mapper), B-4EYES (catalog seed directory, allowlist wiring), S7 (mock IdP and Graph, overlay, test), C1 (Helm replicas, PDBs, k6), KM-1, KM-3 | every new environment variable (§0.3), M4 (connector file), M7 (MS SQL test profile), S9 (kiosk enrol route in proxies), S12 (SMTP test relay) |
| **docs-templates** | `docs/**` except `docs/adr/**` and except this file, `templates/**` (including new `templates/prompt-pack/**` and `templates/vendor-libs/**`), additive edits to `README.md` and `CHANGELOG.md`, `tests/e2e/vetted-libs.spec.ts` | B-ISS, M2 (acceptance protocol), S1 (conformance document), S3 (prompt pack, vendored libraries), S6 (`form-capture` template), S7 (federation guide), S8 (chat-client guide), C3 (DATEV pattern and template), C4/C9 (guides), C5 (design note), C7 (pentest package), KM-6 (governance document) | every item's operator and user documentation, `docs/operations/configuration.md` rows, roadmap and requirements status, works-council template update (M8) |
| **external-mcp** | branches of the external repositories (§8) | EXT-1 (context assertion verification), EXT-2 (wiki audiences), EXT-3 (Paperless tag metadata) | – |

ADRs: the ADRs 0033–0044 written with this contract cover the big decisions. A builder that has
to decide something this contract does not cover writes a new ADR, checking the next free number
in `docs/adr/` immediately before writing (others write in parallel), and lists it in its report.

The knowledge-map repositories and their open pull requests are **not** changed by anyone.

---

## 2. Shared vocabulary (core, wave 0)

The core builder lands this section first. Other builders code against these exact names from
the start; their tests turn green once wave 0 is merged into the working tree (§9).

### 2.1 Manifest `papaia-studio/v1` (additive, all optional)

`apiVersion` stays `papaia-studio/v1`; old manifests stay valid. JSON schema regenerated.

| Field | Type | Default | Item |
|---|---|---|---|
| `metadata.audit_relevant` | bool | `false` | S11 |
| `spec.permissions[]` with `kind: media` | `{kind: media, capture: [photo], class: <DataClass>}` | – | S6 |
| `spec.store.tables[].columns[].type: attachment` | new `ColumnType.ATTACHMENT`; column field `max_bytes` (int, 1 KiB–10 MiB, default 5 MiB) | – | S6 |
| `spec.offline` | `{tables: [<store table>]}` (insert only) | absent | C2 |

Canonical scopes: `media:photo`; `offline:<table>`. Both are capabilities: they appear in the
capability diff and raise the risk tier like any new scope (`media` with class ≥ `personal` ⇒ H).

### 2.2 Preset model (`papaia_studio_core.presets.Preset`, additive)

| Field | Type | Default | Floor (validator, all presets) | Item |
|---|---|---|---|---|
| `size_profile` | `Literal["small","professional","midsize","large"] \| None` | `None` | – | M9 |
| `ui_hidden_areas` | `tuple[AdminArea, ...]`, `AdminArea = Literal["data-flows","quotas","security-events","llm-models","policies"]` | `()` | access simulator and kill switches can never be hidden (not in the literal) | M9 |
| `role_minimums` | `dict[Literal["platform_admin","killswitch","team_reviewer","data_owner","dpo"], int]` | `{platform_admin: 2, killswitch: 2}` | `platform_admin ≥ 1`, `killswitch ≥ 1` | M9 |
| `max_tier` | `RiskTier` | `K` | – (lowering it *blocks* more) | M9 |
| `recertification_months` | `dict[RiskTier, int \| None]` | `{G: 12, T: 12, H: 6, K: 6}` | `K` never `None` when `max_tier = K` | M9 |
| `required_fields_from_team` | `Literal["purpose_owner","purpose_owner_deputy_k","full"]` | `full` | – | M9 |
| `qualification.short_share_module` | bool | `false` | – | M9 |
| `post_review.on_overdue` | `Literal["notify","revert_private"]` | `notify` | – | M9 |
| `review_fallback` | `{after_working_days: int (1–20), notify_roles: [platform_admin, ...]}` | `{after_working_days: 3, notify_roles: [platform_admin]}` | fallback changes *who is notified and which deputies may act*, never the required approver roles | S2 |
| `service_view_max_class` | `DataClass` | `confidential` | `≤ confidential` (service views never carry `special` or `professional_secret`) | S5 |
| `offline_max_class` | `DataClass` | `internal` | `≤ internal` | C2 |
| `kiosk_max_idle_seconds` | int | `300` | `30 ≤ x ≤ 600` | S9 |
| `builder_clients_enabled` | bool | `true` | – | M9 |
| `works_council.enabled` | bool | `true` | – | M8 |
| `works_council.feed_mode` | `Literal["hold_until_deadline","live_during_period"]` | `hold_until_deadline` | – | M8 |
| `works_council.objection_period_days` | (exists) | 14 | `≥ 7` when `enabled` | M8 |
| `mail_external_max_class` | `DataClass` | `internal` | `≤ partner_contact` | S12 |

`ApproverRole` gains `PEER = "peer"`: any other person whose qualification permits sharing at the
release's reach (Q2 for team). The separation-of-duties rules apply unchanged. Floors kept from
0.1 and restated in `docs/governance/presets.md`: K never post-reviewed, K needs `data_owner` and
`dpo`, `k_min ≥ 5`, forbidden purposes, `special`/`professional_secret` LLM routing local only,
employee data only through aggregating views.

**Profile mapping** (`papaia_studio_core.presets.preset_for_profile(profile, works_council_present) -> str`):
`small → small`, `professional → professional`, `midsize → codetermined if works_council_present else midsize`,
`large → large`. New built-in presets `professional` and `large` join `BUILTIN_PRESETS`; `small`
is updated (§4 M9 table). `strict`, `public_sector` and `association` stay, with `size_profile: null`.

### 2.3 Catalog and policy-bundle fields

| Object | Field | Type | Item |
|---|---|---|---|
| Connector | `knowledge_source` | `str \| None`, pattern `^[a-z0-9][a-z0-9._-]{0,127}$` | KM-4 |
| Connector | `context_assertion` | `Literal["off","send"]`, default `send` for `token_exchange` and `legacy_passthrough`, ignored otherwise | S1 |
| Connector | `document_classification` | `DocumentClassification \| None` (§5 S4) | S4 |
| Connector, data source, LLM model | `state` | `Literal["active","pending_creation"]` (read-only in API) | B-4EYES |
| Data source | `kind` | `Literal["postgres","mssql","rest","file","powerbi"]` | M7, C3, C9 |
| Data source | `identity` | `Literal["service","user_context","user_token"]`, default `service` | S5, C4, C9 |
| Data source | `user_context` | `{user_claim: Literal["preferred_username","sub","email"], groups: bool}` (postgres only) | S5 |
| Data source | `token_exchange` | same block as connectors (`TokenExchangeIn`) when `identity = user_token` | S5, C4, C9 |
| Data source | `dialect` | `Literal["plain","odata"]` for `rest` | C4 |
| View | `identity_mode` | derived, read-only: the source's `identity` | S5 |
| Egress target | `channel: mail` fields `recipients: [email]`, `max_per_hour: int (1–500, default 30)` | S12 |

`papaia_studio_core.catalog.ViewEntry` gains `identity_mode`; `ConnectorEntry` gains
`document_classification` and `context_assertion`. Loader rule (M4): a connector document with
`spec.collections` is **refused** with `ConfigError(code="connector.collections_removed")`.

### 2.4 Check codes (`papaia_studio_core.checks.findings.CheckCode`)

| Code | Severity | Item |
|---|---|---|
| `js.inner_html` | warn | M5 |
| `import.manifest_generated` | info | M5 |
| `import.single_html` | info | M5 |
| `dependency.vetted_library` | info | S3 |
| `dependency.vetted_hash_mismatch` | block | S3 |
| `risk.tier_blocked` | block | M9 |
| `manifest.offline_class_too_high` | block | C2 |
| `manifest.media_class_missing` | block | S6 |

Each code gets an `en` and `de` message in `papaia_studio_core.messages` (keys `check.<code>`)
and a fix hint id (§4 M5).

### 2.5 Policy reason codes (`papaia_studio_core.decision.ReasonCode`)

| Code | When | Message key | Item |
|---|---|---|---|
| `service_view_class` | a `service` view above `preset.service_view_max_class` | `policy.service_view_class` | S5 |
| `kiosk_not_allowed` | a scope or method refused in a kiosk session | `policy.kiosk_not_allowed` | S9 |
| `offline_not_allowed` | an offline-queued insert for a table not declared offline or above `offline_max_class` | `policy.offline_not_allowed` | C2 |

`policy.evaluate` takes a new optional `session_kind: Literal["personal","kiosk"] = "personal"`
argument. Order of rules: the new checks run after rule 5 (`author_ceiling`) and before rule 6.

### 2.6 Gateway database, migration 4

```sql
ALTER TABLE gateway.sessions ADD COLUMN idp_sid text;
ALTER TABLE gateway.sessions ADD COLUMN kind text NOT NULL DEFAULT 'personal';   -- personal | kiosk
ALTER TABLE gateway.sessions ADD COLUMN kiosk_device_id text;
CREATE INDEX sessions_idp_sid_idx ON gateway.sessions (tenant_id, idp_sid);
ALTER TABLE gateway.oauth_grants ADD COLUMN identity_refreshed_at timestamptz;
CREATE TABLE gateway.revocation_state (singleton boolean PRIMARY KEY DEFAULT true, last_seq bigint NOT NULL);
CREATE TABLE gateway.logout_jti (jti text PRIMARY KEY, expires_at timestamptz NOT NULL);
CREATE TABLE gateway.app_attachments (
  id uuid PRIMARY KEY, tenant_id text NOT NULL, app_id text NOT NULL, release_id text NOT NULL,
  owner_sub text NOT NULL, mime text NOT NULL, size_bytes integer NOT NULL,
  width integer, height integer, label jsonb NOT NULL, data bytea NOT NULL,
  created_at timestamptz NOT NULL, expires_at timestamptz);
CREATE INDEX app_attachments_app_idx ON gateway.app_attachments (tenant_id, app_id);
CREATE INDEX app_attachments_owner_idx ON gateway.app_attachments (tenant_id, owner_sub);
CREATE TABLE gateway.offline_receipts (
  tenant_id text NOT NULL, app_id text NOT NULL, entry_id uuid NOT NULL,
  received_at timestamptz NOT NULL, PRIMARY KEY (tenant_id, app_id, entry_id));
CREATE TABLE gateway.egress_counters (
  tenant_id text NOT NULL, target text NOT NULL, hour timestamptz NOT NULL, sent integer NOT NULL,
  PRIMARY KEY (tenant_id, target, hour));
```

### 2.7 Route registry (new routes, channel and step-up)

The core builder encodes this table in `papaia_studio_core.channels` in wave 0: rows whose channel
lists both `cli` and `builder` go into `_SHARED`, rows listing `cli` without `builder` into
`_CLI_ONLY`, rows marked
"Step-up: yes" into `STEP_UP_RULES`. Route owners implement the routes; they do not edit
`channels.py`.

| Method and path | Owner | Channel | Step-up | Item |
|---|---|---|---|---|
| `POST /gw/v1/auth/backchannel-logout` | gateway | IdP (no session) | – | M6 |
| `POST /api/v1/admin/users/{sub}:revoke-access` | control-plane | shell | yes | M6 |
| `GET /internal/v1/revocations` | control-plane | internal | – | M6 |
| `POST /internal/v1/tenants/{tenant}/revocations` | control-plane | internal | – | M6 |
| `GET /internal/v1/tenants/{tenant}/principals/{sub}` | control-plane | internal | – | M6 |
| `POST /api/v1/apps:import` | control-plane | shell | – | M5 |
| `POST /api/v1/apps/{app_id}/drafts/{draft}:import` | control-plane | shell, cli | – | M5 |
| `POST /api/v1/apps/{app_id}/drafts/{draft}/imports/{import_id}:apply-fixes` | control-plane | shell | – | M5 |
| `GET /api/v1/builder/prompt-pack` | control-plane | shell, cli, builder | – | S3 |
| `GET /api/v1/works-council/feed` | control-plane | shell | – | M8 |
| `GET /api/v1/works-council/feed/{item_id}` | control-plane | shell | – | M8 |
| `POST /api/v1/works-council/feed/{item_id}:object` | control-plane | shell | yes | M8 |
| `POST /api/v1/works-council/feed/{item_id}:withdraw-objection` | control-plane | shell | yes | M8 |
| `POST /api/v1/works-council/feed/{item_id}:record-agreement` | control-plane | shell | yes | M8 |
| `GET /api/v1/admin/profile` / `PUT /api/v1/admin/profile` | control-plane | shell | PUT yes | M9 |
| `GET /api/v1/me/deputies` / `POST /api/v1/me/deputies` / `DELETE /api/v1/me/deputies/{id}` | control-plane | shell | POST yes | S2 |
| `GET /api/v1/admin/reviewer-capacity` | control-plane | shell | – | S2 |
| `GET /api/v1/me/data` | control-plane | shell | – | S10 |
| `POST /api/v1/me/data/requests` / `GET /api/v1/me/data/requests` | control-plane | shell | POST yes | S10 |
| `POST /api/v1/apps/{app_id}:set-audit-relevant` | control-plane | shell | yes | S11 |
| `GET /api/v1/admin/kiosk-devices`, `POST`, `PATCH /{id}`, `POST /{id}:revoke`, `POST /{id}:enrolment-code` | control-plane | shell | writes yes | S9 |
| `POST /internal/v1/kiosk-devices:verify` | control-plane | internal | – | S9 |
| `POST /gw/v1/kiosk/enrol` | gateway | shell origin, no session | – | S9 |
| `POST /gw/v1/attachments` / `GET /gw/v1/attachments/{id}` | gateway | shell | – | S6 |
| `POST /gw/v1/builder/knowledge-hints` | gateway | shell | – | KM-5 |
| `POST /gw/v1/builder/screens` | gateway | shell | – | ADR-0058 (block apps: screens from a description) |
| `POST /api/v1/presets:validate` | control-plane | shell, cli | – | C6 |
| `GET /api/v1/policies/{policy_id}/diff` | control-plane | shell, cli | – | C6 |

`apps/similar` is already reachable for the builder channel through the `apps/{id}` rule (KM-2).

---

## 3. Bugs and security findings

### B-WIKI = M3 (see §4)

### B-PAPERLESS = M4 (see §4)

### B-ISS: installation guide contradicts the add-on about the token issuer

- **Purpose.** `docs/operations/installation.md` (section "papAIa add-on") says connectors must
  accept the gateway as token issuer. The add-on registers Paperless, Qdrant and the wiki with
  `token_exchange`, so those servers see Keycloak tokens. Operators following the guide would
  reconfigure working servers and break them.
- **Owner.** docs-templates.
- **Change.** Replace the paragraph: papaia MCP servers (Paperless, Qdrant, wiki, knowledge map)
  use `token_exchange` and validate the papaia Keycloak issuer; only connectors registered with
  `gateway_sts` (the demo connector and third-party servers that implement
  [conformance.md](../connectors/conformance.md)) accept the gateway issuer. Link the optional
  context assertion (S1). Same fix in `deploy/papaia-addon/README.md` if it repeats the claim
  (deploy owns that file; the deploy builder applies the same sentence).
- **Tests.** `deploy/tests/test_docs_consistency.py` (deploy): the add-on section of
  `installation.md` contains `token_exchange` and does not contain the sentence fragment
  "accept the gateway as token issuer" outside a `gateway_sts` context.

### B-4EYES: four eyes for every new data-flow endpoint, operator allowlist for token endpoints

Decision: [ADR-0035](../adr/0035-four-eyes-for-new-endpoints-and-token-endpoint-allowlist.md).

- **Purpose.** Creating a connector applied at once (ADR-0030 only protected *changes*). One
  administrator could register a `token_exchange` connector whose `token_endpoint` points to a
  host they control and whose `client_secret_ref` names the gateway's own client secret: the first
  call sends the secret and a user's IdP token to that host. The same holds for a new data source
  (`credential_ref`) and a new LLM model (key reference).
- **Owners.** control-plane (catalog), gateway (allowlist enforcement), deploy (seed directory,
  variables), console (pending-creation UI), docs-templates (operations guide).
- **Control-plane behaviour.**
  - `PUT /api/v1/connectors/{name}`, `PUT /api/v1/data-sources/{name}`, `PUT /api/v1/llm-models/{alias}`
    for a name that does **not** exist: store a pending configuration change
    (`config_changes`, `collection` as today) and a placeholder row with `state = "pending_creation"`
    and `enabled = false`; answer **202** with the `*Out` body and `pending_change_id`.
    Views are created directly (they add no endpoint and no secret).
  - A pending-creation entry is **excluded** from the policy bundle and from catalog listings for
    non-readers; `PUT /connectors/{name}/tools` and `POST .../tools/{tool}:pin` answer
    `409 pending_creation`.
  - Approval through the existing `POST /api/v1/config-changes/{id}:approve` (step-up, approver in
    `CATALOG_APPROVERS`, approver ≠ proposer, else `403 four_eyes_required`). Rejection deletes the
    placeholder.
  - Trail events: `catalog.creation_proposed`, `catalog.creation_approved`, `catalog.creation_rejected`.
  - **Secret references**: a connector or data source may only reference secrets whose reference
    starts with `env:PAPAIA_STUDIO_SECRET_` or `file:/run/secrets/papaia-studio/`, plus exactly one
    platform secret, the gateway's OIDC client secret (`env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET`), and
    only together with a `token_endpoint` on the allowlist. Others: `422 secret_ref_forbidden`.
  - **Seed directory**: `PAPAIA_STUDIO_CP_CATALOG_SEED_DIR` (read-only mount). At start-up the
    control plane applies documents from it that do **not** exist yet, directly, with actor
    `system:seed` and trail event `catalog.seed_applied`; existing entries are never changed from
    the seed. The host operator controls this directory as they control secrets, so no second
    person is needed; this also lets a one-administrator organisation (profile `small`) install.
  - Allowlist validation at submit time for a good error: `PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST`
    (same value as the gateway's; deploy wires both from one variable) → `422 token_endpoint_not_allowed`.
- **Gateway behaviour.**
  - `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST`: comma-separated absolute HTTPS URLs. Default (unset):
    exactly the `token_endpoint` from the OIDC discovery document of `PAPAIA_STUDIO_OIDC_ISSUER`.
    Before any token exchange the endpoint must match an entry exactly (scheme, host, port, path);
    otherwise no network request is made and the call fails with `unavailable`, security event
    `token_endpoint_refused`.
  - Secret references outside the namespaces above never resolve (`SecretResolveError`), even if a
    pending change slipped through.
  - `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` (optional, closes the ADR-0030 open item): comma-separated
    host names or `*.domain` patterns. When set, connector URLs, data-source hosts, REST bases,
    LLM backends and egress targets outside the list are refused at call time (`unavailable`,
    security event `outbound_host_refused`). Unset keeps the 0.1 behaviour (refused address ranges only).
- **Console.** Data catalog lists pending entries with a "Waiting for a second person" badge; the
  configuration-change detail shows a highlighted panel "This entry contacts a new address and may
  use a stored secret" with the target host, the token endpoint and the secret reference name (never
  the value). i18n keys `adminArea.catalog.pendingCreation`, `adminArea.changes.newEndpointWarning`,
  `errors.codes.pending_creation`, `errors.codes.secret_ref_forbidden`, `errors.codes.token_endpoint_not_allowed`.
- **Tests.**
  - control-plane `tests/test_catalog_creation_four_eyes.py`: new connector → 202, absent from
    `/internal/v1/policy-bundle`, pinning → 409; proposer approval → 403; second admin approves →
    present and pinnable; data source and LLM model the same; view created directly; seed directory
    creates, never overwrites; forbidden secret reference → 422; endpoint outside allowlist → 422.
  - gateway `tests/test_token_endpoint_allowlist.py`: exchange against a non-listed endpoint makes
    **zero** HTTP requests (transport mock asserts no call) and emits the security event; default
    allowlist is the discovered endpoint; platform secret reference never resolves for other
    endpoints; outbound host allowlist refuses connector, view, LLM and egress URLs.

### B-DEPT: department column empty in Administration → Users

- **Root cause (verified in code).** The gateway sends the department inside `ty_attrs`
  (`sts.py`, `mint_principal_assertion`), the control plane reads a claim `ty_dept`
  (`auth.py`, `PrincipalClaims.department`). The value never arrives, so the principal cache keeps
  `NULL`. In addition, Keycloak may emit the attribute as a one-element list, which the gateway
  drops (`claims.py` accepts only strings).
- **Owners.** control-plane (claim parsing), gateway (list-valued claim).
- **Change.** Control plane: `department` = `ty_attrs["department"]` if present, else legacy
  `ty_dept`; the principal cache row is updated on every assertion when the value differs. Gateway:
  accept a string or a list whose first element is a string (≤ 255 characters).
- **Tests.** control-plane `test_principal_department.py` (assertion with `ty_attrs.department`
  fills `GET /api/v1/admin/users`; legacy `ty_dept` still works; a later assertion updates it).
  gateway `test_claims.py::test_department_list_claim`. Console full-stack `a11y.spec.ts` (or a new
  assertion in `full-stack.spec.ts`): the users table shows `purchasing` for `q2-builder`.

### B-BADGE: private released apps show "Draft" with "Version 1"

- **Root cause (verified).** `api/runner.py::_status` returns `draft` for every unreviewed release
  with reach `private` or `testgroup`, although the release is live.
- **Owners.** control-plane (status), console (labels).
- **Change.** `CatalogAppOut.status` and `LaunchOut.status` become
  `Literal["private","testgroup","post_review_pending","reviewed","preview"]`:
  `private`/`testgroup` for live unreviewed releases with that reach, `post_review_pending` for a
  release live under post-review (§M9), `reviewed` after approval, `preview` only for draft
  previews (never a release). Console labels: en "Private", "Test group", "Review pending",
  "Reviewed", "Preview"; de "Privat", "Testgruppe", "Prüfung ausstehend", "Geprüft", "Vorschau".
  Frame bar text pattern: "<status> · Version <n>" (`runner.status.*`).
- **Tests.** control-plane `test_runner_status.py` (all five values); console vitest
  `FrameBar.test.tsx` (labels, both locales); full-stack: the private app published in
  `full-stack.spec.ts` shows "Private".

### B-SHOT: screenshot spec depends on other specs

- **Purpose.** `tests/e2e/full-stack/screenshots.spec.ts` relies on apps "the full-stack flow
  creates". Run alone on a fresh stack it photographs empty pages.
- **Owner.** console.
- **Change.** New helper `seedScreenshotData(api)` in `tests/e2e/full-stack/fixtures/seed.ts`:
  creates idempotently (slugs `shot-*`) one private app, one reviewed team app, one release waiting
  for review, one legacy tool, one lifted kill switch, one works-council feed item (M8) and one
  kiosk device (S9), all with synthetic data. `test.beforeAll` calls it. The spec never reads state
  created by another spec.
- **Tests.** The spec passes alone: `make compose-up && PAPAIA_STUDIO_E2E_SCREENSHOTS=1 npx
  playwright test --project=full-stack-chromium full-stack/screenshots.spec.ts` on a fresh volume
  set. Documented in `tests/e2e/README.md`.

---

## 4. Must

### M2: real-source rights proof

Decision: [ADR-0034](../adr/0034-user-rights-to-the-source-and-app-context-assertion.md).

- **Purpose.** Prove with the real papaia MCP servers that the source, not only the gateway,
  refuses what the signed-in person may not see, that IdP token refresh keeps sessions working
  (M1 is implemented in the gateway, `app.py`, `_apply_refresh`), that removing a group takes effect within
  5 minutes and that kill switches stop calls within 2 seconds.
- **Owners.** deploy (stack, seed, tests), gateway (`downstream_denied`), docs-templates
  (acceptance protocol).
- **Stack** `deploy/compose/rights-proof/docker-compose.rights-proof.yml`, used as an overlay on
  the standalone Compose stack, profile `rights-proof`:

  | Service | Image | Note |
  |---|---|---|
  | `keycloak` | the dev profile's Keycloak (≥ 26.2) | realm import adds clients `mcp-paperless`, `mcp-qdrant`, `wiki-mcp`, `mcp-knowledge-map`, audience mappers on `papaia-studio-gateway`, users `rp-alice` (group `rp-finance`) and `rp-bob` (group `rp-sales`), access token lifespan 60 s, SSO idle 1 h, SSO max 8 h |
  | `paperless` | `ghcr.io/paperless-ngx/paperless-ngx` pinned by digest | remote-user header auth as in the papaia add-on |
  | `paperless-mcp` | `ghcr.io/fidonis/paperless-mcp-rbac:0.1.1` pinned by digest | public image |
  | `qdrant` | `qdrant/qdrant` pinned by digest | |
  | `qdrant-mcp` | `ghcr.io/fidonis/qdrant-mcp-rbac:0.4.2` pinned by digest | public image |
  | `mediawiki`, `wiki-mcp` | wiki pinned by digest; `wiki-mcp` **built** from `PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT` | the wiki MCP image is not publicly pullable; without the build context the wiki leg is reported as skipped, never as passed |

  `deploy/compose/rights-proof/seed.py` (idempotent, synthetic data only): Paperless documents
  `RP-A` owned by `rp-alice` and `RP-B` owned by `rp-bob`; a Qdrant collection `rp-handbook` whose
  ACL grants read only to `rp-finance`; wiki pages `Finance/RP-A` and `Sales/RP-B` with prefix ACLs.
  Connectors are registered through the seed directory (B-4EYES) from
  `deploy/compose/rights-proof/catalog/` (`token_exchange` for all three).
- **Gateway change.** When a downstream answers HTTP 401/403 or an MCP tool error whose text
  starts with `denied` / `forbidden` / `access`, the RPC error code is `downstream_denied`
  (new `ErrorCode.DOWNSTREAM_DENIED`, message key `gateway.downstream_denied`, en "The source
  system refused this request for your account.", de "Das Quellsystem hat diese Anfrage für Ihr
  Konto abgelehnt."); the decision log records `allow` plus `downstream=denied`, so the proof can
  show who refused.
- **Tests** `tests/e2e/rights-proof/rights-proof.spec.ts` (deploy; runs only with
  `PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1`):
  1. both users open the same released app; `rp-alice` reads `RP-A` in Paperless, the
     `rp-handbook` collection in Qdrant and `Finance/RP-A` in the wiki;
  2. `rp-bob` gets `downstream_denied` for each, and the gateway decision for those calls is
     `allow` (proof that the source refused);
  3. refresh endurance: 12 minutes of calls every 30 s with a 60 s access-token lifespan, zero
     failures (≥ 10 refreshes); the two-hour run of the workshop acceptance criterion stays a
     manual step of the protocol;
  4. `rp-alice` removed from `rp-finance` in Keycloak: Qdrant and wiki refuse within ≤ 5 minutes
     (exchanged-token cache TTL ≤ min(token `exp`, 300 s), asserted by polling);
  5. app kill switch: next call refused within 2 s;
  6. when the external branches of §8 are built (`PAPAIA_STUDIO_RP_CONTEXT=1`), the servers log
     `ty_app` for each call (S1) and refuse a replayed assertion.
  pytest `deploy/tests/test_rights_proof_stack.py`: overlay renders, every image pinned by digest,
  only synthetic users.
- **Manual acceptance** `docs/operations/rights-proof-acceptance.md` (docs-templates): steps for a
  real papaia stack, the two-hour run, a sign-off table (date, versions, Keycloak version, result per
  step, signatures of operator and data protection officer).

### M3: wiki connector

- **Purpose.** The optional wiki connector named tools that do not exist and lacked the Keycloak
  audience; it also offered write tools that run under a shared bot account (no attribution).
- **Owners.** deploy (connector file, Keycloak template, README), external-mcp (EXT-2, optional).
- **Connector** `deploy/papaia-addon/integration/papaia-studio-optional/wiki-connector.yaml`:
  `auth_mode: token_exchange`, `audience: wiki-mcp` (the audience the wiki MCP server validates by
  default, `OIDC_AUDIENCE=wiki-mcp`, and the Keycloak client its login proxy already uses),
  `knowledge_source: wiki.pages`, tools (all `access: read`, `class: internal`, no `required_groups`):
  `wiki_search`, `wiki_get_page`, `wiki_list_pages`, `wiki_get_page_history`,
  `wiki_get_category_members`, `wiki_get_links_here`. **Not** listed: `wiki_edit_page`,
  `wiki_delete_page`, `wiki_move_page` (bot account, no per-person attribution in the wiki). The
  header comment states: raise the class to `confidential` if the wiki holds such pages; the wiki's
  own prefix ACL is what limits each person.
- **Keycloak** `deploy/papaia-addon/integration/infra/keycloak/papaia-studio-gateway.json`: audience
  mapper `wiki-mcp-audience` (`oidc-audience-mapper`, `included.custom.audience: wiki-mcp`,
  access token only). README step "add an audience mapper by hand" removed.
- **Tests** (deploy) `deploy/tests/test_addon_connectors.py`:
  `test_wiki_tools_match_server` compares tool names with the pinned fixture
  `deploy/tests/fixtures/wiki-mcp-tools.json` (taken from `tools/list` of the server; the fixture
  header names the server version); `test_wiki_connector_read_only`; `test_keycloak_has_audience_mappers`
  (paperless, qdrant, wiki, knowledge map).
- **Update 2026-11-16: writes with per-person attribution.** The wiki MCP server now performs a
  write as the person's own wiki account (MediaWiki Extension:OAuth 2.0, one consumer, consent once
  per person, tokens encrypted per OIDC `sub`); in its mode `WIKI_ATTRIBUTION=per_user_required`
  (the server default) no write can fall back to its bot account, and the wiki's own rights apply
  on top of the server's prefix ACL. The connector therefore also lists
  `wiki_edit_page` (`access: write`, `class: internal`) and `wiki_link_status` (`access: read`);
  `wiki_delete_page`, `wiki_move_page`, `wiki_unlink` and the ACL tools stay out. The header comment
  states that writes require `per_user_required` on the server. Tests:
  `test_wiki_connector_writes_need_attribution` replaces `test_wiki_connector_read_only`; the
  fixture is re-captured from the server. The token-exchange audience stays `wiki-mcp`.

### M4: Paperless tag classes

- **Purpose.** `connectors.yaml` declared `collections: [{selector: {tag: hr}, class: employee}, …]`.
  No component evaluated it; it pretended a control (criticised in all five workshops).
- **Owners.** deploy (remove), core-cli-mcp (refuse), docs-templates (honest documentation).
  Real per-document classification is S4.
- **Change.** Remove the `collections` block from `deploy/papaia-addon/integration/papaia-studio/connectors.yaml`
  and from `deploy/config-examples/connectors.yaml`. The core loader and `papaia-studio admin apply`
  refuse `spec.collections` with `connector.collections_removed` (en "`collections` is no longer
  supported: it never restricted anything. Use `document_classification` (release 0.2) or keep
  HR and health documents out of connected sources.", de equivalent). The add-on README says
  plainly: until S4 is configured, which documents a person sees is decided by Paperless alone.
- **Tests.** core `test_catalog_loader.py::test_collections_refused`; CLI
  `test_admin_apply.py::test_collections_refused_before_upload`; deploy
  `test_addon_connectors.py::test_no_collections_key`.

### M5: ZIP and folder upload with check report and guided fixes

Decision: [ADR-0038](../adr/0038-bundle-import-guided-fixes-and-vetted-libraries.md).

- **Purpose.** People who build an app with a chat assistant end up with a folder or a single HTML
  file. They need to upload it, see what blocks it in plain language, and fix it with one click
  where that is safe.
- **Owners.** control-plane (import API, storage, trail), core-cli-mcp (`js.inner_html`, fix
  engine, CLI `check --fix`), console (upload UI).
- **API (control plane).**
  - `POST /api/v1/apps:import` — create an app from files. `multipart/form-data`:
    `archive` (one `.zip`) **or** `files` (repeated; each part's filename is the relative path),
    `name` (3–120), `team`, `purpose` (optional, ≤ 500). Response `201 ImportResultOut` plus
    `app: AppOut`.
  - `POST /api/v1/apps/{app_id}/drafts/{draft}:import` — import into a draft; extra field
    `mode: Literal["replace","merge"] = "replace"`, `message` (≤ 500). Requires the caller to be
    an author of the app (as for commits). Response `201 ImportResultOut`.
  - `POST /api/v1/apps/{app_id}/drafts/{draft}/imports/{import_id}:apply-fixes`
    body `{"fix_ids": [str], "message"?: str}` → `201 ImportResultOut` (a new commit with the fixes;
    the report is re-run).
  - Schemas:

    ```text
    ImportResultOut {
      import_id: uuid, commit_sha: str, files_added: int, files_replaced: int, files_removed: int,
      manifest_generated: bool, entry: str,
      report: CheckReportOut,              # same schema as the existing draft check report
      fixes: list[FixHintOut]
    }
    FixHintOut {
      id: str,                             # stable within the import: "<code>:<file>:<line>"
      code: str,                           # check code, e.g. "html.inline_script"
      file: str, line: int | None,
      kind: Literal["auto","guided"],
      title_key: str,                      # "fix.<code>.title"
      explain_key: str,                    # "fix.<code>.explain"
      patch: str | None                    # unified diff for kind=auto, None for guided
    }
    ```
  - Limits (problem codes in brackets): archive ≤ 10 MiB compressed and ≤ 25 MiB uncompressed
    (`import_too_large`), ≤ 500 entries (`import_too_many_files`), compression ratio per entry
    ≤ 100 (`import_compression_ratio`), no absolute paths, `..`, drive letters, symlinks, devices
    or encrypted entries (`import_path_invalid`), names normalised to NFC and unique
    case-insensitively (`import_duplicate_path`), `.git/`, `node_modules/` and `__MACOSX/` dropped
    with an info finding. The existing bundle limits (2 MiB per file, 10 MiB total) then apply
    through the normal check pipeline.
  - A single top-level folder in the archive is stripped. A single `.html` file becomes
    `index.html` (`import.single_html`). Without `papaia-studio.yaml` the server writes a minimal
    manifest (`reach: private`, no permissions, `purpose` from the request) and adds
    `import.manifest_generated`.
  - The import is an ordinary commit (`via = "upload"`, author = caller); every check runs; a
    release still needs the normal publish flow. Trail event `draft.imported` with file counts and
    the archive digest (no file names).
  - Migration `0011_bundle_imports`: table `bundle_imports(id uuid pk, tenant_id, app_id fk, draft,
    commit_sha, created_by, archive_sha256, file_count, fixes jsonb, created_at)`; rows older than
    30 days are deleted by the existing jobs runner.
- **Core.** New pattern check `js.inner_html` (warn) for assignments to `innerHTML` and
  `outerHTML`, calls of `insertAdjacentHTML`, `document.write`/`writeln`,
  `createContextualFragment` and `srcdoc` assignments, in app files (vendored files whose hash is in
  the vetted list are exempt, S3). Message: en "This code writes HTML from a string. Browsers block
  this inside apps (Trusted Types), so it will fail at run time. Build elements with
  `document.createElement` and set `textContent`.", de equivalent.
  Fix engine `papaia_studio_core.checks.fixes`:
  `propose_fixes(bundle: Bundle, report: CheckReport) -> tuple[FixHint, ...]` and
  `apply_fixes(bundle: Bundle, hints: Sequence[FixHint]) -> Bundle` (pure; deterministic output).

  | Finding | Kind | Fix |
  |---|---|---|
  | `html.inline_script` | auto | move each inline script to `inline-<n>.js`, reference with `<script type="module" src>` |
  | `html.inline_handler` | guided | snippet with `addEventListener` |
  | `url.external` on a `<script src>` of a vetted library (S3) | auto | rewrite to `vendor/<name>@<version>/<file>` and add the vendored files |
  | `url.external` other | guided | download, vendor, list in the lockfile |
  | `js.network_api` | guided | snippet for `studio.data.view` / `studio.data.call`, link to the catalog |
  | `js.inner_html` with a string literal containing no `<` | auto | `textContent =` |
  | `js.inner_html` other | guided | snippet building elements |
  | `js.browser_storage` | guided | snippet for `studio.store` with the table declaration |
  | `manifest.missing` | auto | the generated minimal manifest (already applied on import) |

  CLI: `papaia-studio check --fix` applies the auto fixes locally (same engine).
  Message keys `fix.<code>.title` and `fix.<code>.explain` in `papaia_studio_core.messages`.
- **Console.** "Start from files" on `NewAppPage` (`/my-apps/new`) and "Upload files" in the
  builder toolbar. Drop zone with a keyboard-accessible button fallback, folder selection
  (`webkitdirectory`) and ZIP. Result view: summary line, findings grouped by severity, per finding
  a "Fix automatically" button (auto) or an expandable "How to fix" panel (guided) with copyable
  snippet, "Apply selected fixes", re-check status in an `aria-live="polite"` region. i18n namespace
  `upload.*` (`upload.title`, `upload.dropHint`, `upload.chooseFolder`, `upload.chooseZip`,
  `upload.summary`, `upload.fixAuto`, `upload.howToFix`, `upload.applySelected`,
  `upload.manifestGenerated`, `upload.limits`) plus `errors.codes.import_*`.
- **Tests.**
  - core: `test_inner_html_check.py` (each sink, vendored exemption), `test_fixes.py` (every auto
    fix: before/after fixture, re-check removes the finding, idempotent).
  - control-plane `test_import.py`: zip bomb, traversal, symlink, encrypted entry, duplicate case,
    entry/size limits, single HTML, generated manifest, merge vs replace, author and `via`, trail
    event without file names, `apply-fixes` creates a second commit.
  - console vitest `UploadDialog.test.tsx`, `FixList.test.tsx`; axe on the dialog.
  - full-stack `tests/e2e/full-stack/upload.spec.ts`: fixture `fixtures/generated-dashboard.zip`
    (inline script, Chart.js from a CDN, `innerHTML`, `fetch`) → four findings → auto fixes → only
    the guided `fetch` finding remains → edit in the builder → checks pass → preview renders.

### M6: deprovisioning revokes CLI and builder grants and sessions (SR-10)

Decision: [ADR-0036](../adr/0036-identity-deprovisioning-and-revocation-feed.md).

- **Purpose.** CLI and builder grants outlived an IdP deactivation by up to 12 hours; browser
  sessions until idle or expiry.
- **Owners.** control-plane (SCIM effects, revocation feed, admin action), gateway (back-channel
  logout, feed polling, grant refresh), console (admin action), deploy (Keycloak back-channel URL,
  variables), docs-templates (operations guide).
- **Control plane.**
  - Migration `0005_subject_revocations`:
    `subject_revocations(id uuid pk, tenant_id, seq bigint unique (global sequence), sub,
    kind varchar(24), sid varchar(255) null, device_id uuid null, reason varchar(32), created_by
    varchar(64), created_at)`. `kind ∈ {deactivated, deleted, logout_all, logout_session,
    groups_changed, kiosk_device_revoked}`.
  - Writers: SCIM `active=false` or `DELETE /Users` → `deactivated`/`deleted`; SCIM group
    membership change (`PATCH /Groups` add/remove, `PUT /Groups`) → `groups_changed` for each
    affected subject; gateway report (below) → `logout_all`/`logout_session`; admin action →
    `logout_all` with reason `admin`; kiosk device revoke (S9) → `kiosk_device_revoked`.
  - Every write bumps `kill_switch_state.version` so the gateway's existing 1-second poll notices.
    `GET /internal/v1/killswitch/version` gains `revocation_seq: int`.
  - `GET /internal/v1/revocations?after_seq=<int>&limit=<1..500>` →
    `{"items":[{"seq":int,"tenant":str,"sub":str,"kind":str,"sid":str|null,"device_id":str|null,"at":datetime}],"last_seq":int}`.
  - `POST /internal/v1/tenants/{tenant}/revocations` body `{"sub":str,"kind":"logout_all"|"logout_session","sid":str|null}` → `202`.
  - `GET /internal/v1/tenants/{tenant}/principals/{sub}` →
    `{"active":bool,"groups":[str],"roles":[str],"department":str|null,"updated_at":datetime}`.
  - `POST /api/v1/admin/users/{sub}:revoke-access` (role `platform_admin`, step-up) body
    `{"reason": str (10..500)}` → `202 {"revocation_seq": int}`; trail `principal.access_revoked`.
  - Leaver handling of 0.1 (handover tasks) is unchanged.
- **Gateway.**
  - `POST /gw/v1/auth/backchannel-logout` (OIDC Back-Channel Logout 1.0;
    `application/x-www-form-urlencoded`, field `logout_token`). Validate signature against the IdP
    JWKS, `iss`, `aud` = gateway client id, `iat` within 5 minutes, `events` contains
    `http://schemas.openid.net/event/backchannel-logout`, `sub` and/or `sid` present, **no** `nonce`,
    `jti` not seen (table `gateway.logout_jti`, kept 10 minutes). Answer `200` with
    `Cache-Control: no-store`, `400` on any failure (no detail in the body).
    Effect: with `sid` → delete the sessions with that `idp_sid`; with only `sub` → delete all
    sessions **and** revoke all OAuth grants and tokens of the subject, drop cached exchanged
    tokens; then report to the control plane (`POST /internal/v1/tenants/{t}/revocations`).
  - The session stores the IdP `sid` from the ID token at sign-in (`sessions.idp_sid`).
  - Feed polling: when `revocation_seq` grows, fetch `/internal/v1/revocations?after_seq=` and apply
    within the same poll cycle (≤ 2 s): `deactivated`/`deleted`/`logout_all` → delete sessions,
    revoke grants and tokens, drop exchanged-token cache entries; `logout_session` → delete sessions
    with that `sid`; `groups_changed` → mark the subject's grants for refresh;
    `kiosk_device_revoked` → delete sessions with that `kiosk_device_id`. The last applied
    sequence number is kept in `gateway.revocation_state`.
  - Grant snapshot refresh: before a grant's token is used, if `identity_refreshed_at` is older than
    `PAPAIA_STUDIO_GRANT_REFRESH_SECONDS` (default 900, range 60–3600) or the grant is marked,
    fetch `/internal/v1/tenants/{t}/principals/{sub}`; inactive → revoke the grant and answer
    `session_expired`; otherwise replace groups and roles in the grant identity.
  - Reason and error codes: none new for apps (`session_expired`); security events
    `backchannel_logout_rejected`, `grant_revoked_deprovisioned`.
- **Deploy.** Keycloak client templates (Compose dev realm and add-on) set
  `backchannel.logout.url = <public>/gw/v1/auth/backchannel-logout` and
  `backchannel.logout.session.required = true`; reverse proxies route the path to the gateway
  without CSRF or session requirements. SCIM tokens documented for the add-on.
- **Console.** Administration → Users → user drawer: action "End all sessions and sign-ins"
  (confirmation dialog with reason, step-up). Keys `adminArea.users.revokeAccess`,
  `adminArea.users.revokeAccessConfirm`, `adminArea.users.revokeAccessDone`.
- **Tests.**
  - gateway `test_backchannel_logout.py`: valid token by `sid` and by `sub`; replayed `jti`, wrong
    `aud`, `nonce` present, missing events, bad signature → 400 and nothing deleted.
  - gateway `test_revocation_feed.py`: each kind's effect, ≤ one poll cycle, persisted sequence number,
    grant refresh after group change and after 15 minutes.
  - control-plane `test_revocations.py`: SCIM deactivate/delete/group patch produce rows and bump the
    version; feed paging; admin action needs step-up and role; trail event.
  - full-stack `user-story-identity.spec.ts` (console builder adds the case): deactivate the user in
    the dev Keycloak with back-channel logout → the browser session and a CLI token stop within
    5 seconds.

### M7: MS SQL data views and a SQL driver abstraction

Decision: [ADR-0039](../adr/0039-sql-drivers-and-data-view-identity-modes.md).

- **Purpose.** ERP, TMS/WMS, MES and trade software in medium-sized firms run on MS SQL Server.
- **Owners.** gateway (drivers, guard), control-plane (validation), console (source form), deploy
  (test profile), docs-templates (guide).
- **Gateway.** Package `papaia_studio_gateway.sql`:

  ```python
  class SqlDriver(Protocol):
      dialect: Literal["postgres", "mssql"]

      async def open(self, source: DataSourceConfig, secrets: SecretResolver) -> None: ...
      async def close(self) -> None: ...
      async def fetch(
          self,
          query: CompiledQuery,
          *,
          timeout_ms: int,
          max_rows: int,
          user_context: UserContext | None,
      ) -> SqlResult: ...


  @dataclass(frozen=True, slots=True)
  class CompiledQuery:  # produced by compile_view(definition, params, dialect)
      text: str
      params: Mapping[str, object]


  @dataclass(frozen=True, slots=True)
  class SqlResult:
      columns: tuple[str, ...]
      rows: tuple[tuple[object, ...], ...]
      truncated: bool
  ```

  - `postgres`: the existing psycopg path moved behind the protocol (no behaviour change).
  - `mssql`: pure-Python TDS driver `python-tds` (MIT; no ODBC in the image), calls run in a
    bounded thread pool of `pool_max_size`. DSN reference format
    `mssql://<user>@<host>:<port>/<database>?encrypt=strict` (also `encrypt=on` with
    `trust_server_certificate=false` only); password from `credential_ref`. Connection sets
    `ApplicationIntent=ReadOnly`, `SET TRANSACTION ISOLATION LEVEL READ COMMITTED`,
    `SET LOCK_TIMEOUT <timeout>`, a query timeout, and reads at most `max_rows + 1` rows.
  - Statement guard `papaia_studio_gateway.sql.guard.check(text, dialect)`: exactly one statement,
    starts with `SELECT` or `WITH`, no `INTO`, `EXEC`/`EXECUTE`, `OPENROWSET`, `OPENQUERY`,
    `OPENDATASOURCE`, `xp_`/`sp_` procedures, `WAITFOR`, `BULK`, `DBCC`, `;` outside string
    literals, comments stripped first. Applied at control-plane validation **and** before each run.
    Named parameters `:name` are compiled to the driver's placeholder style; values are never
    interpolated.
  - Errors: `view_source_unavailable` (existing behaviour for connection failures),
    new `view_query_rejected` (guard; should never happen after validation).
- **Control plane.** `DataSourceIn.kind` accepts `mssql`; DSN reference parsed and validated
  (`422 data_source_dsn_invalid`); view SQL checked with the same guard
  (`422 view_sql_forbidden_construct`, the problem body names the construct). Creating an MS SQL
  source is a pending creation (B-4EYES).
- **Console.** Data catalog → sources → "Add source": kind select with "Microsoft SQL Server";
  fields host, port (default 1433), database, user, encryption (`strict` default, `on`),
  credential reference; help text "Use a login with read-only rights (db_datareader)". Keys
  `adminArea.catalog.source.kindMssql`, `…encryption`, `…readOnlyHint`.
- **Deploy.** Compose profile `mssql-test` with `mcr.microsoft.com/mssql/server:2022` pinned by
  digest (`ACCEPT_EULA=Y`, Developer edition) and a seed script creating a read-only login; used
  only by tests.
- **Docs.** `docs/connectors/data-views-mssql.md`: read-only login, encryption, views over ERP
  tables, k-minimum, params from claims, what the platform identity means (S5).
- **Tests.** gateway `test_sql_guard.py` (each forbidden construct, comment and string tricks),
  `test_sql_compile.py` (placeholders per dialect), `test_mssql_driver.py` against a fake TDS
  layer (timeouts, truncation, read-only intent), `test_mssql_integration.py`
  (`@pytest.mark.mssql`, runs when `PAPAIA_STUDIO_TEST_MSSQL_DSN` is set: aggregation with
  `k_min`, parameter from a claim, timeout, `INSERT` refused by the guard and by the login).
  control-plane `test_data_sources_mssql.py`.

### M8: works-council information feed with objection period

Decision: [ADR-0040](../adr/0040-works-council-feed-and-objection-workflow.md).

- **Purpose.** Organisations with a works council need to see every app that touches the agreed
  categories, object within a period, and have an objection block the app. The 0.1 page only
  listed apps with a computed deadline; nothing happened at the deadline or on objection.
- **Owners.** control-plane (feed, workflow, jobs, notifications), core-cli-mcp (preset fields),
  console (feed UI, author status), docs-templates (framework agreement template).
- **Rules.**
  - Preset `works_council.enabled = false` → no feed items, no holds.
  - Release requested for an app whose `metadata.purpose_category` is in
    `works_council.allowed` → feed item `status = open`, `objection_deadline = requested_at +
    objection_period_days` (calendar days, end of day in the tenant time zone).
    `feed_mode = hold_until_deadline`: the release is not promoted before the deadline even when
    reviews are done (`409 works_council_pending` on promote). `live_during_period`: it may go live;
    an objection then freezes the app.
  - Category `case_by_case` → feed item `status = awaiting_decision`; the release's review requires
    the `works_council` approver role (existing review flow); the item mirrors the review state.
  - `forbidden` stays a blocking check (`manifest.purpose_forbidden`).
  - A new release of the same app creates a new item only if its capability diff touches classes
    `employee`/`personal`, the reach, or the purpose category; otherwise the previous consent carries
    over (recorded on the item as `carried_from`).
  - Objection (role `works_council`, not `works_council_reader`) before the deadline →
    `status = objected`; the release stays held (`409 works_council_objection`), a live app gets
    freeze reason `works_council_objection`. After the deadline, objections are refused
    (`409 objection_period_over`).
  - Resolution: `withdraw-objection` (works council) → `open` again if before the deadline, else
    `deemed_consented`; `record-agreement` (works council, body names the agreement reference) →
    `agreed`. Only these two actions lift the hold or freeze.
  - Deadline job (existing jobs runner, every 5 minutes): `open` items past the deadline →
    `deemed_consented`; held releases continue promotion (trail `wc.deemed_consent`).
  - Notifications (existing `notifications` table, role `works_council`): `wc.item_published`,
    `wc.deadline_near` (2 days before), `wc.objection_raised` (to app owners, without the
    objecting person's name), `wc.deemed_consent`. Optional mail digest through
    `PAPAIA_STUDIO_CP_SMTP_URL` (§5 S12 shares the format; content: app name, category, deadline,
    console link; no personal data). *Superseded by ADR-0056: the variable is replaced by the
    gateway-delivered outbox (see §9.3, M8).*
- **Migration** `0006_works_council_feed`:
  - `wc_feed_items(id uuid pk, tenant_id, app_id fk, release_id fk, category varchar(16),
    purpose_category varchar(64), summary jsonb, status varchar(24), objection_deadline timestamptz
    null, carried_from uuid null, published_at, decided_at null, agreement_ref varchar(200) null)`.
    `summary` = `{classes, reach, audience_size, sources:[display names visible to compliance
    readers], aggregating_only: bool, k_min}`.
  - `wc_objections(id uuid pk, tenant_id, item_id fk, raised_by varchar(255), reason text,
    raised_at, withdrawn_at null, withdrawn_by null)`.
- **API.**
  - `GET /api/v1/works-council/feed?status=open|objected|awaiting_decision|deemed_consented|agreed&page_token=`
    (roles `works_council`, `works_council_reader`) → `Page[WcFeedItemOut]`.
  - `GET /api/v1/works-council/feed/{item_id}` → `WcFeedItemOut` with `objections: [WcObjectionOut]`.
  - `POST .../{item_id}:object` body `{"reason": str (10..4000)}` → `WcFeedItemOut`.
  - `POST .../{item_id}:withdraw-objection` body `{"note": str (0..1000)}`.
  - `POST .../{item_id}:record-agreement` body `{"agreement_ref": str (3..200), "note": str}`.
  - `WcFeedItemOut {id, app:{id, slug, name, team}, release_number, category, purpose_category,
    summary, status, objection_deadline, days_left: int|None, published_at, decided_at,
    agreement_ref, can_object: bool}`.
  - The existing `GET /api/v1/compliance/works-council` stays as a compatibility alias for one
    release (marked deprecated in OpenAPI).
  - Problem codes: `works_council_pending`, `works_council_objection`, `objection_period_over`,
    `role_required`.
- **Console.** Compliance → Works council: tabs "Open", "Objected", "Awaiting decision",
  "Decided"; item drawer (purpose, classes as labels, reach, audience size, sources,
  "aggregated only, at least k people" note, deadline with days left); "Raise objection" dialog
  (reason, step-up), "Withdraw objection", "Record agreement". Author side: the release page and
  My apps show "Waiting for the works council until <date>" or "Objection raised by the works
  council". Keys `worksCouncil.feed.*`, `worksCouncil.object.*`, `myApps.release.wcPending`,
  `myApps.release.wcObjection`, `errors.codes.works_council_*`, `errors.codes.objection_period_over`.
- **Docs.** `docs/compliance/works-council.md` and the framework agreement template: feed,
  objection period, deemed consent, blocking, what the platform cannot promise.
- **Tests.** control-plane `test_works_council_feed.py` (time frozen with the existing clock
  fixture): allowed → held → deadline → deemed consent → promoted; objection → promote 409 → withdraw
  after deadline → deemed consent; live mode → objection freezes; reader cannot object; objection
  after deadline 409; case-by-case needs the works-council review; carry-over rule; notifications
  and trail events. Console vitest for the feed page; full-stack
  `tests/e2e/full-stack/works-council.spec.ts` with the dev users `works-council` and `q3-builder`.

### M9: size profiles as shipped presets

Decision: [ADR-0037](../adr/0037-size-profiles-as-shipped-presets.md).

- **Purpose.** The rule set fits organisations of 300–1000 people with their own IT. Smaller ones
  choke on it, larger ones lack feed, SCIM and HA. Four shipped profiles replace "write your own
  YAML", without lowering any floor.
- **Owners.** core-cli-mcp (preset model, presets, floors, checks), control-plane (tenant
  settings, profile route, role minimums, post-review revert job), console (profile UI, hidden
  areas), docs-templates (`docs/governance/presets.md`, admin guide).
- **Profiles** (preset files under `packages/core/src/papaia_studio_core/presets/`):

  | Setting | `small` (≤ 50) | `professional` (≤ 150, § 203 StGB) | `midsize` / `codetermined` (150–1000) | `large` (> 1000, NIS2) |
  |---|---|---|---|---|
  | `visible_classes` | public … confidential | all eight | all eight | all eight |
  | `max_tier` | `H` (K blocked: `risk.tier_blocked`) | `K` | `K` | `K` |
  | T approvers | `[peer]` | `[peer]` | `[team_reviewer]` | `[team_reviewer]` |
  | H approvers | `[data_owner]` | `[data_owner]` | spec default | spec default + `iso` for egress |
  | K approvers | – | `[data_owner, dpo]` (floor) | `[data_owner, dpo]` | `[data_owner, dpo, iso]` |
  | `post_review` | T, H, 14 days, `on_overdue: revert_private` | T, H, 14 days, `revert_private` | off | off |
  | `qualification.short_share_module` | true | false | false | false |
  | Q3 for `professional_secret` | – | needs IdP attribute `ty_professional_secret` | attribute | attribute |
  | `role_minimums` | admin 1, killswitch 1 | admin 1, killswitch 2 | 2, 2 | 2, 2 |
  | `recertification_months` | all `null` (yearly inventory reminder only) | K: 12, others `null` | G/T 12, H/K 6 | G/T 12, H/K 6 |
  | `required_fields_from_team` | `purpose_owner` | `purpose_owner_deputy_k` | `full` | `full` |
  | `ui_hidden_areas` | data-flows, quotas, security-events, llm-models, policies | same | none | none |
  | `works_council.enabled` | false | false | `codetermined`: true, `midsize`: false | true |
  | `builder_clients_enabled` | true | true (ceiling `internal`) | true | false |
  | `service_view_max_class` | `internal` | `internal` | `confidential` | `confidential` |
  | `review_sample_rate` | 0.1 | 0.1 | 0.1 | 0.2 |

  The professional profile keeps the K floor (data owner **and** data protection officer). The
  workshop proposal "DPO only for a new source or LLM" would lower a floor and is not adopted; the
  profile documents that an external DPO can hold the role.
- **Tenant settings** (control plane, `TenantSettings`): `size_profile: Literal[...] | None`,
  `works_council_present: bool = False`, `escalation_contact: str | None` (role name or e-mail for
  post-review escalation), `internal_mail_domains: list[str]` (S12). Choosing a profile proposes
  the mapped preset through the existing policy approval (four eyes, step-up); a change to a profile
  with weaker settings counts as `weakens_protection`.
- **API.** `GET /api/v1/admin/profile` →
  `ProfileOut {size_profile, works_council_present, preset_name, pending_policy_id|None,
  hidden_areas:[str], role_minimums:{role:int}, role_counts:{role:int}, unmet:[role]}`;
  `PUT /api/v1/admin/profile` body `{size_profile, works_council_present}` → `202 ProfileOut`
  (pending policy) or `200` when nothing changes. `GET /api/v1/me` gains
  `ui_profile: {size_profile|None, hidden_areas:[str], works_council_features: bool}`.
- **Post-review revert** (`small`, `professional`): the jobs runner turns releases whose
  post-review is overdue into reach `private` for everyone but the owners (a system release with the
  same digest and visibility `private`), notifies the owners and `escalation_contact`; trail
  `release.post_review_reverted`.
- **Console.** Administration → Settings → "Organisation profile": four cards with one-line
  descriptions and the person ranges, a "works council present" switch, a comparison table of what
  changes, and the floors listed as "always on". Navigation hides `hidden_areas` (hiding only; the
  server still enforces and the pages stay reachable by URL with a note "hidden in this profile").
  Overview tile "Required roles" shows unmet minimums. Keys `adminArea.profile.*`.
- **Tests.** core `test_presets_profiles.py` (every profile loads; floors cannot be lowered: one
  test per floor tries to violate it in a custom preset and expects `PresetError`;
  `preset_for_profile` table), `test_risk_tier_blocked.py`. control-plane `test_profile.py` (proposal
  and approval, weaker profile needs four eyes, role minimums, `/me` `ui_profile`, revert job).
  console vitest `ProfilePage.test.tsx`, navigation hiding; full-stack `profile.spec.ts`: switch to
  `small` (second admin approves) → five areas vanish from the navigation, access simulator stays.

---

## 5. Should

### S1: app context assertion

Decision: [ADR-0034](../adr/0034-user-rights-to-the-source-and-app-context-assertion.md).

- **Purpose.** With `token_exchange` the MCP server sees the person's own Keycloak token and
  enforces the person's rights, but it cannot tell which app asks. Security officers, data
  protection officers and auditors asked for per-app attribution at the source (4 of 5 workshops),
  without duplicating rights in a second token.
- **Owners.** gateway (minting), core-cli-mcp (`packages/context-verifier`, test vectors),
  docs-templates (conformance document), external-mcp (EXT-1).
- **Header.** For every tool call on a connector with `auth_mode ∈ {token_exchange,
  legacy_passthrough}` and `context_assertion = send`, the gateway adds
  `X-Papaia-Studio-Context: <compact JWS>`:

  | Part | Value |
  |---|---|
  | JOSE header | `alg: ES256`, `kid` from the gateway JWKS, `typ: papaia-studio-context+jwt` |
  | `iss` | gateway issuer (same as STS tokens) |
  | `aud` | the connector audience (the `aud` of the exchanged token) |
  | `sub` | the `sub` of the exchanged token (the person) |
  | `act` | `{"sub": "app:<app_id>@<release_id>"}` |
  | `ty_app`, `ty_ver`, `ty_tenant` | app id, release id, tenant |
  | `ty_scope` | exactly one canonical scope, `tool:<connector>/<tool>:<access>` |
  | `ty_tok` | base64url (no padding) of SHA-256 over the exact bearer token string sent in `Authorization` |
  | `jti` | UUIDv4 |
  | `iat`, `nbf`, `exp` | `nbf = iat`, `exp − iat ≤ PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL` (default 60, range 10–60) |

  Never sent for `gateway_sts` (the STS token already carries the same claims) or `service_view`.
  Rights still come from the bearer token; the assertion adds no right.
- **Verifier** `packages/context-verifier` (distribution `papaia-studio-context-verifier`, import
  `papaia_studio_context_verifier`, dependencies `pyjwt[crypto]` only; MIT; added to the uv
  workspace and `PY_MEMBERS`):

  ```python
  @dataclass(frozen=True, slots=True)
  class AppContext:
      app_id: str
      release_id: str
      tenant: str
      scope: str
      subject: str
      jti: str


  class ContextVerifier:
      def __init__(
          self,
          *,
          issuer: str,
          audience: str,
          jwks: Mapping[str, Any],
          leeway_seconds: int = 10,
          replay_cache: ReplayCache | None = None,
      ) -> None: ...
      def verify(
          self,
          header_value: str,
          *,
          bearer_token: str,
          bearer_sub: str,
          tool: str | None = None,
          now: float | None = None,
      ) -> AppContext: ...


  class ContextError(Exception):
      code: Literal[
          "missing",
          "malformed",
          "signature",
          "issuer",
          "audience",
          "expired",
          "lifetime",
          "replay",
          "token_binding",
          "subject",
          "scope",
      ]
  ```

  Checks in order: ES256 only with a P-256 key by `kid`; `typ`; `iss`; `aud` single value; `exp`,
  `nbf`, `iat` with leeway and `exp − iat ≤ 60`; `jti` unseen (in-memory LRU, 120 s, pluggable);
  `ty_tok` equals SHA-256 of the presented bearer; `sub` equals the bearer's `sub`; when `tool` is
  given, `ty_scope` names that tool. Test vectors `packages/context-verifier/vectors/v1.json`
  (fixed P-256 test key, valid and invalid cases with the expected `code`) are the shared truth for
  other implementations.
- **Server modes** (documented in `docs/connectors/context-assertion.md`; implemented by EXT-1):
  environment `PAPAIA_STUDIO_CONTEXT_MODE = off | log | enforce` (default `off`),
  `PAPAIA_STUDIO_CONTEXT_ISSUER`, `PAPAIA_STUDIO_CONTEXT_JWKS_URL`. `log`: verify, log `ty_app` and
  `ty_ver` per call, never refuse. `enforce`: refuse a tool call without a valid assertion
  (`403` / tool error `denied: app context missing or invalid`).
- **Console.** Data catalog connector detail: "App context sent: yes/no" (read-only).
- **Tests.** gateway `test_context_assertion.py` (claims exact, `ty_tok` binding, lifetime,
  not sent for `gateway_sts`/`service_view`/`off`, new `jti` per call, kill switch still stops
  calls); verifier tests over all vectors plus replay; rights-proof step 6 (M2).

### S2: reviewer fallback, deputies and capacity metric

- **Purpose.** Reviews stalled whenever the one qualified reviewer was away (5 of 5 workshops).
- **Owners.** control-plane (deputies, escalation job, metric), core-cli-mcp (preset field),
  console (screens).
- **Rules.** A person may name deputies per approver role for a period. A deputy may decide a
  review if they hold the required role and qualification themselves at decision time; separation
  of duties applies to the deputy as to anyone. Escalation: at `due_at` the job notifies the deputies
  of the claimed reviewer, or all holders of the role; after `review_fallback.after_working_days`
  more, it notifies `notify_roles` (`reviews.escalated`). Required roles never change.
- **Migration** `0007_reviewer_deputies`: `reviewer_deputies(id uuid pk, tenant_id, principal_sub,
  deputy_sub, roles jsonb, valid_from timestamptz, valid_until timestamptz, created_at)`, check
  `principal_sub <> deputy_sub`, `valid_until > valid_from`, period ≤ 180 days; tightened to
  90 days by `0017_deputy_period_90_days` (one limit for the suite, STUDIO-P04). The new check is
  `NOT VALID`: entries recorded under the 180-day limit keep their end and are not shortened
  retroactively; only new entries are checked. Since `0021_deputy_period_configurable` the
  longest period is a customer setting (`PAPAIA_DEPUTY_MAX_DAYS`, 1 to 1095 days, default 90,
  shared with papaia-flow) enforced by the API; the fixed check is dropped (ADR-0074).
- **API.** `GET /api/v1/me/deputies` → `list[DeputyOut{id, deputy:{sub, display_name}, roles,
  valid_from, valid_until}]`; `POST /api/v1/me/deputies` body `{deputy_sub, roles, valid_from,
  valid_until}` (`422 deputy_not_qualified` when the deputy lacks a role); `DELETE
  /api/v1/me/deputies/{id}` → 204. `GET /api/v1/admin/reviewer-capacity` (admin readers) →
  `ReviewerCapacityOut {per_tier:[{tier, open, overdue, median_hours_to_decision_90d,
  role_holders, holders_with_deputy}], warnings:[Literal["no_holder","single_holder",
  "overdue_share_high"]]}`. Aggregates only, no per-person figures (works-council rule).
- **Console.** Qualification page section "My deputies" (add/remove, date range picker with
  keyboard support); Administration overview card "Review capacity" with the table and warnings.
  Keys `deputies.*`, `adminArea.capacity.*`.
- **Tests.** control-plane `test_reviewer_deputies.py` (deputy approves; deputy who is the author
  gets `separation_of_duties`; expired period refused; unqualified deputy 422; escalation
  notifications at both stages), `test_reviewer_capacity.py` (aggregates, warnings).

### S3: builder prompt pack and vetted libraries

Decision: [ADR-0038](../adr/0038-bundle-import-guided-fixes-and-vetted-libraries.md).

- **Purpose.** People generate apps with any chat assistant. Give the assistant the platform's
  rules up front, and give authors charts and UI helpers that pass the checks and run under the
  sandbox and Trusted Types.
- **Owners.** docs-templates (prompt pack, vendored files), core-cli-mcp (allowlist, check,
  builder tool), control-plane (route), console (copy button).
- **Prompt pack** `templates/prompt-pack/`: `rules.en.md`, `rules.de.md` (≤ 2 pages: SDK only, no
  network, no inline scripts, no `innerHTML`, no browser storage, vendored libraries from the list,
  manifest fields, how to declare data access, how to test with `papaia-studio dev`),
  `system-prompt.en.md`, `system-prompt.de.md` (copy-paste for any chat assistant),
  `examples/` (one dashboard, one form). `GET /api/v1/builder/prompt-pack?locale=de|en` →
  `{"locale": str, "markdown": str, "libraries": [VettedLibraryOut]}` (served from the core
  package data, see below). Builder MCP tool `get_build_rules(locale)` (read-only) returns the same.
- **Vetted libraries** `packages/core/src/papaia_studio_core/vetted/libraries.yaml` (core owns the
  list and hashes; docs-templates vendors the files under `templates/vendor-libs/<name>@<version>/`
  with their licence files):

  ```yaml
  - name: chart.js
    version: 4.4.4
    license: MIT
    purpose: charts (canvas)
    files:
      - {path: chart.umd.js, sha384: <hex>}
    trusted_types_safe: true
  ```

  Initial set: `chart.js`, `uplot` (with its CSS), `preact` and `htm` (UI without HTML strings),
  `@picocss/pico` (CSS only). A library joins only when `tests/e2e/vetted-libs.spec.ts` shows it
  rendering in the sandbox with Trusted Types and zero CSP reports.
  Check behaviour: a bundle file under `vendor/<name>@<version>/` whose SHA-384 matches an entry
  gets `dependency.vetted_library` (info) and is exempt from `js.*` pattern findings; a file under
  such a path whose hash differs gets `dependency.vetted_hash_mismatch` (block). Runtime protection
  (CSP, sandbox, prelude) applies to vetted files as to all others.
- **Console.** Builder toolbar "Build rules" opens a panel with the rules in the UI language and a
  "Copy for chat assistant" button; library list with versions. Keys `builder.rules.*`.
- **Tests.** core `test_vetted_libraries.py` (hash match exempts, mismatch blocks, list schema,
  every listed file exists in `templates/vendor-libs` with that hash); `tests/e2e/vetted-libs.spec.ts`
  (harness, all engines); builder-mcp `test_get_build_rules.py`; control-plane route test.

### S4: real document and tag classification

Decision: [ADR-0041](../adr/0041-document-classification-from-result-metadata.md).

- **Purpose.** Classes were set per tool. A Paperless search returning an HR document was labelled
  like any other document. Labels must follow the document.
- **Owners.** core-cli-mcp (model), gateway (evaluation), control-plane (storage, four eyes),
  console (catalog editor), deploy (add-on example), external-mcp (EXT-3).
- **Model** (`papaia_studio_core.catalog.DocumentClassification`):

  ```yaml
  document_classification:
    tools: [search_documents, get_document]   # tools whose results are classified
    items: results            # top-level key holding the item list; "" = the result is one item
    attribute: tags           # dotted path inside an item, ≤ 3 segments
    match_on: name            # name | id
    rules:
      - {match: hr, class: employee}
      - {match: health, class: special}
    when_unreadable: highest_rule_class   # highest_rule_class | refuse
  ```

  Item class = max(tool class, classes of all matching rules). Items are read from MCP
  `structuredContent` (JSON text content is parsed when `structuredContent` is absent).
- **Gateway behaviour.** The result label is the join of all item labels (conservative: items
  the reader may not see still raise the frame, which closes the oracle of ADR-0030). Items whose
  class is above the reader's clearance are removed from the result (`ifc_rows_withheld` note).
  If the result cannot be parsed or an item lacks the attribute: `highest_rule_class` labels the
  whole result with the highest rule class; `refuse` fails the call with `data_class`.
  Decision notes: `doc_class_applied`, `doc_class_unreadable`.
- **Control plane.** Stored in `connectors.config`; every change is protection-relevant (four
  eyes, ADR-0030), also lowering a rule's class. Policy bundle carries it.
- **Console.** Connector detail → "Document classes": rules table editor (attribute, match, class
  select with class labels), preview "what happens when the attribute is missing". Keys
  `adminArea.catalog.docClasses.*`.
- **Deploy.** Add-on `connectors.yaml` gets a commented example for Paperless (`attribute: tags`,
  `match_on` per EXT-3 finding).
- **Tests.** core model validation; gateway `test_document_classification.py` (labels per item,
  frame raised by withheld items, clearance filtering, unreadable modes, rules cannot lower below the
  tool class); control-plane four-eyes test for rule changes.

### S5: data views: platform identity marked, capped, and PostgreSQL user context

Decision: [ADR-0039](../adr/0039-sql-drivers-and-data-view-identity-modes.md).

- **Purpose.** A `service` view runs with the platform's database login; the person is limited
  only by groups, claim parameters and `k_min`. That contradicts "always the person's rights"
  unless it is visible, capped, and avoidable.
- **Owners.** core-cli-mcp (policy rule, preset field), gateway (user context, checks),
  control-plane (identity field, validation, launch data), console (badges).
- **Marking.** `ViewOut.identity_mode`, catalog card and app data sheet show "Runs with platform
  rights" for `service`; `LaunchOut.data_access[]` items gain `identity: Literal["person","platform"]`
  and the frame bar's data-access summary shows a badge when any is `platform`. Keys
  `runner.dataAccess.platformIdentity`, `catalog.platformIdentity`, `dataSheet.identity.*`.
- **Cap.** Core rule (§2.5): a `view:` scope on a `service` view with class above
  `preset.service_view_max_class` → `service_view_class`. The control plane refuses to create or
  approve such a view (`422 view_class_exceeds_service_max`).
- **User-context mode** (data source `kind: postgres`, `identity: user_context`): per query, in the
  same transaction, the gateway runs
  `SELECT set_config('papaia_studio.user', %(user)s, true), set_config('papaia_studio.groups', %(groups)s, true)`
  (`groups` as a JSON array) before the view query. The source enforces row-level security
  policies that read `current_setting('papaia_studio.user', true)`. On first connect and every
  pool refresh the gateway checks `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname =
  current_user`; if either is true the source is unusable (`view_source_unavailable`, security
  event `view_source_bypasses_rls`). Views on such a source have `identity_mode = user_context` and
  are not capped by `service_view_max_class`.
- **User-token mode** (`identity: user_token`, for `rest`, `odata` dialect and `powerbi`): the
  gateway exchanges the person's token (same `token_exchange` block and allowlist as connectors)
  and calls the source with it. Used by C4 and C9.
- **Docs.** `docs/connectors/data-views-identity.md` with an example RLS policy, the role
  requirements (`NOBYPASSRLS`, not table owner) and when to use which mode.
- **Tests.** core `test_policy_service_view_cap.py`; gateway `test_user_context_postgres.py`
  (real PostgreSQL from the existing test fixture: two people see their own rows, a
  `BYPASSRLS` login is refused, settings are transaction-local and never leak into the next pooled
  query); control-plane validation tests; console badge test; full-stack: the identity probe view
  shows "Runs with platform rights".

### S6: forms with PDF output and photo capture

Decision: [ADR-0042](../adr/0042-device-features-through-the-shell.md).

- **Purpose.** Inspection checklists, damage reports and acceptance records need photos and a PDF,
  on phones and tablets. The app frame must stay without camera access.
- **Owners.** console (shell capture dialog, SDK `media`), gateway (attachments, PDF form layout),
  core-cli-mcp (manifest `media`, column type), control-plane (store schema validation),
  docs-templates (`form-capture` template).
- **SDK** (`@papaia-studio/sdk`, protocol minor version bump, `PROTOCOL.md` updated):

  ```ts
  studio.media.capturePhoto(opts?: { maxEdge?: number /* px, 640..4096, default 2048 */ })
    : Promise<{ attachmentId: string; width: number; height: number; bytes: number; mime: "image/jpeg" }>;
  studio.media.read(attachmentId: string): Promise<Blob>;
  ```

  Bridge methods `media.capture` (shell-handled) and `media.read` (gateway). Errors:
  `MediaCancelledError` (person closed the dialog), `KilledError`, `PolicyError` (scope missing).
- **Shell.** `media.capture` opens a shell-origin modal: "Take photo" (live preview with
  `getUserMedia` when the shell's own `Permissions-Policy` allows `camera=(self)`; the iframe keeps
  `allow` = none) and "Choose file" (`<input type="file" accept="image/*" capture="environment">`).
  The shell decodes, scales to `maxEdge`, re-encodes as JPEG (quality 0.85) through a canvas, which
  drops EXIF (location, device), and uploads to `POST /gw/v1/attachments`.
- **Gateway.** `POST /gw/v1/attachments` (session, CSRF, frame id; body `image/jpeg`, ≤ 10 MiB)
  → `201 {"id": uuid, "width", "height", "bytes"}`. Checks: release declares `media:photo`; magic
  bytes JPEG; dimensions ≤ 4096; label = the `media` permission's declared class (the photo is new
  data typed in by the person; the declared class says how sensitive the author expects it to be).
  `GET /gw/v1/attachments/{id}` (frame-bound) streams the bytes and raises the frame label. Store
  columns of type `attachment` accept only attachment ids of the same app; the row label joins the
  attachment label. Erasure (subjects) and retention cover attachments (`owner_sub`, `expires_at`
  from the table retention).
- **PDF.** `export.create("pdf", {layout: "form", title, sections:[{heading, fields:[{label,
  value}]}], attachments:[id]})`: server-rendered A4 PDF with the photos, a cover with app name,
  version, generation time and the data class; the export label check of ADR-0020 applies.
- **Shareable.** A form app is shared like any app (reach, deep link `/a/<slug>`); a finished PDF
  can be sent through a mail target (S12) or downloaded.
- **Template** `templates/form-capture/`: inspection checklist with photo per item, signature
  field as typed name plus timestamp (no drawn signature), PDF output, store table with
  `attachment` column; works in German and English.
- **Tests.** gateway `test_attachments.py` (scope required, size, magic bytes, label propagation
  to store rows and frames, other app's id refused, erasure), `test_pdf_form_layout.py`; console
  vitest for the capture dialog (focus trap, escape, labels); full-stack `media.spec.ts` (Chromium
  with a fake camera, all engines with the file chooser): the uploaded fixture JPEG contained GPS
  EXIF, the stored image has none; the app frame still cannot call `getUserMedia`;
  `templates.spec.ts` covers `form-capture`.

### S7: Entra ID directly (including group overage) and Keycloak federation

- **Purpose.** Two of five organisations sign in with Entra ID directly; it was never run.
- **Owners.** deploy (mock IdP and Graph, overlay, test), gateway (subject claim), docs-templates
  (federation guide).
- **Mock** `deploy/compose/mock-entra/` (small Python service, test only, never in production
  images): OIDC discovery and JWKS under `/<tenant-id>/v2.0`, authorisation code with PKCE (fixed
  test users, login form), tokens with `oid`, `tid`, pairwise `sub`, `groups` or, for the overage
  user, `_claim_names`/`_claim_sources`; on-behalf-of grant
  (`urn:ietf:params:oauth:grant-type:jwt-bearer`, `requested_token_use=on_behalf_of`); Graph
  `POST /v1.0/users/{oid}/getMemberObjects` (and `/me/getMemberObjects`) with paging.
- **Gateway.** `PAPAIA_STUDIO_CLAIM_SUBJECT` (default `sub`; Entra deployments set `oid`, because
  Entra's `sub` differs per application). The gateway uses `PAPAIA_STUDIO_GRAPH_BASE_URL`
  (exists as `graph_base_url`) so the mock can stand in. If the variable already exists under
  another name, keep the existing name and document it; do not add a second one.
- **Overlay** `deploy/compose/docker-compose.entra-mock.yml`; test
  `tests/e2e/entra/entra.spec.ts` (`PAPAIA_STUDIO_E2E_ENTRA=1`): direct sign-in, groups from the
  token, groups from Graph for the overage user, `oid` as subject in the catalog and the trail,
  `entra_obo` token exchange against the mock reaching the identity probe.
- **Docs.** `docs/guides/entra-id.md` (direct: app registration, group claims, overage,
  permissions `GroupMember.Read.All`, OBO for connectors) and `docs/guides/entra-keycloak-federation.md`
  (Entra as identity provider in Keycloak, group mapping, SSO session idle ≥ the gateway's idle
  timeout of 1 h and SSO max ≥ 8 h so refresh tokens outlive the platform session, token exchange
  inside Keycloak). Both state what was tested against the mock and what is untested against a
  real tenant.

### S8: chat-client builder over the builder MCP server

- **Purpose.** Non-developers build through a chat client (LibreChat in the papaia stack). The
  path was registered but never exercised.
- **Owners.** core-cli-mcp (protocol tests), docs-templates (guide), deploy (LibreChat config is
  already in the add-on; only checked).
- **Tests** `packages/builder-mcp/tests/test_protocol_conformance.py` using the official MCP Python
  client over Streamable HTTP against `create_app` with a fake gateway: unauthenticated request →
  401 with `WWW-Authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource"`;
  protected-resource metadata names the gateway as authorisation server; `initialize`;
  `tools/list` equals the snapshot `tests/fixtures/tools-list.json` (names, annotations, input
  schemas; includes `find_apps` and `get_build_rules`); the flow `find_apps` → `create_draft` →
  `apply_patch` → `run_check` → `request_publish` returns a console link and never publishes; data
  above `internal` is never returned to the builder channel.
- **Docs** `docs/guides/builder-chat-clients.md`: LibreChat setup from the add-on, first sign-in to
  the platform from the chat client, a walk-through with screenshots placeholders replaced at
  integration, limits (demo data and schemas only), troubleshooting.

### S9: kiosk and shift-terminal mode

Decision: [ADR-0042](../adr/0042-device-features-through-the-shell.md).

- **Purpose.** Shared terminals in production and warehouses: the next person must never work under
  the previous person's name.
- **Owners.** control-plane (device registry), gateway (device cookie, kiosk sessions,
  restrictions), console (kiosk shell), core-cli-mcp (policy rule), deploy (routes), docs-templates
  (guide).
- **Migration** `0008_kiosk_devices`: `kiosk_devices(id uuid pk, tenant_id, name varchar(120),
  location varchar(200), allowed_app_ids jsonb, idle_seconds int, max_session_minutes int,
  allow_export bool default false, secret_hash varchar(64) null, enrolment_code_hash varchar(64)
  null, enrolment_expires_at null, created_by, created_at, revoked_at null)`; `idle_seconds` 30 ≤
  x ≤ `preset.kiosk_max_idle_seconds`; `max_session_minutes` 5–720.
- **API.** Admin (`platform_admin`): `GET /api/v1/admin/kiosk-devices` → `list[KioskDeviceOut]`;
  `POST` body `{name, location, allowed_app_ids, idle_seconds, max_session_minutes, allow_export}`
  → 201; `PATCH /{id}`; `POST /{id}:revoke` → revocation feed `kiosk_device_revoked`;
  `POST /{id}:enrolment-code` → `{"code": "XXXX-XXXX", "expires_at"}` (10 minutes, shown once).
  Internal `POST /internal/v1/kiosk-devices:verify` body `{"tenant", "device_id", "secret"}` or
  `{"tenant", "enrolment_code"}` → device config or 404.
- **Gateway.**
  - `POST /gw/v1/kiosk/enrol` body `{"code"}` (no session; rate limit 5/min per address) → sets
    `__Host-ty_device` (HttpOnly, Secure, SameSite=Strict, Path=/, Max-Age 400 days) holding
    `<device_id>.<secret>`; the control plane stores only the hash.
  - On a browser with a valid device cookie, `/gw/v1/auth/login` always sends `prompt=login` and
    `max_age=0`, plus `acr_values` from `PAPAIA_STUDIO_KIOSK_ACR_VALUES` when set (badge, NFC or
    smart-card sign-in is configured in the IdP). The session gets `kind = kiosk`, the device's idle
    and maximum times, `kiosk_device_id`.
  - Kiosk sessions: control-plane routes limited to `me`, `apps/catalog` (only allowed apps),
    `apps/{ref}/launch`; RPC `export.create` refused unless `allow_export`; `egress.send`,
    `ui.copy` and `ui.openLink` refused; reason `kiosk_not_allowed`. Idle timeout enforced on the
    server; on expiry the session is deleted and the IdP session ended (`end_session_endpoint` with
    `id_token_hint`).
  - `GET /gw/v1/session` gains `kiosk: {device_name, idle_seconds, max_session_minutes}|null`.
- **Console.** Route `/kiosk`: full-screen start page with the device name, large tiles of the
  allowed apps, "Sign in" button; frame bar in kiosk sessions shows "Switch person" (signs out and
  returns to `/kiosk`) and an idle countdown dialog 20 seconds before the end (`role="alertdialog"`,
  "Continue" button). Route `/kiosk/enrol` with the code form. Admin page Administration → Kiosk
  devices (list, create, enrolment code dialog, revoke). Keys `kiosk.*`, `adminArea.kiosk.*`.
- **Deploy.** Proxies route `/gw/v1/kiosk/*`; docs for the IdP side (Keycloak WebAuthn or X.509
  for badges; the platform never reads badge data itself).
- **Tests.** control-plane `test_kiosk_devices.py`; gateway `test_kiosk.py` (enrolment code once,
  cookie flags, `prompt=login`, idle on the server, route and RPC restrictions, revoke ends sessions
  within one poll); full-stack `kiosk.spec.ts`: enrol, person A signs in and uses an app, switch,
  person B sees nothing of A (no state, no history), idle logout with a 30-second device.

### S10: "My data" (GDPR Art. 15 and 17 self-service)

- **Purpose.** Employees can see what the platform holds about them and request a copy or erasure
  without a ticket.
- **Owners.** control-plane, console, docs-templates.
- **API.** `GET /api/v1/me/data` → `MyDataOut {profile:{display_name, department, groups_count,
  roles}, qualifications:[{level, source, achieved_at, valid_until}], apps_owned:[{name, role}],
  legacy_tools_owned:int, store_rows:[{app_name, table_label, rows:int}], requests:[MyRequestOut],
  not_held:[Literal["access_log_identity","content","keystrokes","screen_time"]]}`. Store rows are
  counted with the existing subject search restricted to the caller's own `sub` (counts only).
  `POST /api/v1/me/data/requests` body `{"kind":"access"|"erasure","note":str(0..1000)}` (step-up)
  → `201 MyRequestOut{id, kind, status, created_at}`: creates a `subject_requests` row with
  `origin = "self"`, `subject_sub = caller`; the privacy coordinator's existing four-eyes flow
  completes it; the person sees the status. `GET /api/v1/me/data/requests`.
- **Migration** `0010_subject_request_origin`: `subject_requests.origin varchar(16) not null
  default 'coordinator'`, `subject_requests.subject_sub varchar(255) null`.
- **Console.** User menu → "My data" (`/me/data`): sections profile, qualifications, apps, data in
  apps (counts), "What is not stored about you" (pseudonymous access log, no content logging),
  buttons "Request a copy", "Request erasure" with explanation of the four-eyes step. Keys
  `myData.*`.
- **Tests.** control-plane `test_my_data.py` (only own data, counts, request creation, coordinator
  completes, another user's request invisible); console vitest; full-stack check in
  `user-story-identity.spec.ts`.

### S11: per-app `audit_relevant` flag

- **Purpose.** Under IFS, ISO 9001 or internal audit, some apps need review on every change, also
  text-only changes.
- **Owners.** core-cli-mcp (diff rule), control-plane (forced flag, gate), console (toggles).
- **Rule.** `capability_diff(old, new, *, force_review: bool = False)`: when `force_review` or
  `old.metadata.audit_relevant` or `new.metadata.audit_relevant`, any difference in bundle digest
  yields the diff entry `audit_relevant.any_change` and the release needs review at least at tier T;
  auto-promotion and sampling do not apply. Removing the flag is itself a capability change.
- **Forced flag.** Migration `0009_app_and_catalog_fields`: `apps.audit_relevant_forced bool
  default false`, `apps.audit_relevant_forced_by varchar(255) null`. `POST
  /api/v1/apps/{app_id}:set-audit-relevant` body `{"value": bool, "reason": str}` (roles
  `platform_admin`, `iso`; step-up). Setting `false` must be done by a different person than the one
  who set `true` (`403 four_eyes_required`). Trail `app.audit_relevant_changed`.
- **Console.** App manage page: switch "Review every change" (writes the manifest field via the
  builder), admin badge "Audit-relevant (set by administration)"; inventory column; frame bar info
  drawer line. Keys `myApps.auditRelevant.*`, `inventory.auditRelevant`.
- **Tests.** core `test_diff_audit_relevant.py`; control-plane `test_release_gates.py::test_audit_relevant_text_change_needs_review`,
  forced flag four eyes.

### S12: outbound mail and workflow webhooks as checked sinks

Decision: [ADR-0043](../adr/0043-outbound-mail-and-workflow-sinks.md).

- **Purpose.** Purchase requests, deadlines and escalations need mail and n8n workflows, as sinks
  under the same label checks as every other sink.
- **Owners.** gateway (mail delivery, counters), control-plane (target spec), console (SDK typing,
  config UI), deploy (SMTP test relay, variables), docs-templates (n8n verification guide and
  example workflow).
- **Targets** (config collection `egress-targets`, four eyes as today):

  ```yaml
  - channel: mail
    target: purchasing-approvals
    recipients: [einkauf@example.com]   # fixed; apps never choose addresses
    max_class: internal
    audience_groups: [purchasing]
    max_per_hour: 30
  - channel: workflow
    target: n8n-purchase-approval
    url: https://n8n.example.com/webhook/…
    max_class: personal
    audience_groups: [purchasing]
  ```

  Floors: recipients whose domain is not in `internal_mail_domains` may receive at most
  `preset.mail_external_max_class` (≤ `partner_contact`); `special` and `professional_secret` never
  go to mail.
- **Gateway.** `egress.send("mail", target, {subject: str ≤ 200, text: str ≤ 20000,
  attachments?: [exportId | attachmentId] (≤ 5 MiB total)})`. Plain text only (no HTML, so no
  tracking pixels or scripts), fixed headers `From: PAPAIA_STUDIO_SMTP_FROM`,
  `Auto-Submitted: auto-generated`, `X-Papaia-Studio-App: <app slug>`, footer naming the app and
  version. Label checks as for workflow egress, plus attachment labels. Rate limit per target and
  hour (`gateway.egress_counters`). Errors: `egress_mail_disabled`, `egress_recipient_not_allowed`
  (configuration error at load time), `ifc_egress_label`, `rate_limited`.
  Variables: `PAPAIA_STUDIO_EGRESS_MAIL_ENABLED` (default false), `PAPAIA_STUDIO_SMTP_HOST`,
  `PAPAIA_STUDIO_SMTP_PORT` (587), `PAPAIA_STUDIO_SMTP_STARTTLS` (true; `false` only allowed with
  port 465 implicit TLS via `PAPAIA_STUDIO_SMTP_TLS=implicit`), `PAPAIA_STUDIO_SMTP_USERNAME`,
  `PAPAIA_STUDIO_SMTP_PASSWORD_REF`, `PAPAIA_STUDIO_SMTP_FROM`.
- **Workflow (n8n).** Delivery exists. Add: guide to verify the gateway token in n8n (JWKS URL,
  `aud = egress:workflow/<target>`), example workflow export
  `docs/guides/examples/n8n-verify-papaia-studio.json`.
- **SDK.** `studio.egress.send(channel, target, payload)` typed and documented in `PROTOCOL.md`
  (the gateway method exists; the SDK exposes it).
- **Console.** Data catalog → "Outbound targets": list and form for mail and workflow targets with
  class and audience fields; app data sheet lists outbound targets. Keys `adminArea.egress.*`.
- **Tests.** gateway `test_egress_mail.py` with a local SMTP test server (`aiosmtpd`): delivery,
  plain text only, fixed headers, label refusal, external-domain floor, attachment label, rate
  limit, disabled switch; control-plane spec validation; full-stack optional (`PAPAIA_STUDIO_E2E_SMTP=1`,
  deploy adds a Mailpit test relay to the dev profile).

---

## 6. Could

Could items ship in 0.2 only in the scope stated here. Everything outside that scope is in the
deferred register (§9.3), not faked.

### C1: high-availability reference architecture

- **Purpose.** Organisations above about 500 people need replicas and a sizing statement.
- **Owners.** control-plane (single writer per repository, job leader), deploy (Helm, k6),
  docs-templates (reference architecture).
- **Control plane.** Git writes per app take `pg_advisory_xact_lock(hashtextextended('papaia-studio:git:' || tenant || ':' || app_id, 0))`
  for the whole commit (bundle store and repository on a shared volume, `ReadWriteMany`). The jobs
  runner runs only on the replica holding the session lock `papaia-studio:jobs`; others retry every
  30 s. No new table (`0012_git_write_locks` stays an empty placeholder migration that only bumps
  the revision, or is dropped by an ADR if Alembic tooling objects).
- **Helm.** Values `gateway.replicas` (default 2), `controlPlane.replicas` (default 2),
  `console.replicas`, `appHost.replicas`; `PodDisruptionBudget` per component; anti-affinity
  preferred; `redis.enabled` required when `gateway.replicas > 1` (schema validation); shared
  volume class value `storage.sharedClass`. `values.schema.json` updated.
- **Load test** `deploy/loadtest/k6/` (k6 scripts, pinned k6 image digest): sign-in through the
  dev Keycloak form, catalog, launch, `data.view` on the demo connector, `store.insert`; thresholds
  p95 < 500 ms for RPC and error rate < 0.5 %; `README.md` with how to run and how to report.
- **Docs** `docs/operations/high-availability.md`: topology, PostgreSQL HA options (operator-managed
  streaming replication, failover expectations, RPO/RTO), Redis, shared volume, kill-switch
  latency under replicas, sizing table filled **only** with measured values from the k6 run
  (until measured: "not measured" in the cell).
- **Tests.** control-plane `test_git_write_lock.py` (two concurrent commits to one app serialise,
  none lost), `test_job_leader.py`; deploy `test_helm_ha.py` (`helm template` with replicas 3:
  PDBs, Redis required, anti-affinity).

### C2: offline-capable mobile use (honest scope)

Decision: [ADR-0042](../adr/0042-device-features-through-the-shell.md).

- **Scope in 0.2.** An installable shell (web app manifest, service worker on the **shell
  origin** caching only the console's static assets, never API answers or app bundles) and an
  offline queue for **inserts** into store tables an app declares in `spec.offline.tables`, only
  when the table's class ≤ `preset.offline_max_class` (floor: ≤ `internal`). No offline reads, no
  updates or deletes, no kiosk devices (refused).
- **Owners.** console (PWA, queue), gateway (idempotent insert), core-cli-mcp (manifest and
  checks), docs-templates (limits page).
- **Queue.** Shell IndexedDB store `offline-queue`; each entry encrypted with AES-GCM using a
  non-extractable `CryptoKey` kept in IndexedDB, tagged with a hash of the person's `sub`; flushed
  only when a session of the same person exists; entries older than 72 h are discarded with a
  notice. The page says plainly what this protects (copying the browser's files) and what it does
  not (someone using the unlocked device and browser profile).
- **Gateway.** `store.insert` accepts `offline: {entry_id: uuid, queued_at: datetime}`; duplicate
  `entry_id` → success without a second row (`gateway.offline_receipts`); policy reason
  `offline_not_allowed` when not declared or above the class.
- **Update 2026-11-16 (ADR-0057 amendment).** Idempotent end to end: the shell sends the entry id
  with the first online attempt as `idempotency_key` and reuses it for the replay; receipt and rows
  commit in one transaction (gateway migration 6 adds `ids` and `rows_digest`), a duplicate gets
  the first ids back.
- **Tests.** core checks; gateway `test_offline_insert.py`; console vitest for the queue (crypto,
  person tag, expiry); full-stack `offline.spec.ts` (Chromium, `context.setOffline`).

### C3: DATEV CSV pattern with freshness

- **Scope.** File-backed data views (described for 0.1 in the roadmap and ADR-0006 but not
  implemented; docs-templates corrects the roadmap) with a DATEV format reader and a freshness
  indicator.
- **Owners.** gateway (file driver), control-plane (source kind validation), docs-templates
  (pattern guide and template), deploy (mount).
- **Data source** `kind: file`: `path` relative to `PAPAIA_STUDIO_FILE_SOURCES_DIR` (read-only
  mount; `..` and absolute paths refused), `format: csv | datev_extf`, `encoding` (default
  `utf-8`; `cp1252` for DATEV), `delimiter` (`;` for DATEV), `decimal: "," | "."`. `datev_extf`
  skips the format header line and reads the column header from line 2.
  View definition for file sources: `{columns: [..], filters: [{column, param}], group_by?: [..],
  aggregates?: [{column, fn: sum|count|avg|min|max}]}`; no SQL.
- **Freshness.** `data.view` results carry `meta.as_of` (file modification time, UTC);
  the SDK exposes it; templates show "Data as of <date>" and warn when older than a view-defined
  `stale_after_hours`.
- **Template** `templates/datev-deadlines/` and guide `docs/guides/datev-csv-pattern.md`
  (export from DATEV, drop folder, schedule, class `confidential` or `professional_secret`, which
  needs the K path).
- **Tests.** gateway `test_file_views.py` (DATEV fixture with synthetic data, cp1252, decimal comma,
  path escape refused, freshness, k-minimum on aggregates).

### C4: dropped (2026-11-16)

- **Update 2026-11-16.** The item is dropped: the owner runs no system of that ERP vendor, so every vendor-specific
  guide, example and deferred entry is removed. What was built under it stays as a generic feature:
- **Scope (kept, generic).** REST data source `dialect: odata` for read-only OData v2/v4 entity
  sets (for example Microsoft Dynamics 365 or Business Central): `$select`, `$filter` built from
  view parameters with OData literal escaping, `$top` = `max_rows + 1`, `$format=json`, following
  `__next` / `@odata.nextLink` up to the row cap. Identity `service` (technical user) or
  `user_token` (S5).
- **Owners.** gateway, docs-templates (`docs/connectors/odata.md`).
- **Tests.** gateway `test_odata_dialect.py` (escaping, paging cap, v2 and v4 shapes, refusal of
  write verbs).

### C5: write actions to source systems (design only)

- **Scope in 0.2.** A design note `docs/architecture/approved-actions.md` (docs-templates): an
  "approved action" is a write tool with a fixed argument schema, four eyes at configuration,
  per-call confirmation in the shell, an idempotency key the gateway passes downstream, and a trail
  entry per call. **No code, no manifest field in 0.2** (roadmap 2.x). Listed in the deferred
  register.

### C6: preset and policy editor in the console

- **Owners.** console (editor), control-plane (routes), core-cli-mcp (field metadata).
- **Core.** `papaia_studio_core.presets.field_metadata() -> list[PresetFieldMeta]` with name,
  type, allowed values, floor description key `preset.floor.<field>`, help key
  `preset.help.<field>`.
- **API.** `POST /api/v1/presets:validate` body `{"yaml": str}` →
  `{"valid": bool, "errors":[{"field": str, "code": str, "message_key": str}]}`;
  `GET /api/v1/policies/{policy_id}/diff?against=active` → `{"unified_diff": str, "changes":[{field,
  old, new, weakens: bool}]}`. Proposal and approval use the existing `/policies` routes (four eyes).
- **Console.** Administration → Policies → "New preset from …": form generated from field
  metadata with a YAML tab, live validation, diff view against the active preset with weakening
  changes highlighted, "Propose" (a second person approves). Keys `adminArea.policies.editor.*`.
- **Tests.** control-plane route tests; console vitest for form ↔ YAML round trip and diff view.

### C7: penetration-test preparation and internal red team

- **Owners.** docs-templates (package), deploy (test-account script).
- **Package** `docs/security/pentest/`: `scope.md` (components, origins, out-of-scope),
  `rules-of-engagement.md`, `test-accounts.md` (roles and qualifications per account),
  `threat-model-map.md` (threat-model entries → tests that cover them), `red-team-checklist.md`
  (the attacks of the 2026-11 reviews as repeatable steps). Script
  `deploy/scripts/pentest-accounts.sh` creates the accounts in a staging Keycloak through its admin
  API (no real data, refuses to run against a realm that has more than the listed test users).
- **Tests.** deploy `test_pentest_accounts_script.py` (shellcheck clean, dry-run output).

### C8: German screenshots, no former product name

- **Owners.** console (spec), docs-templates (references).
- **Change.** `screenshots.spec.ts` reads `PAPAIA_STUDIO_E2E_SCREENSHOT_LOCALES` (default `en`)
  and writes `docs/screenshots/<locale>/<page>-<scheme>-<device>.png`; the German guides under
  `docs/guides/de/` link the `de` set. The images are regenerated at integration from a fresh stack
  (B-SHOT), which removes the former product name from every image.
- **Tests.** The spec itself; a docs link check (`deploy/tests/test_docs_links.py` or the existing
  link check) that every referenced screenshot exists.

### C9: Power BI semantic model reuse

- **Scope.** Data source `kind: powerbi` with `identity: user_token` (on-behalf-of to the Power BI
  API audience): view definition holds a DAX query against `executeQueries` of one dataset;
  parameters are typed (number, date, enumerated string) and inserted as escaped DAX literals;
  results from `results[0].tables[0].rows`. Base URL configurable for tests
  (`PAPAIA_STUDIO_POWERBI_BASE_URL`, default `https://api.powerbi.com`).
- **Owners.** gateway, docs-templates (`docs/connectors/power-bi.md`: tenant settings needed,
  row-level security in the model applies because the person's token is used).
- **Tests.** gateway `test_powerbi_driver.py` against a mock (literal escaping, user token used,
  error mapping, row cap).

---

## 7. Knowledge-map integration

Decision: [ADR-0044](../adr/0044-knowledge-map-integration.md). The knowledge-map repositories
and their pull requests are not changed.

### KM-1: declaration in the add-on manifest

- **Owner.** deploy.
- **Change.** `deploy/papaia-addon/papaia-app.yaml` gets a `knowledge:` block with one source
  `papaia-studio.apps` (system "Internal apps (papaia Studio)", access via the MCP server
  registered in LibreChat under the server key of the add-on's LibreChat configuration,
  `key_tools: [find_apps]`, `best_for`, `freshness: live`, `coverage`, `topics`
  (`tools.internal-apps` with synonyms in English and German), `not_covered`, `example_queries`,
  `counter_examples`, `required_roles: []`, `governance_proposal: {classification: internal,
  personal_data: none}`), as proposed in the integration analysis, in English.
- **Generation placeholder.** The add-on API generation that introduces the `knowledge:` key is
  **undecided** (generation numbers collide between the main branch and the 1.9.0 release line).
  `requires.addon_api` stays `2`. Directly above it stands the marker comment
  `# ADDON_API_KNOWLEDGE_GENERATION: @UNDECIDED@ (see deploy/papaia-addon/README.md, "Knowledge map")`.
  Cores without the key ignore unknown keys, so nothing breaks. The README section explains that
  the value is set once the core maintainers decide, and that until then the declaration is read
  only by cores that already understand the key.
- **Tests.** deploy `test_addon_knowledge.py`: block validates against a local schema copy of the
  documented fields, `requires.addon_api == 2`, the marker comment is present exactly once, no
  owner names, `key_tools` names exist in the builder MCP tool snapshot (S8 fixture).

### KM-2: `find_apps` in the builder MCP server

- **Owner.** core-cli-mcp.
- **Tool.** `find_apps(purpose: str (3..500), limit: int = 10 (1..25))`, read-only annotation.
  Calls `GET /api/v1/apps/similar?purpose=` with the caller's own builder token (so only apps the
  person may open are compared). Returns
  `{"items":[{"name","purpose","team","tier","link":"<public>/a/<slug>","score"}],
  "legacy_tools": int, "note": str}`; no owner names, no ids, no data classes beyond the tier.
  `create_draft` adds `similar_apps` (top 3 with score ≥ 0.5) to its answer as a hint; it never
  blocks.
- **Tests.** builder-mcp `test_find_apps.py` (shape, no owner fields, limit, caller token used,
  hint in `create_draft`), snapshot in S8.

### KM-3: optional knowledge-map connector

- **Owner.** deploy.
- **Change.** `deploy/papaia-addon/integration/papaia-studio-optional/knowledge-map-connector.yaml`:
  `auth_mode: token_exchange`, `audience: mcp-knowledge-map`,
  `url: http://papaia-studio-link-knowledge-map:8000/mcp`, `knowledge_source` unset (the map is not a
  data source of itself), tools `find_knowledge_source`, `plan_lookup`, `describe_source`,
  `list_topics` (all `read`, `class: internal`); **not** `report_outcome` (it would put people's
  request texts into the map's telemetry). Link service `papaia-studio-link-knowledge-map`
  (profile `knowledge-map`) after the existing link pattern, target from
  `PAPAIA_STUDIO_KNOWLEDGE_MAP_MCP_TARGET`, network `PAPAIA_STUDIO_KNOWLEDGE_MAP_NETWORK`;
  `COMPOSE_PROFILES` pattern extended by `knowledge-map`; audience mapper `mcp-knowledge-map` in the
  Keycloak client template. README: `KM_ALLOWED_AZP` must contain `papaia-studio-gateway` when the
  operator sets an allowlist; re-pin the connector after a map server upgrade (`schema_drift`).
- **Tests.** deploy `test_addon_connectors.py::test_knowledge_map_connector` (no `report_outcome`,
  read only), profile pattern test, mapper test.

### KM-4: `knowledge_source` on connectors

- **Owners.** core-cli-mcp (catalog field), control-plane (column, API, config-as-code).
- **Change.** Migration `0009_app_and_catalog_fields`: `connectors.knowledge_source varchar(128)
  null`. `ConnectorIn`/`ConnectorOut` field; the field is in `_DIRECT` (it changes no data flow).
  Add-on connectors: `paperless.docs`, `qdrant.collections`, `wiki.pages` (ids the operator can
  adjust to their map entries).
- **Tests.** control-plane catalog tests (direct apply, validation pattern); core loader test.

### KM-5: builder hint "where is data for your purpose"

- **Owners.** gateway (endpoint), console (block on `NewAppPage`).
- **Gateway.** `POST /gw/v1/builder/knowledge-hints` (session, CSRF) body `{"purpose": str (3..500)}`
  → `{"available": bool, "hints":[{"source_id": str, "system": str, "kind":
  "studio_connector"|"not_connected"|"reference", "connector": str|null, "suggested_scopes":[str]}]}`.
  Enabled when `PAPAIA_STUDIO_KNOWLEDGE_MAP_URL` is set (REST base of the map server) and a
  connector with audience `mcp-knowledge-map` exists (its `token_exchange` block is reused).
  The gateway exchanges the person's token for that audience, calls the map's routing endpoint
  (`POST /api/v1/route`), and maps results to studio connectors by `knowledge_source`. A connector
  the person may not use is reported as `not_connected` (the map already filtered by the person's
  roles; the platform reveals no more than "ask the administrators"). Timeout 3 s; failures give
  `{"available": false, "hints": []}`. Nothing is logged except counts.
- **Console.** `NewAppPage`: below the similar-apps block, "Where data for this purpose lives"
  with the three cases worded as in the analysis; hidden when `available` is false. Keys
  `newApp.knowledge.*`.
- **Tests.** gateway `test_knowledge_hints.py` (mapping, unusable connector → `not_connected`,
  timeout, disabled), console vitest.

### KM-6: governance responsibility split and class mapping

- **Owners.** docs-templates (document), core-cli-mcp (mapping constant and contract test).
- **Docs** `docs/governance/knowledge-map.md`: which product enforces (the platform, per app and
  call) and which reports (the map, per installation); one leading place per fact (model location
  and coarse source classification: the map; tool, view and collection classes, per-app
  enforcement and the tool inventory: the platform); legacy-tool names are never exported
  automatically (amnesty promise); optional manual export of legacy tools the owner releases as
  knowledge stores is deferred; the navigator assistant template (`find_apps` →
  `find_knowledge_source` → `create_draft`) as a documented example.
- **Core.** `papaia_studio_core.knowledge.CLASS_MAPPING: Mapping[DataClass, tuple[str, str]]`
  (classification, personal_data) exactly as the table in that document (`public → (public,
  none)`, `internal → (internal, none)`, `partner_contact → (internal, ordinary)`, `personal →
  (confidential, ordinary)`, `employee → (confidential, ordinary)`, `confidential → (confidential,
  unknown)`, `special → (strictly_confidential, special)`, `professional_secret →
  (strictly_confidential, unknown)`); test that every class is mapped and that the document's table
  equals the constant. Model locations: `local → local`, `eu → eu_hosted`, `third_country →
  third_country_contracted` with a processor agreement, else `third_country`.

---

## 8. External MCP repositories

Changes go to branches of the external repositories; the product owner decides when they are
merged. The rules of §0.2 apply to these repositories as well.

| Id | Repository | Branch | Change | Tests |
|---|---|---|---|---|
| EXT-1 | `qdrant-rbac`, `mediawiki-mcp-rbac`, `paperless-mcp-rbac` (the last based on its public GitHub repository) | `feat/papaia-studio-context` | Optional verification of `X-Papaia-Studio-Context` per §5 S1 (modes `off`/`log`/`enforce`, variables `PAPAIA_STUDIO_CONTEXT_*`), log `ty_app`/`ty_ver` per tool call, refuse a mismatching tool in `enforce`. Implemented in each repository's own language and style against the test vectors (copied with attribution into the repository's tests). Paperless: also hide `delete_document`-style tools from documentation examples for the platform. Qdrant: README note that `grant_access`/`revoke_access` must not be in an app catalog. | Each repository's test suite plus vector tests; default mode `off` changes nothing (regression test). |
| EXT-2 | `mediawiki-mcp-rbac` | same branch | `OIDC_ADDITIONAL_AUDIENCES` (comma list) accepted on the bearer path only (the login proxy keeps `client_id == OIDC_AUDIENCE`), so operators who named the audience `mcp-wiki` keep working; README section "Use with papaia Studio" (read-only tools, bot-account limitation). | Token with an additional audience accepted on `/mcp`, refused when not listed. |
| EXT-3 | `paperless-mcp-rbac` | same branch | Determine whether `search_documents`/`get_document` results carry tag names or ids; if not, add `tags` (names) to `structuredContent` of each document. Report the field path and `match_on` value for S4 in the builder's report. | Result shape test. |

---

## 9. Integration order, acceptance and deferred register

### 9.1 Order

1. **Wave 0** (core-cli-mcp): §2 entirely, messages, schema, `core-messages.json`. Other builders
   start at once against the names in §2.
2. **Waves 1** (parallel): control-plane, gateway, console, deploy, docs-templates, external-mcp.
3. **Integration**: regenerate `openapi.json` → console API types →
   `core-messages.json`; `make lint test`; `make compose-up && make smoke`; full-stack Playwright in
   three engines; rights proof (M2) with what is pullable; screenshots (B-SHOT, C8) in `en` and `de`.
   Each builder's report lists anything it could not verify alone.

### 9.2 Definition of done (every item)

- Code, tests and docs as listed; `make lint` and `make test` green for the owned members.
- New user-facing strings in `de` and `en`; new screens pass axe (WCAG 2.2 AA) in light and dark
  and at 320 px width.
- New environment variables in every deployment artefact and in `configuration.md`.
- Trail events and security events as listed.
- Deferred parts are in §9.3 and in `docs/roadmap.md`, never described as present.

### 9.3 Deferred register (explicit, documented in the roadmap by docs-templates)

| Item | Deferred part | Why | Interim |
|---|---|---|---|
| M2 | Two-hour real-stack run; step 6 (assertion logged by the servers); wiki leg needs a local build of the wiki MCP server | needs a real stack / no server release logs the assertion / image not public | suite steps 1–5 passed with Paperless, Qdrant and wiki on 2026-11-16 (overlay README); manual protocol `rights-proof-acceptance.md`; skipped legs reported as skipped |
| M3 | Closed 2026-11-16: wiki writes run as the person's own wiki account (see §4 M3 update) | – | – |
| M8 | Closed 2026-11-16: the works-council mail digest ships. `PAPAIA_STUDIO_CP_SMTP_URL` (§4 M8) is **replaced** and does not exist: the control plane composes the digest into an outbox and the gateway delivers it over its mail relay (`PAPAIA_STUDIO_CP_WC_DIGEST_*` in the control plane, `PAPAIA_STUDIO_NOTICE_MAIL_ENABLED` and `PAPAIA_STUDIO_SMTP_*` in the gateway, [ADR-0056](../adr/0056-works-council-mail-digest-through-the-gateway.md), [configuration.md](../operations/configuration.md)) | – | – |
| S1 | Server-side `enforce` as default | servers must opt in | default `off`, `log` recommended |
| S7 | Test against a real Entra tenant | no tenant in CI | mock-based tests; Keycloak federation recommended |
| S9 | Badge/NFC reading in the platform | belongs to the IdP | IdP authenticators via `acr_values` |
| C1 | Sizing numbers on target hardware | need measurements on that hardware | k6 script; laptop measurement of 2026-11-16 in high-availability.md (30 VUs pass, 40 fail RPC p95, gateway CPU-bound); target rows "not measured" |
| C2 | Offline reads, updates, deletes; offline on kiosk devices; starting an app without a connection | data protection and conflict handling; app bundles are on the app-host origin, which the shell worker cannot cache | insert-only queue ≤ `internal` while an app is open |
| S6, C2, C6 (console) | Closed 2026-11-16: shell photo dialog, shell offline queue and service worker, preset editor delivered ([ADR-0057](../adr/0057-photo-capture-and-offline-queue-in-the-shell.md), ADR-0048 amendment); the earlier console deferral of ADR-0048 no longer applies | – | – |
| C4 | Dropped 2026-11-16 (no target system of that ERP vendor); nothing deferred, the generic OData dialect stays | – | – |
| C5 | Approved write actions | roadmap 2.x | design note only |
| KM-1 | Final `requires.addon_api` generation | owner decision on generation numbering | marker `@UNDECIDED@`, value stays `2` |
| KM | Export of legacy tools as map `reference` entries; consistency check against the map's governance file; four-tier model locations in the LLM catalog | could-items of the analysis | documented in `docs/governance/knowledge-map.md` |
| Keycloak | Dedicated exchange client scope with minimal claims | needs Keycloak realm design work | audience mappers on the gateway client as in 0.1 |
