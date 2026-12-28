# Roadmap

This roadmap states what each release delivers. Requirement IDs refer to
[requirements/catalog.md](requirements/catalog.md), whose Release column is authoritative for
individual requirements. Dates are not promised; releases ship when their exit criteria are met.

The release cut was revised after the design review (resolves RF-01): the first release is narrow,
the inventory is useful on its own, and expensive features such as spreadsheet formula translation
were removed from the 1.0 scope.

## 0.1 — Foundation (pilot)

**Goal:** a pilot organisation can inventory its tools, host static apps from templates with one
real data path, and stop anything within seconds.

- Inventory, legacy-tool register, owner model, leaver handling via periodic sync, inactivity,
  CSV/JSON export — usable without hosting any app (STA-06, MIG-01, GOV-11/12/14).
- Kill switch hierarchy, effective ≤ 2 s, with criticality impact preview (OPS-01, GOV-19).
- Gateway: BFF session, STS with per-connector audience, role deny-list, effective-rights
  evaluation, argument constraints, rate limits, fail-closed (IAM-01..07, IAM-10, DAT-07; circuit
  breakers move to 0.2, see ADR-0019).
- Browser runtime: sandboxed iframe on separate domain, strict CSP, postMessage bridge, frame bar,
  deep links, cross-browser tests (RUN-01..08, UX-04).
- Registry with internal Git history, immutable releases, promotion by digest, code-only rollback,
  versions view (VER-01, VER-03..09; release signatures move to 0.2, see ADR-0019).
- Check pipeline locally and on the server, including accessibility and personal-data scans
  (DX-02, UX-07, VER-09).
- Risk tiers G/T/H/K with all six built-in presets (`midsize` default), separation of duties, review queue with
  SLA, demo-data previews (GOV-01..10, GOV-15, GOV-18).
- Qualification Q0–Q4 from IdP claims, CSV import and built-in quiz (≤ Q2), server-side checks on
  all paths, expiry as change freeze (QUA-01..06).
- Logging: hash-chained governance trail, pseudonymous access log, security events, SIEM export,
  break-glass for trail actors (LOG-01..04, LOG-07; access-log retention is the operator's SIEM
  and access-log break-glass moves to 0.2, see ADR-0019).
- Table store with classes, retention, personal flags, XLSX/CSV import (data only) and platform
  exporter (UX-02, EGR-05..07, MIG-03).
- **First real data path**: data views on PostgreSQL and REST, k-minimum
  (DAT-03, DAT-04); conformant MCP connectors; demo connector (QUA-09). *(RF-02)*
  *Correction:* earlier versions of this roadmap and ADR-0006 listed file-backed views as part of
  0.1. They were not implemented in 0.1; they ship with 0.2 (contract item C3,
  [DATEV CSV pattern](guides/datev-csv-pattern.md)).
- Uploads private and expiring (PRIV-08). *(RF-02)*
- LLM routing by class (local/EU), no tools, system prompts in releases, budgets, transparency
  notice (LLM-01..06).
- Builders: console builder, CLI (`init`, `dev`, `check`, `login`, `push`, `versions`, `rollback`),
  builder MCP server with `internal` ceiling for external clients, six templates (BLD-01..04, 06..09,
  MIG-08).
- OIDC with Keycloak and Entra ID (including group overage); Docker Compose; add-on bundle for an existing self-hosted LLM stack
  (IAM-08/09, STA-01/02).
- Compliance kit: this documentation set, framework agreement template, TOMs, records export
  (PRIV-03, PRIV-12, WC-09).
- Manufacturer basics: CVD, SBOM, signed images (MFR-01, 02, 04, 05, 06, 08).

**Exit criteria:** security test suite green (sandbox escape, confused deputy, token audience,
CSRF, SoD bypass); restore tested; one pilot organisation with Entra ID running ≥ 4 weeks.

## 0.2 — Beyond the pilot

**Goal:** usable outside a single stack and in co-determined organisations.

### Release 0.2 contents after the mid-sized workshops

Five workshop simulations with mid-sized organisations reshaped 0.2. The binding scope is the
[release 0.2 contract](architecture/backlog-0.2-contract.md) (ADR-0033 to ADR-0046). Status per item
as documented; "integration" means built by its owner and verified together in the release
integration run.

| Item | Content | Documentation |
|---|---|---|
| M2 | Rights proof against real Paperless, Qdrant and wiki MCP servers; IdP token refresh in the session | [rights-proof-acceptance.md](operations/rights-proof-acceptance.md) |
| M3, M4 | Wiki connector, with edits under the person's own wiki account (`wiki_edit_page`; needs the wiki MCP server with `WIKI_ATTRIBUTION=per_user_required`); Paperless tag classes | add-on README |
| M5 | ZIP and folder upload with check report and guided fixes | [builder.md](guides/builder.md) |
| M6 | Deprovisioning revokes CLI and builder grants and sessions (SR-10 closed) | [deprovisioning.md](operations/deprovisioning.md) |
| M7 | Data views on MS SQL Server | [data-views-mssql.md](connectors/data-views-mssql.md) |
| M8 | Works-council feed, objection period, deemed consent, blocking, mail reminder (ADR-0056) | [works-council.md](compliance/works-council.md) |
| M9 | Organisation profiles `small`, `professional`, `midsize`/`codetermined`, `large` | [size-profiles.md](governance/size-profiles.md) |
| B-4EYES | Four eyes for new connectors, data sources, LLM models; token-endpoint allowlist; seed directory | [catalog-changes.md](operations/catalog-changes.md) |
| S1 | App context assertion for MCP servers | [context-assertion.md](connectors/context-assertion.md) |
| S2 | Reviewer fallback, deputies, capacity metric (GOV-20) | [admin.md](guides/admin.md) |
| S3 | Prompt pack for external chat assistants; vetted libraries | [templates/prompt-pack](../templates/prompt-pack/), [templates/vendor-libs](../templates/vendor-libs/) |
| S4 | Document and tag classification from result metadata | ADR-0041 |
| S5 | Data-view identity modes; platform-identity views marked and capped | [data-views-identity.md](connectors/data-views-identity.md) |
| S6 | Forms with PDF output and photo capture in the shell: camera dialog with file fallback, EXIF/GPS removed, photos labelled like the frame (template `form-capture`, ADR-0057) | [builder.md](guides/builder.md) |
| S7 | Entra ID directly and federated through Keycloak | [entra-id.md](guides/entra-id.md), [entra-keycloak-federation.md](guides/entra-keycloak-federation.md) |
| S8 | Building from a chat client (LibreChat) | [builder-chat-clients.md](guides/builder-chat-clients.md) |
| S9 | Kiosk and shift-terminal mode (template `shift-checklist`) | [kiosk.md](guides/kiosk.md) |
| S10 | "My data" self-service (Art. 15, 17 GDPR) | [gdpr.md](compliance/gdpr.md) |
| S11 | Per-app "audit relevant" flag | [admin.md](guides/admin.md) |
| S12 | Outbound mail and workflow webhooks as checked sinks (moved forward from 0.3) | [outbound-mail-and-workflows.md](guides/outbound-mail-and-workflows.md) |
| C1 | High-availability reference architecture (moved forward from 1.0) | [high-availability.md](operations/high-availability.md) |
| C2 | Offline insert queue on mobile devices: encrypted shell queue up to `internal`, replay on reconnect, shell service worker (ADR-0057) | [offline.md](guides/offline.md) |
| C3 | File-backed views over DATEV exports with freshness (template `datev-deadlines`) | [datev-csv-pattern.md](guides/datev-csv-pattern.md) |
| C4 | Dropped 2026-11-16 (no target system of that ERP vendor); the generic OData v2/v4 dialect of REST data views stays | [odata.md](connectors/odata.md) |
| C5 | Approved write actions: design note only | [approved-actions.md](architecture/approved-actions.md) |
| C6 | Preset validation, diff and four-eyes activation; console editor with floors shown, diff preview and proposal (ADR-0048 amendment) | [presets.md](governance/presets.md) |
| C7 | Penetration-test package and internal red-team checklist | [security/pentest](security/pentest/README.md) |
| C8 | German screenshots | [docs/screenshots/de/](screenshots/de/) (English: [en/](screenshots/en/)) |
| C9 | Power BI semantic models as a data source | [power-bi.md](connectors/power-bi.md) |
| KM-1 … KM-6 | Integration with the papaia knowledge map | [knowledge-map.md](governance/knowledge-map.md) |

### Deferred from 0.2 (register)

Nothing in this list is present in 0.2; the interim column says what holds instead.

| Item | Deferred part | Why | Interim |
|---|---|---|---|
| M2 | Two-hour run against an organisation's real stack; step 6 (servers log the app context assertion); the wiki leg needs a local build of the wiki MCP server | needs a real stack; no server release logs the assertion yet; the wiki image is not public | automated suite passed with all three sources on 2026-11-16 (steps 1–5, [overlay README](../deploy/compose/rights-proof/README.md)); manual protocol [rights-proof-acceptance.md](operations/rights-proof-acceptance.md); skipped legs are reported as skipped |
| S1 | `enforce` as the servers' default | servers must opt in | default `off`, `log` recommended |
| S7 | Test against a real Entra tenant | no tenant in CI | mock-based tests; Keycloak federation recommended |
| S9 | Badge or NFC reading in the platform | belongs to the identity provider | IdP authenticators through `acr_values` |
| C1 | Sizing figures on target hardware | need measurements on that hardware | k6 script; laptop measurements recorded (limited to 4 vCPU: 70 virtual users held pass, 80 fail, control plane and gateway CPU-bound); target rows "not measured" |
| C2 | Offline reads, updates, deletes; offline on kiosk devices; starting an app without a connection | data protection and conflict handling; app bundles live on the app-host origin, which the shell worker cannot cache | insert-only queue up to `internal` while an app is open |
| C5 | Approved write actions | roadmap 2.x | design note only |
| KM-1 | Final add-on API generation of the `knowledge:` block | owner decision on generation numbering | marker in the manifest; value stays `2` |
| KM | Export of released legacy tools as map `reference` entries; consistency check against the map's governance file; four-tier model locations in the LLM catalog | could-items | documented in [knowledge-map.md](governance/knowledge-map.md) |
| Keycloak | Dedicated exchange client scope with minimal claims | realm design work | audience mappers on the gateway client |
| M7 | MS SQL `encrypt=strict` (TDS 8) | the bundled driver speaks TDS 7.4 only | refused when the data source is saved; `encrypt=on` with certificate validation (ADR-0051) |
| Tests | Full-stack run of an MS SQL view with user context (M7, S5); outbound mail and webhooks run since ADR-0056 (`make mail-test-up`) | no MS SQL server in the Compose stack | unit and integration tests of the gateway and control plane |
| KM-6 | A professional-secrecy category in the knowledge map; a platform class for criminal-offence data (Art. 10 GDPR) | product decisions on both class models | map telemetry off; classify as `special` ([knowledge-map.md](governance/knowledge-map.md)) |

### Planned before the workshops

- Data views on MS SQL, Graph/SharePoint, REST; view from file by data owners (DAT-03, DAT-05, DAT-10).
- Token exchange (RFC 8693 / on-behalf-of for Graph) (IAM-02, IAM-09).
- Helm chart (STA-01); SCIM leaver feed (GOV-12).
- Subject search and erasure, deletion journal, per-app point-in-time restore (PRIV-06/07, OPS-04).
- Works-council information feed with objection period, blocking right, data-subject view, preset
  `codetermined` (WC-02, WC-05, PRIV-10, GOV-03).
- Recertification workflow, plain-language diff, expectation tests as release gate (GOV-08, 13, 17).
- Declared-vs-observed findings (PRIV-02); point-in-time qualification evidence (QUA-10);
  placement test (QUA-07).
- Helpdesk diagnostics role, emergency export, CMDB export (OPS-11..13). *(RF-07, RF-10)*
- Reviewer capacity metric and post-review fallback (GOV-20). *(RF-09)*
- Forms with approval and PDF output; 10–15 templates (MIG-10, MIG-08). *(RF-15)*
- Exit formats complete (STA-03); compatibility report before upgrades (OPS-03).

## 0.3.0 (unreleased)

Prepared for the next release; the [changelog](../CHANGELOG.md) lists the details.

| Content | Limits | Documentation |
|---|---|---|
| Dashboards from building blocks: more chart kinds, data sets, periods, targets, comparison, filter, status (ADR-0088) | At most 2000 entries of a source are loaded; larger sums need a view or a papaia Data metric | [builder.md](guides/builder.md#building-a-dashboard) |
| Display apps that only show data, and the view for screens (ADR-0089) | No permanent sign-in for screens; no read-only form of the table permission in the manifest | [display.md](guides/display.md) |
| Voice: commands and dictation, always also by typing (ADR-0090) | Needs a speech model of the operator; fixed phrases, no free sentences; no wake word | [voice.md](guides/voice.md) |

Not planned: a speech model shipped with the platform, recognition of speakers, and commands that
save, send or delete.

## Later (before 1.0)

- Egress channel web search, allowlisted and classified (EGR-04). Workflow webhooks and mail moved
  to 0.2 (S12).
- LLM tool use as its own scope with human confirmation (LLM-03).
- In-browser Python / DuckDB (RUN-09).
- Anomaly detection agreed with works councils (LOG-05); DPIA triggers (PRIV-04); report-relevant
  audit path (GOV-16).
- Artefact import from chat assistants (MIG-05); success metrics (MIG-09).

## 1.0 — Stable

- Presets `strict` and `public_sector` validated in pilots (GOV-03); the preset editor moved to 0.2 (C6).
- LMS connectors (QUA-02); full learning modules (QUA-08).
- External Git remotes (VER-02); declarative logic layer (BLD-05).
- Duplicate hints in catalog (UX-03); ERP view packages (DAT-05); desktop-database import (MIG-04).
- Discovery sources for low-code platforms and file shares (MIG-11). *(RF-15)*
- HA validated with measured sizing (OPS-07; the reference architecture moved to 0.2, C1); LTS line,
  published support period, external penetration test (OPS-10, MFR-03; preparation package in 0.2,
  C7).
- Technical documentation for integrators' conformity assessments (MFR-07).
- Framework agreement template reviewed by labour-law counsel (WC-09).

## 2.x

- Server apps with gVisor, managed base image, per-app network, background jobs via views (RUN-10).
- Tenant administration UI and central template catalog (STA-04); guest UI and external forms
  (IAM-12, PRIV-13).
- Write-back to systems of record through approved actions (MIG-10).
- Registering external web apps behind the platform login (MIG-06).

## Python statement

*(RUN-11.)* Python arrives in two steps: in-browser Python with a curated, mirrored package set in
0.3 (no server, same sandbox), and isolated server apps in 2.x after the static runtime has been
stable in production. Until then, server-side computation happens in data views.

## Not planned

- Spreadsheet formula translation into app code (withdrawn; spreadsheets remain data sources and
  export targets).
- Vendor telemetry.
- A paid or "enterprise" edition. Everything is developed in the open under MIT.
