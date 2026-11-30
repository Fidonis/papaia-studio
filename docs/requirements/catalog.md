# Requirements catalog

This catalog is the single list of product requirements for papaia Studio. It was derived from a
structured requirements workshop with twelve stakeholder roles (see [stakeholders.md](stakeholders.md))
and adjusted after an independent design review (see [review-resolution.md](review-resolution.md)).
The technical realisation is specified in [spec.md](../architecture/spec.md); where the two differ
in wording, the spec is binding.

## How to read this catalog

- **ID**: stable, never renumbered. Withdrawn requirements keep their ID.
- **Priority**: MUST / SHOULD / MAY for the product at 1.0, independent of the release in which
  it ships.
- **Sources**: the roles that raised or shaped the requirement.
- **Release**: the first release that delivers the requirement (`0.1`, `0.2`, `0.3`, `1.0`, `2.x`).
  `0.1 / 0.2` means a first part ships in 0.1 and the rest in 0.2, as described in the text.
  See [roadmap.md](../roadmap.md).
- **Notes**: spec section, design review finding (`RF-nn`), or the reason for a change.

### Status after the release 0.2 workshops

Five workshop simulations with mid-sized organisations produced the release 0.2 backlog (contract
[backlog-0.2-contract.md](../architecture/backlog-0.2-contract.md)). Requirements it touches, with
the release in this catalog unchanged unless noted:

| Requirement | 0.2 item | Status note |
|---|---|---|
| DAT-03, DAT-10 | C3, M7, C9, S5 | File-backed views move to 0.2 (correction of the 0.1 claim); MS SQL, generic OData and Power BI views added (C4 dropped); identity modes per data source |
| IAM-09 | S7 | Entra directly and through Keycloak federation; tested against a mock, not a real tenant (deferred) |
| GOV-12 | M6 | Revocation feed, back-channel logout and grant refresh close review finding SR-10 |
| GOV-03 | M9, C6 | Four organisation profiles; preset editor in the console (moved forward from 1.0) |
| GOV-20 | S2 | Reviewer fallback and capacity metric |
| WC-02, WC-05 | M8 | Feed with objection period, deemed consent and blocking |
| PRIV-06 | S10 | Self-service "My data" in addition to the coordinator's flow |
| EGR-03 | S12 | Workflow webhooks and mail moved forward from 0.3; web search stays in 0.3 |
| OPS-07 | C1 | Reference architecture in 0.2; measured sizing still open (deferred) |
| QUA-09, OPS-10 | C7 | Penetration-test package; the external test itself stays in 1.0 |
| MIG-10 | C5 | Approved write actions: design note only (2.x) |

The full deferred register is in the [roadmap](../roadmap.md#deferred-from-02-register).

### Source role abbreviations

| Code | Role |
|---|---|
| CISO | Chief information security officer / information security officer (ISO) |
| DPO | Data protection officer |
| WC | Works council / staff council |
| OPS | IT operations |
| USR | End user (business user) |
| CDV | Citizen developer (power user building apps) |
| DEV | Professional developer |
| MGT | Management / executive board |
| AUD | Internal audit |
| ENA | Enablement / learning and development |
| PRD | Product strategy |
| RT | Red team |
| HD | Helpdesk / L1 support (added after design review) |
| RV | Design review |

### Groups

| Prefix | Group | Prefix | Group |
|---|---|---|---|
| IAM | Identity and access | PRIV | Data protection |
| RUN | Sandbox and runtime | WC | Co-determination (works council) |
| DAT | Data access and connectors | LOG | Audit and logging |
| EGR | Egress channels and data loss | OPS | Operations |
| LLM | LLMs inside apps | DX | Developer experience |
| GOV | Lifecycle and review | UX | End-user experience |
| VER | Versioning | BLD | Assisted building (builder) |
| QUA | Qualification as permission | STA | Reuse and standalone operation |
| MFR | Manufacturer obligations | MIG | Sprawl containment and migration |

---

## IAM: Identity and access

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| IAM-01 | No token in the browser (BFF) | The gateway acts as backend-for-frontend. The browser holds only an opaque, first-party session cookie on the shell origin (`__Host-` prefix, HttpOnly, Secure, SameSite=Lax) plus a CSRF token. App code holds no cookie and no token at all. | MUST | RT, DEV, CISO | 0.1 | spec §3, §4. Changed from "SameSite=Strict cookie on app origin" (RF-03). |
| IAM-02 | Gateway as token service (STS) | The gateway validates the IdP session and mints its own tokens per downstream call (lifetime ≤ 300 s, audience per connector, claims for app, version, actor, scopes). Token exchange (RFC 8693 / on-behalf-of) only for downstreams that require IdP tokens. | MUST | PRD, RT, DEV | 0.1 / 0.2 | STS 0.1; token exchange 0.2. ADR-0002. |
| IAM-03 | No token passthrough | Passthrough of user tokens only as an explicit legacy mode per connector, flagged red in the inventory and forbidden for classes ≥ `personal`. | MUST | RT, CISO, AUD | 0.1 | `auth_mode: legacy_passthrough` |
| IAM-04 | Role deny-list for app tokens | Configured admin and break-glass roles are never copied into tokens minted for apps. | MUST | RT, OPS | 0.1 | |
| IAM-05 | Effective rights | Effective rights = user rights ∩ app permissions ∩ data-class policy ∩ author ceiling (while the release is unreviewed). Prevents the confused-deputy attack. | MUST | CISO, RT, DEV | 0.1 | spec §5.3 |
| IAM-06 | Tool- and argument-level scopes | Scopes name connector tool and access (`read`, `write`, `delete`), optionally constrained on arguments. Destructive actions require confirmation. | MUST | RT, OPS, CISO | 0.1 | ADR-0009 (closed operator set) |
| IAM-07 | Connectors verify audience and app claim | Connectors operated with papaia Studio verify audience, app claim and scope. Verified by contract tests in CI. A single token valid for several connectors is not acceptable. | MUST | RT, DEV, AUD | 0.1 | |
| IAM-08 | Generic OIDC with claim mapping | Roles, qualification levels, works-council, DPO and reviewer roles map to arbitrary claims or groups (Keycloak, Entra ID, Authentik, ZITADEL, ADFS). No local user administration beyond a principal cache. | MUST | OPS, PRD, WC | 0.1 | |
| IAM-09 | Tested Entra ID path | Documented and tested: group overage (Graph lookup), v1/v2 tokens, app roles, on-behalf-of for Graph. | MUST | PRD, DEV, CISO | 0.1 / 0.2 | Login, groups, overage 0.1; OBO 0.2 |
| IAM-10 | Fine-grained administrative roles | Kill switch, subject search, log re-identification, policy change and connector management are separate permissions, not one "admin". | MUST | OPS, RT, DPO | 0.1 | |
| IAM-11 | No app composition | Apps cannot call other apps until a bounded delegation chain is specified. | SHOULD | RT | 0.1 | Enforced by design: no app-to-app RPC exists. |
| IAM-12 | Guest identity class | The data model distinguishes employee, guest (for example B2B guest, volunteer, member without company account) and service principals from the first schema version. Guests are Q0 by default. | MUST | RV, PRD | 0.1 / 2.x | Data model 0.1, guest UI and external forms 2.x (RF-10) |

## RUN: Sandbox and runtime

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| RUN-01 | Separate registrable domain for app content | App bundles are served from a registrable domain distinct from the shell, the IdP, the intranet and mail, under a content-addressed path per tenant and release digest. | MUST | RT, CISO | 0.1 | Changed from "subdomain per app" (RF-03); opaque origin makes per-app subdomains unnecessary. |
| RUN-02 | TLS without per-app IT work | A new app causes no DNS or certificate work. One certificate for the user-content host suffices. | MUST | OPS, PRD | 0.1 | Wildcard/acme-dns no longer required. |
| RUN-03 | Path-based fallback | *Withdrawn.* The opaque-origin iframe on a separate domain makes the path-based layout the default design, not a fallback. | — | OPS, CISO, MGT | — | Superseded by RUN-01 |
| RUN-04 | Complete CSP | `default-src 'none'`, `connect-src 'none'`, `form-action 'none'`, `worker-src 'none'`, `base-uri 'none'`, `frame-ancestors` = shell, no inline scripts. Tenant-adaptable template, but `connect-src` stays `'none'`. Trusted Types are not relied on as a control. | MUST | RT, CISO | 0.1 | spec §3; RF-03 |
| RUN-05 | Navigation and side-channel hardening | Sandbox without `allow-same-origin`, `allow-top-navigation` and `allow-popups-to-escape-sandbox`; Permissions-Policy denies camera, microphone, geolocation, USB, payment and similar; clipboard and downloads only through SDK calls. | MUST | RT | 0.1 | |
| RUN-06 | No persistence in the browser | Apps cannot register service workers or use cookies, localStorage or IndexedDB (opaque origin). Kill switch revokes the app's session context. | MUST | RT, CISO | 0.1 | Clear-Site-Data no longer needed |
| RUN-07 | Platform frame bar | A non-overlayable frame bar shows app name, owner, status (draft/team/reviewed), data access summary and "report problem". | MUST | RT, USR, WC | 0.1 | |
| RUN-08 | No login forms in apps | Password inputs and IdP-like forms are blocked by the check pipeline. | MUST | RT | 0.1 | spec §12 |
| RUN-09 | In-browser computation | Pyodide / DuckDB-WASM with a curated, mirrored package set; no `pip install` at runtime. | SHOULD | OPS, DEV, PRD, CDV | 0.3 | `runtime: python-wasm` |
| RUN-10 | Server apps | Only after a stable static runtime: managed base image, gVisor, network per app, no egress except gateway, no access to container network, metadata or cluster API, resource limits. Background jobs only through data views, never with a shared service account. | MAY | OPS, RT, DPO | 2.x | `runtime: server` |
| RUN-11 | Public statement on Python | The roadmap states when and how Python arrives so that business units do not move to local notebooks. | SHOULD | MGT, CISO | 0.1 | [roadmap.md](../roadmap.md) |

## DAT: Data access and connectors

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| DAT-01 | Administrator-curated connector catalog | Only administrators register connectors: URL, auth mode, tools with access level, data class per tool, processor agreement and third-country status. Builders cannot enter endpoints. | MUST | OPS, DPO, CISO | 0.1 | |
| DAT-02 | Tool pinning | MCP tool schemas are pinned per release (schema hash). A server update never widens rights silently: diff, compatibility report, trail entry, deny `schema_drift` until re-pinned. | MUST | OPS, DEV, RT, AUD | 0.1 | |
| DAT-03 | Data views | Named, parameterised, read-only queries (SQL view, Graph query, REST) with fixed result schema, data owner, class, purpose, retention, version, recertification and kill switch. Credential only in the connector configuration. Apps never send free-form queries. | MUST | CISO, CDV, DPO, WC, OPS, DEV, PRD, RT, MGT, AUD | 0.1 / 0.2 | PostgreSQL and REST views 0.1; file-backed views (corrected: not in 0.1), MS SQL, OData, Power BI 0.2; Graph/SharePoint through connectors. First-class data path (ADR-0006, RF-02, RF-04). |
| DAT-04 | Server-side aggregation with minimum group size | For personal and employee data, views enforce k ≥ 5 (configurable upward) server-side. Optional row filters from user claims. | MUST | WC, DPO, CDV | 0.1 | |
| DAT-05 | Standard connectors | SQL read-only (PostgreSQL, MS SQL), Graph/SharePoint, CSV/XLSX, REST, MCP over Streamable HTTP. ERP view packages (for example proALPHA, Microsoft Dynamics 365 Business Central, abas) as data-view bundles. | MUST | PRD, CDV, MGT, USR | 0.2 / 1.0 | ERP packages 1.0 |
| DAT-06 | Conformant MCP servers | Supported: MCP servers that accept the gateway issuer and check audience, app claim and scope; and token-exchange-capable downstreams. A conformance catalog defines minimum standards (audience check, scope granularity, tool schemas, deprecation policy). Arbitrary third-party servers expecting IdP tokens are not supported except in legacy mode. | MUST | CISO, DEV, RV | 0.1 | Reworded (RF-04) |
| DAT-07 | Rate limits and circuit breakers | Per user, app, tool and backend; protects against refresh loops and slow exfiltration; clear message on backend outage. | MUST | OPS, CISO, RT | 0.1 / 0.2 | ADR-0019 |
| DAT-08 | Revoke a scope without republish | Individual scopes or views can be revoked centrally; the app remains. | MUST | OPS | 0.1 | Kill switch level `scope`/`view` |
| DAT-09 | Structured tool results | Tools used by dashboards and forms declare an `outputSchema` and return `structuredContent`; free-text results are only usable for LLM context. | MUST | RV, DEV | 0.1 | RF-04; part of conformance catalog |
| DAT-10 | View from file | A data owner can turn an uploaded file into a shared, classified, versioned data view. This is the only way upload data becomes shareable. | MUST | RV, DPO, CDV | 0.2 | ADR-0007 (RF-02) |

## EGR: Egress channels and data loss

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| EGR-01 | Data class model | `public < internal < partner_contact < personal < employee < confidential < special < professional_secret`. Classes attach to connector tools, views and collections / tag sets. Unknown class = highest. Labels may be imported (document tags, sensitivity labels) but are verified in pilots before routing relies on them. | MUST | DPO, CISO, USR, WC | 0.1 | spec §5.1; RF-12 |
| EGR-02 | LLM routing by data class | The gateway enforces: `special` and `professional_secret` only to `local` backends; `personal` and above only to EU backends with processor agreement; third-country backends only without personal data. Training use is documented per model. | MUST | DPO, CISO, MGT, PRD | 0.1 | |
| EGR-03 | Every channel is its own scope | Export, workflow webhooks (with a description of what the workflow does), web search, mail: declared individually and approved per class. | MUST | DPO, WC, RT, AUD | 0.1 / 0.3 | Export 0.1; other channels 0.3 |
| EGR-04 | No open proxy | Web search and webhooks only against an allowlist; no data in query strings; target URLs validated. | MUST | RT | 0.3 | |
| EGR-05 | Export by class | `public`/`internal` free and logged; `personal`/`confidential` a separate scope with volume threshold; `employee`/`special` only from aggregating views or after approval. Users are told beforehand what is possible. | MUST | CISO, USR, CDV, AUD | 0.1 | |
| EGR-06 | Platform exporter | Only the platform generates files: escaping against formula and CSV injection, cover sheet with app, version, data timestamp, class, date. | MUST | RT, AUD | 0.1 | |
| EGR-07 | Store inherits class | App tables carry `effective_class = max(declared, observed)`. | MUST | CISO, DPO | 0.1 | |

## LLM: LLMs inside apps

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| LLM-01 | System prompt bound to release | System prompts are part of the reviewed release; changes are capability changes. | MUST | RT, WC | 0.1 | |
| LLM-02 | Connector data is untrusted | Data from connectors enters the context marked as untrusted. LLM output is never rendered as HTML unfiltered. | MUST | RT | 0.1 | |
| LLM-03 | No tools by default | Tool use by the LLM is its own scope; write tools only with human confirmation. | MUST | RT, CISO | 0.1 / 0.3 | No tools in 0.1; tool scope with confirmation 0.3 |
| LLM-04 | Quotas by team and cost centre | Enforced per person (against loops), displayed only per team, app and cost centre. Hard budgets with prior warning. | MUST | WC, MGT, OPS, USR | 0.1 | |
| LLM-05 | Configurable backends | Chat-completions-compatible backends, local and hosted. Prompt/response logging off by default or with a separate short retention. | MUST | CISO, PRD, DPO | 0.1 | |
| LLM-06 | Transparency for assistant apps | Apps with an `llm` permission show a non-removable notice in the frame bar that users interact with an automated system (Art. 50(1) Regulation (EU) 2024/1689). | MUST | RV, DPO | 0.1 | RF-06 |

## GOV: Lifecycle and review

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| GOV-01 | Automatic risk classification | Data class × reach (private / test group ≤ 5 / team / department / organisation) × capabilities yields tier G/T/H/K. | MUST | CISO, DPO, AUD, all | 0.1 | spec §6.2 |
| GOV-02 | Green path | Private apps without company data, or templates without new scopes: no review, but automatically inventoried. | MUST | USR, CDV, RT, AUD | 0.1 | |
| GOV-03 | Governance presets | Built-in presets `midsize` (default), `small`, `association`, `codetermined`, `strict`, `public_sector` with validated floors. Fine-tuning optional, policy-as-code underneath. | MUST | PRD, WC, OPS | 0.1 | Preset definitions and validation 0.1; workflows that some settings rely on (works-council feed, recertification) ship in 0.2. See [presets.md](../governance/presets.md). |
| GOV-04 | Diff-driven re-review | Every change is a new version. Human review only for capability changes (manifest, scopes, prompts, dependencies, store schema, **form fields writing to the store**, reach, egress). Other changes auto-promote with sampling (default 10 %, report-relevant apps 100 %). | MUST | DEV, AUD, CISO, WC | 0.1 | RF-05 (form fields) |
| GOV-05 | Separation of duties | Approver ≠ any commit author in the diff range ≠ release requester, checked by subject id, including team roles and forks. Owner = creator is allowed. Preset `small`: post-review within N days for T/H, never for K. | MUST | AUD, DEV, MGT, OPS, PRD | 0.1 | |
| GOV-06 | Situational reviewer roles | Supervisor or champion (team, internal); data owner (views, reach above author rights); DPO (`employee`, `special`, `professional_secret`); ISO (egress, writes to critical systems); works council per framework agreement category. | MUST | CISO, DPO, WC, AUD | 0.1 | |
| GOV-07 | Review organisation | Queue with SLA, delegation, escalation, visible status ("parcel tracking"), explained rejection. Reviewer qualification per data class. | MUST | ENA, USR, CDV, MGT | 0.1 | |
| GOV-08 | Plain-language review diff | Manifest, code and plain-language diff ("formula *contribution margin* changed") plus check traffic light. | MUST | ENA, CDV, RT | 0.1 / 0.2 | Capability diff 0.1; plain-language 0.2 |
| GOV-09 | Reviews never with reviewer's real data | Previews run against the demo connector or fixtures. Real data only read-only under the author ceiling, never with the reviewer's rights. | MUST | RT, DPO | 0.1 | |
| GOV-10 | Limited draft sharing | Drafts only with named test groups ≤ 5 (configurable). Reach > 25 requires review even without data scopes. | MUST | RT, AUD, DPO | 0.1 | |
| GOV-11 | Owner model | From group visibility: team as container, accountable person and deputy, both qualified. Continuous check that ≥ 2 qualified owners exist. | MUST | AUD, ENA, DEV, CISO | 0.1 | |
| GOV-12 | Joiner–mover–leaver | IdP deactivation or department change creates a handover task; after the deadline the app is frozen (read-only), not deleted. Notification is app-related and does not state the reason. | MUST | all, WC | 0.1 / 0.2 | Periodic sync 0.1; SCIM 0.2 |
| GOV-13 | Recertification | Cycle by tier (G/T yearly, H/K half-yearly). Owner confirms purpose, audience, scopes, retention. No answer ⇒ escalation, then freeze. Coverage report. | MUST | AUD, CISO, DPO | 0.2 | Due dates recorded from 0.1 |
| GOV-14 | Inactivity with seasonal option | After 90 days without use, one-click reminder ("seasonal, check yearly"). Owners restore archived apps themselves. | MUST | USR, CISO | 0.1 | |
| GOV-15 | Fork rules | A fork copies code only, no data, approvals or scopes; status draft; provenance visible; new owner's qualification checked. | MUST | CISO, RT, ENA, AUD | 0.1 | |
| GOV-16 | Report-relevant apps | Flag with stricter change process (four eyes on every logic change), audit path version × data state × result, statutory retention (§ 257 HGB, § 147 AO, GoBD) for these apps only. | SHOULD | CDV, DPO, AUD | 0.1 / 0.3 | Flag and 100 % sampling 0.1; audit path 0.3 |
| GOV-17 | Expectation tests as release artefact | Calculator apps can only be released with readable expectation tables; they run after every change. | MUST | USR, DEV, MGT, AUD | 0.1 / 0.2 | Template and `papaia-studio check` 0.1; release gate 0.2 |
| GOV-18 | Policy changes under four eyes | Approval rules, data classes and scope catalog are versioned; changes need four eyes and are in the trail. Active policy/agreement version is visible. | MUST | AUD, WC | 0.1 | |
| GOV-19 | Criticality | Mandatory field `criticality` (low/medium/high) from tier T. Drives kill-switch impact preview; `high` requires emergency contact and read-only emergency export. | MUST | RV, OPS, CISO | 0.1 | RF-07 |
| GOV-20 | Reviewer capacity | Reviewer capacity per area is a metric. If no reviewer is available within the SLA, tier T falls back to post-review (preset-controlled, never for H/K). | SHOULD | RV, MGT, ENA | 0.2 | RF-09 |
| GOV-21 | Hard-blocked purposes | Purposes such as ranking or scoring employees, LLM-based evaluation of employees, or emotion inference at the workplace are blocked by policy, independent of works-council categories. | MUST | RV, WC, DPO | 0.1 | RF-06; Regulation (EU) 2024/1689 Art. 5, Annex III |

## VER: Versioning

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| VER-01 | One history | An internal content-addressed Git repository per app, included in backups. Console, CLI and builder changes are commits with the human as author. | MUST | DEV, AUD, OPS, CISO | 0.1 | |
| VER-02 | External Git optional | External remotes (Gitea, GitLab, GitHub) bidirectionally; publishing always through the platform pipeline. | SHOULD | DEV, OPS, PRD | 1.0 | |
| VER-03 | Immutable signed releases | Bundle, manifest, SBOM, SDK version and provenance (commit, builder session, model) are hashed and signed. No live editing. | MUST | AUD, RT, CISO | 0.1 / 0.2 | ADR-0019 |
| VER-04 | Promotion by digest | Preview and production serve the same digest; approval is bound to the hash. | MUST | DEV, AUD | 0.1 | |
| VER-05 | Rollback | One-click rollback by owner and admin, logged. Store migrations are forward-only; rollback affects code only and requires a compatible schema, otherwise a snapshot is taken and the user is warned explicitly. | MUST | USR, MGT, CISO | 0.1 | RF-08 |
| VER-06 | Two views | Business users see "versions" (date, who, note, before/after, restore); developers see Git. | MUST | USR, CDV, MGT, DEV | 0.1 | |
| VER-07 | Draft separate from live | Draft changes never affect the live release until someone promotes. Optional pilot group. | MUST | OPS, USR, MGT | 0.1 | |
| VER-08 | Curated dependencies | Mirrored package set, vendored at build time, no CDN at runtime, air-gapped build possible. | MUST | CISO, RT, DEV | 0.1 | |
| VER-09 | No personal data in repositories | Fixtures, expectation tables, prompt examples and commit messages must not contain personal data; the pipeline scans for patterns and blocks. | MUST | RV, DPO | 0.1 | RF-08 |

## QUA: Qualification as permission

Details: [governance/qualification-model.md](../governance/qualification-model.md).

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| QUA-01 | Configurable levels Q0–Q4 | Separate permission dimension; number, names and unlocked actions adjustable by preset. | MUST | ENA, PRD | 0.1 | |
| QUA-02 | Evidence sources | IdP claim/group, LMS via SCIM / webhook / CSV, built-in quiz (max Q2, signed attribute store, no write access to IdP groups). | MUST | ENA, OPS, RT | 0.1 / 1.0 | Claim, CSV, quiz 0.1; LMS connectors 1.0 |
| QUA-03 | Server-side check on every action | Publish, scope extension, sharing, approval: checked identically on console, CLI and builder MCP. | MUST | DEV, ENA, AUD | 0.1 | |
| QUA-04 | Minimal data model | Only level, date, source, module version, validity. No scores, attempts or durations. | MUST | WC, ENA, DPO | 0.1 | |
| QUA-05 | Expiry without shutdown shock | Reminders at 30 and 7 days to the person; then change/publish freeze; apps keep running; grace period (default 30 days); pause during absence. | MUST | ENA, WC, CDV | 0.1 | |
| QUA-06 | Explanatory block messages | Plain language, course link, duration; draft preserved; no resource names the person may not know. | MUST | ENA, USR, RT | 0.1 | |
| QUA-07 | Placement test | Power users can test in directly; repeatable; attempts not recorded. | SHOULD | CDV, WC | 0.2 | |
| QUA-08 | Bundled learning content | Micro-modules (10–30 min) including prompt injection, phishing apps, confused deputy, expectation tests. Multilingual, accessible, CC-BY-4.0, adaptable; § 98 BetrVG compatible. | MUST | MGT, ENA, WC, RT | 0.1 / 1.0 | Curriculum 0.1; full modules 1.0 |
| QUA-09 | Practice sandbox | Demo connector (synthetic customers, invoices, employees) as one container; also preview, smoke-test and red-team environment. | MUST | ENA, DPO, OPS, RT, DEV | 0.1 | `services/demo-connector` |
| QUA-10 | Point-in-time evidence | Export "who was allowed to do what on date X, with which qualification". | MUST | AUD, DPO | 0.2 | |
| QUA-11 | Special attributes | Confidentiality / § 203 StGB obligation; volunteer (association preset: short module plus signature). | SHOULD | DPO, ENA | 0.2 | |

## PRIV: Data protection

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| PRIV-01 | Data sheet at publish | Pre-filled from manifest and catalog; the user answers two or three plain questions (purpose, retention). Legal basis and record assignment are added in DPO review, only from class `personal`. | MUST | DPO, USR, PRD | 0.1 | |
| PRIV-02 | Declared vs. observed | Continuous comparison of declared scopes with gateway-observed calls; deviations create findings. Covers only what passes the SDK; UI semantics are not observable. | MUST | DPO, DEV, RT | 0.2 | Scope limited honestly (RF-05) |
| PRIV-03 | Records of processing export | Art. 30 entries (CSV/JSON/PDF), grouped for template/fork families. | MUST | DPO, AUD | 0.1 | `exports/vvt` |
| PRIV-04 | DPIA triggers | Based on the German supervisory authorities' mandatory list: Art. 9 data, employee evaluation, Art. 22, profile linking, children's data. Publish blocked until DPIA reference or negative assessment. | SHOULD | DPO | 0.3 | |
| PRIV-05 | Mandatory retention in app store | Automatic deletion; backup expiry documented; export before decommissioning, then deletion. | MUST | DPO, OPS | 0.1 | |
| PRIV-06 | Subject search and erasure (Art. 15/17) | Across app stores. Own role, request reference required, four eyes before export, fully audited. Repositories contain no personal data (VER-09), so erasure does not need to rewrite history. | MUST | DPO, RT | 0.2 | RF-08 |
| PRIV-07 | Deletion journal | Re-applied automatically after every restore. | MUST | DPO | 0.2 | |
| PRIV-08 | Upload restrictions | Uploads are private to the uploader, expire (default 30 days), count against quota, and cannot be shared. One-click classification and column detection warn; Art. 9 patterns block. Sharing only via DAT-10. | MUST | DPO, OPS, AUD, RV | 0.1 | RF-02, ADR-0007 |
| PRIV-09 | Minimal builder transcripts | Releases store only hash, model, version and an owner-confirmed change summary. Full transcript stored separately, visible to owner/reviewer, deleted after 30–90 days. Blocked guardrail prompts are not stored. | MUST | DPO, WC, DEV, USR | 0.1 | |
| PRIV-10 | Data-subject view | "Which apps process data about me?" with a generated data sheet per app. | MUST | WC, DPO | 0.2 | |
| PRIV-11 | No vendor telemetry | None. Any future exception off by default and documented. | MUST | DPO, WC | 0.1 | |
| PRIV-12 | Operating documents | TOMs, role descriptions, processor-agreement template, honest statement about operator access to the gateway. | MUST | DPO | 0.1 | [compliance/](../compliance/) |
| PRIV-13 | External forms | Separate object: write-only into an isolated inbox, guest identity, rate limit, Art. 13 notice. | MAY | RT, DPO, USR | 2.x | |
| PRIV-14 | Crypto-shredding of pseudonym mappings | Mapping between pseudonyms and subjects is encrypted with a separate key per retention period and destroyed after retention. | MUST | DPO, WC | 0.1 | spec §7 |

## WC: Co-determination (works council)

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| WC-01 | Framework agreement as policy | Categories `allowed` / `case_by_case` / `forbidden`, minimum group size, retention periods, log access encoded in the preset. Active agreement version is visible. | MUST | WC, MGT, PRD | 0.1 | |
| WC-02 | Works-council channel by category | Allowed category: information feed with objection period (5–10 working days, deemed consent per agreement) and veto with blocking effect. Active review only for deviations. | MUST | WC, CISO, MGT, PRD | 0.2 | |
| WC-03 | Employee data only aggregated | Employee data reaches apps only through server-side aggregating views (k ≥ 5), never row by row in the browser. Replaces the former requirement to detect ranking by person in the data flow, which cannot be enforced once data is in the browser. | MUST | RT, WC, RV | 0.1 | Rewritten (RF-05) |
| WC-04 | Works-council read role | Registry, owners, scopes, purposes, versions, approvals, aggregated usage. No content, no personal logs. Export for meeting documents. | MUST | WC, AUD | 0.1 | |
| WC-05 | Blocking right for WC and DPO | With justification and a defined unblocking path, logged. | SHOULD | WC, OPS | 0.2 | |
| WC-06 | Roles renamable and optional | Works council, staff council, employee representation in church organisations; can be disabled for associations. | MUST | WC, PRD | 0.1 | |
| WC-07 | Owner sees only aggregates | Usage visible from k ≥ 5. Business-relevant personal references (who approved the order) are declared app data, not telemetry. | MUST | WC, CISO, USR | 0.1 | |
| WC-08 | "What does my manager see?" | Explained in the UI. | SHOULD | USR | 0.2 | |
| WC-09 | Model framework agreement | Shipped template, including qualification (§ 98 BetrVG: working time, access for all, language) and reviewer time budget. Legal review before 1.0. | MUST | WC, MGT, ENA | 0.1 / 1.0 | [template](../compliance/templates/framework-agreement-template.md) |
| WC-10 | Small-group threshold | k is configurable and documented relative to team size; small teams see "not enough data" rather than re-identifiable figures. Re-identification in small groups is a documented residual risk. | MUST | RV, WC | 0.1 | RF-09, RF-13 |

## LOG: Audit and logging

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| LOG-01 | Governance trail | All governance events; append-only; hash-chained per tenant; daily anchor exported to syslog/SIEM; long retention; actors pseudonymous with crypto-shredding of the mapping. | MUST | AUD, CISO, DPO | 0.1 | spec §7 |
| LOG-02 | Access log | Pseudonymous user id (HMAC with separate key), no content, argument hash, result size. Reads aggregated per app/tool/minute; writes, denies, egress and LLM-with-data in detail. 90 days, then aggregated. | MUST | WC, DPO, OPS, RT | 0.1 / 0.2 | ADR-0019 |
| LOG-03 | Security events | Deny bursts, kill switch, scope violations, anomalies to SIEM; retention per framework agreement. | MUST | CISO, WC | 0.1 | |
| LOG-04 | Break-glass re-identification | ISO role, justification required; DPO and works council notified automatically and review within 72 h. Access to logs is itself logged. | MUST | CISO, WC, DPO | 0.1 / 0.2 | ADR-0019 |
| LOG-05 | Agreement-compatible anomaly detection | Primarily per app and tool. Per pseudonym only absolute thresholds, no peer comparison. Rules are an annex of the framework agreement. | MUST | WC, RT, AUD | 0.3 | |
| LOG-06 | Incident report | "Which data did app X read or write in period Y" for GDPR (72 h) and NIS2 (24 h / 72 h) notifications. | MUST | MGT, CISO | 0.2 | |
| LOG-07 | SIEM export | Syslog (RFC 5424), JSON lines, OpenTelemetry logs. | MUST | CISO, OPS | 0.1 | |
| LOG-08 | Separated log keys | Logs and pseudonym mappings are encrypted with separate keys, optionally held in an external KMS. A root administrator of the host is limited organisationally (logging, four eyes), not technically excluded; this is stated in the TOMs. | SHOULD | WC, RV | 0.2 | Reworded (RF-13) |

## OPS: Operations

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| OPS-01 | Hierarchical kill switch | Tenant, app, release, owner, connector, view, scope. Effective in the gateway within ≤ 2 s, revokes app session context, shows a notice. No four eyes to trigger; second-person confirmation within 48 h. | MUST | CISO, OPS, RT, AUD, MGT | 0.1 | spec §6.5 |
| OPS-02 | Maintenance mode | For platform updates. | MUST | OPS | 0.2 | ADR-0019 |
| OPS-03 | Versioned SDK and gateway API | SemVer, N-1 support, `sdk` range in manifest, compatibility report and smoke test per app before platform updates, platform rollback. | MUST | OPS, DEV | 0.1 / 0.2 | SemVer and N-1 0.1; compatibility report 0.2 |
| OPS-04 | Backup and restore | Registry, repositories, store and trail consistent; tested, scriptable restore; per-app point-in-time restore by admins. | MUST | OPS, MGT | 0.1 / 0.2 | Per-app PITR 0.2 |
| OPS-05 | Observability | Prometheus metrics without user labels, JSON logs, health endpoints, pseudonymous request ids. | MUST | OPS, WC | 0.1 / 0.2 | ADR-0019 |
| OPS-06 | Configuration as code | Quotas, catalog, role mapping, policies, models as files in Git; `papaia-studio admin apply`. | MUST | OPS, DEV | 0.1 | |
| OPS-07 | Availability | Fail-closed. Active/passive with RTO < 15 min documented; true HA option. Sizing guidance. | SHOULD | OPS, CISO | 1.0 | |
| OPS-08 | Quotas | Storage, requests, apps per person, LLM cost per app and cost centre; soft and hard limits. | MUST | OPS, MGT | 0.1 | |
| OPS-09 | Support via owner | "Report problem" reaches owner and deputy; owner sees errors of their app without other users' data. App-generated messages never use platform branding. | MUST | OPS, RT | 0.1 | |
| OPS-10 | Release channels | LTS and current; patch SLA for critical CVEs; SBOM; security policy; penetration test report for gateway and platform. | SHOULD | CISO, AUD | 1.0 | See MFR-* |
| OPS-11 | Helpdesk diagnostics role | L1 role sees status, kill reason, quota, error codes and owner availability of an app, without business data and without personal logs. | MUST | RV, HD | 0.2 | RF-10; [helpdesk.md](../operations/helpdesk.md) |
| OPS-12 | Emergency export | Apps with criticality `high` provide a read-only export of the last store snapshot to the emergency contact, also while the app is killed. | MUST | RV, OPS | 0.2 | RF-07 |
| OPS-13 | CMDB / APM export | Inventory export and pull API in CMDB-friendly formats (CSV, JSON, REST); mapping guidance for common CMDBs. | SHOULD | RV, OPS | 0.2 | RF-10 |

## DX: Developer experience

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| DX-01 | `papaia-studio dev` | Local runner with hot reload and identical CSP/sandbox; mock gateway from manifest fixtures; record/replay against staging. | MUST | DEV | 0.1 / 0.2 | Mock 0.1; record/replay 0.2 |
| DX-02 | `papaia-studio check` | Same pipeline as the server: manifest lint, capability diff, secret, dependency and licence scan (including bundle licence compatibility), SBOM, forbidden patterns, bundle size, accessibility hints. | MUST | DEV, CISO, RT | 0.1 | spec §12 |
| DX-03 | Typed SDK and codegen | `@papaia-studio/sdk` with TS types, codegen from tool schemas, typed errors (`ScopeMissing`, `Quota`, …), contract tests. | MUST | DEV | 0.1 / 0.2 | Codegen 0.2 |
| DX-04 | Tests in the bundle | Vitest/Playwright against the mock; run on every publish; result in review. | SHOULD | DEV | 0.2 | |
| DX-05 | Open specification | Manifest schema and SDK protocol public and versioned. | MUST | DEV, PRD | 0.1 | |
| DX-06 | CLI error texts | Same plain-language messages as the UI. | SHOULD | DEV | 0.1 | |

## UX: End-user experience

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| UX-01 | No jargon | Scopes, manifest and tokens are translated ("This tool may read your supplier list"). German and English; plain language for gate messages. | MUST | USR, ENA, PRD | 0.1 | |
| UX-02 | Table store | PostgreSQL schema per app; columns with class and personal flag; filters, correction, snapshots, forward-only migrations, XLSX/CSV import and export. | MUST | OPS, DEV, CDV, USR, PRD, DPO | 0.1 | |
| UX-03 | Catalog with duplicate hints | Search by department, data source, purpose; "there are already three leave planners, one is reviewed" before building. | SHOULD | ENA, CDV, USR, MGT | 0.2 / 1.0 | Search 0.2; duplicate hint 1.0 |
| UX-04 | Start page and deep links | Use without chat or training, as bookmark or chat-tool link. | MUST | USR | 0.1 | Raised to MUST: works by design (RF-03) |
| UX-05 | Mobile and tablet | Responsive templates and shell. | SHOULD | USR | 0.1 | |
| UX-06 | Accessibility | WCAG 2.1 AA (EN 301 549, BITV 2.0) for the shell, all templates and learning modules. | MUST | ENA, RV | 0.1 | Raised from SHOULD (RF-11) |
| UX-07 | Accessibility check | Automated axe check in `papaia-studio check`, shown as traffic light in review. | MUST | RV | 0.1 | RF-11 |

## BLD: Assisted building (builder)

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| BLD-01 | Targeted patches | "Change only the discount column" changes nothing else; expectation tests guard. | MUST | CDV, USR | 0.1 | `apply_patch` |
| BLD-02 | Publish only via native confirmation | The LLM creates at most drafts/commits. Publish and scope extension go through a platform dialog with capability diff and data sheet that the LLM cannot generate or operate. | MUST | RT, CDV, AUD | 0.1 | |
| BLD-03 | Data sheet in dialogue | The assistant asks for purpose and retention instead of guessing; it warns about forbidden purposes. | MUST | DPO, WC | 0.1 | |
| BLD-04 | Template frame | Assisted building starts from reviewed templates by default. | MUST | PRD | 0.1 | |
| BLD-05 | Declarative logic layer | Formulas as readable specification in the repository, not opaque script. | SHOULD | CDV, DEV | 1.0 | |
| BLD-06 | Provenance label | Releases record whether and with which model changes were generated; owner confirms the change note. For audit, not for Art. 50 (which concerns interaction with users, see LLM-06). | MUST | AUD, RV | 0.1 | RF-06 |
| BLD-07 | Client-independent, with data ceiling | Builder MCP server for any MCP client plus the console builder. External clients get demo data, schemas and fixtures only up to class `internal`; each client is registered with a class ceiling. Real-data previews only in the console builder. | MUST | PRD, DPO, RV | 0.1 | ADR-0008 (RF-14) |
| BLD-08 | Guardrail against person ranking | Purpose question and forbidden purposes in the builder (UX hint; enforcement is GOV-21/WC-03). | SHOULD | WC | 0.1 | |
| BLD-09 | Accessible components | The builder generates only from accessible template components. | MUST | RV | 0.1 | RF-11 |

## STA: Reuse and standalone operation

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| STA-01 | Standalone package | Compose and Helm without any companion stack, Keycloak or GPU; productive with Entra ID in an afternoon. | MUST | PRD, OPS, MGT | 0.1 / 0.2 | Compose 0.1; Helm 0.2 |
| STA-02 | Stack add-on bundle | Same code base packaged as add-on for an existing self-hosted LLM stack; add-on manifest; automatic registration of the stack's MCP servers as connectors. | MUST | PRD | 0.1 | See [installation.md](../operations/installation.md) |
| STA-03 | Exit | Apps (bundle, Git), data (JSON/CSV/XLSX), approvals and logs in open formats; exported apps remain at least readable. | MUST | MGT, DEV, AUD | 0.2 | |
| STA-04 | Multi-tenancy | `tenant_id` on every row from 0.1. Separate registries, policies and admins per tenant, central template catalog. | SHOULD | PRD, RV | 0.1 / 2.x | Data model 0.1; tenant administration 2.x (RF-10). Raised from MAY. |
| STA-05 | Compliance content | Framework agreement template, records/DPIA templates, TOMs, training content: all open source. | MUST | PRD, MGT, DPO | 0.1 | No paid tier |
| STA-06 | Inventory standalone | Inventory, legacy-tool register, owners, recertification and exports are usable without hosting any app. | MUST | RV, PRD, AUD | 0.1 | RF-01 |

## MFR: Manufacturer obligations

Added after the design review (RF-06). Details: [compliance/cra-and-product-liability.md](../compliance/cra-and-product-liability.md).

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| MFR-01 | Coordinated vulnerability disclosure | Private reporting channel, published process and response targets. | MUST | RV, CISO | 0.1 | `SECURITY.md` |
| MFR-02 | SBOM per release | CycloneDX SBOM for every release and container image. | MUST | RV, AUD | 0.1 | |
| MFR-03 | Support period | Published support period per release line (pre-1.0: latest pre-release; from 1.0: at least the current and previous minor; LTS line with ≥ 24 months from 1.0). | MUST | RV, OPS | 0.1 / 1.0 | |
| MFR-04 | Vulnerability notification timeline | Actively exploited vulnerabilities: advisory and integrator notification without undue delay, supporting integrators' 24 h / 72 h / 14 day duties under Regulation (EU) 2024/2847. | MUST | RV, CISO | 0.1 | |
| MFR-05 | Signed artefacts and provenance | Images signed, provenance attestation, pinned CI actions. | MUST | RV, CISO | 0.1 | |
| MFR-06 | Secure by default | Default configuration is the most restrictive reasonable one (preset `midsize`, no legacy passthrough, no telemetry). | MUST | RV, CISO | 0.1 | |
| MFR-07 | Technical documentation | Documentation sufficient for integrators to perform their own conformity assessment (architecture, threat model, SBOM, test evidence). | SHOULD | RV, AUD | 1.0 | |
| MFR-08 | Intended use and limitations | Intended use, non-goals and residual risks documented (product liability). | MUST | RV | 0.1 | [positioning.md](../positioning.md), threat model |

## MIG: Sprawl containment and migration

| ID | Title | Requirement | Priority | Sources | Release | Notes |
|---|---|---|---|---|---|---|
| MIG-01 | Legacy-tool register | Register spreadsheets, desktop databases, low-code apps, external web apps and chat-assistant artefacts without migrating them (owner, location, class, target date). | MUST | PRD, AUD, CISO, CDV, DEV | 0.1 | `legacy-tools` |
| MIG-02 | Amnesty phase | Sanction-free reporting; migration with champion help counts as Q2 practice task. | SHOULD | AUD, ENA, CDV | 0.2 | |
| MIG-03 | Spreadsheets as data, not code | XLSX/CSV import as data into the store or as view from file (macros, external links and connections stripped server-side; formulas not executed). Formula translation is *withdrawn*: Excel stays a data source and export target. | MUST | CDV, USR, MGT, DEV, RT, RV | 0.1 | Rewritten (RF-15) |
| MIG-04 | Desktop-database import | Tables become store tables with a CRUD template. | MAY | DEV, MGT | 1.0 | Lowered from SHOULD (RF-01) |
| MIG-05 | Artefact import | Static HTML/JS artefacts from chat assistants; network calls rewritten to SDK calls; normal pipeline afterwards. | SHOULD | DEV, RT | 0.3 | |
| MIG-06 | Register an external app | Put an existing small web app behind the platform login with owner and review. | MAY | PRD | 2.x | |
| MIG-07 | Decommissioning evidence | Where the legacy tool lived, who removed it and when. | SHOULD | AUD | 0.2 | |
| MIG-08 | Templates | 6 templates in 0.1 (form-approval, kpi-dashboard, calculator, document-search, checklist, summary-assistant); 10–15 by 0.2 (absence, quote comparison, equipment inventory, shift plan, meeting minutes, price escalation, member list and volunteer plan for associations). Templates double as learning path. | MUST | PRD, USR, DPO, ENA | 0.1 / 0.2 | |
| MIG-09 | Success metrics | Aggregated (k ≥ 5): inventory coverage, share with valid owner, recertification rate, review lead time, replacement rate, template share, qualification rate, reviewer capacity. | MUST | PRD, AUD, ENA, CISO | 0.3 | |
| MIG-10 | Forms with approval and PDF | Form + approval + collection table + PDF output early, as the most common desktop-database replacement. Write-back to target systems only through approved actions. | SHOULD | CDV, RV | 0.2 / 2.x | Form/approval/PDF 0.2; write-back 2.x (RF-15) |
| MIG-11 | Discovery sources | Agreed with works council, without personal reference: low-code platform admin APIs, file-share and document-library scans for macro workbooks and desktop databases. Results feed the legacy-tool register as unowned entries. | SHOULD | RV, CISO, AUD | 1.0 | RF-15 |
