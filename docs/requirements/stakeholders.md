# Stakeholders

papaia Studio's requirements were developed in a structured workshop in which twelve stakeholder roles
discussed the problem in two rounds, followed by an independent design review. This document
records the roles, their core concerns and dealbreakers, the consensus principles, and how the
conflicts between them were resolved. Requirement IDs refer to [catalog.md](catalog.md).

## Consensus principles

1. **The safe path is the fastest path.** Private apps without company data go live in minutes,
   without training, ticket or review. Friction appears only where risk appears. Broad adoption
   is itself a security requirement: every tool that is built on papaia Studio is one less tool built
   in the shadows.
2. **Enforcement, not declaration.** What the gateway does not enforce does not exist. Manifests
   are compared with code and observed calls, not accepted as self-assessment.
3. **No credentials in apps or with builders; no IdP token in the browser.**
4. **Every egress channel is its own classified scope.** The data class decides, not the mere
   existence of a scope.
5. **Risk-based, diff- and hash-bound review.** Ship byte-for-byte what was approved.
6. **The lifecycle does not end at release.** Team, named person and deputy; leaver handover;
   recertification; freeze rather than silent continuation or hard shutdown.
7. **Qualification enables, it does not sanction.** Stored as level plus expiry, checked
   server-side on every author path; expiry means a change freeze, not shutdown.
8. **Works-council-ready by design.** No content logging, pseudonymous usage data, aggregates
   from k ≥ 5, break-glass re-identification with notification.
9. **One history, one human click to publish.** The LLM never publishes or widens scopes.
10. **No lock-in, including to us.** Any OIDC provider, open specifications, open export formats,
    and all controls in the open-source code base. papaia Studio has no paid edition.

## Personas

| Role | Core concerns | Dealbreakers | Key requirements |
|---|---|---|---|
| **CISO / ISO** | Containment of untrusted code, credential hygiene, kill switch, evidence for ISO 27001 / NIS2 | Credentials in apps; IdP tokens in the browser; no central kill switch; unreviewed egress | IAM-01..05, RUN-04, EGR-02..04, OPS-01, LOG-03 |
| **Data protection officer (DPO)** | Purpose limitation, data minimisation, records of processing, data-subject rights, LLM data transfers | Personal data to third-country LLMs; no erasure path; uploads as shadow copies | EGR-01/02, PRIV-01..14, DAT-04 |
| **Works council (WC)** | No performance or behaviour monitoring (§ 87(1) no. 6 BetrVG), clear purposes, transparent logs, qualification on working time | Per-person usage statistics; content logging; ranking or scoring of employees; vague framework agreement | WC-01..10, LOG-02/04, QUA-04/05, GOV-21 |
| **IT operations (OPS)** | Low operating effort, no DNS/certificate work per app, config as code, backups, upgrades | One container per app; manual certificate work; unpredictable load; untestable restore | RUN-02, OPS-02..08, STA-01 |
| **End user (USR)** | Tools that work, plain language, trust signals, versions like a document library | Jargon; tools that disappear when the author leaves; mandatory training to *use* an app | UX-01..06, RUN-07, GOV-12/14, VER-05/06 |
| **Citizen developer (CDV)** | Build quickly with real data, share with the team, spreadsheets in and out | Training before first prototype; weeks of review for a team list; no export | GOV-02, GOV-07, EGR-05, MIG-03, DAT-03 |
| **Developer (DEV)** | Local workflow, Git, typed SDK, same checks locally and on the server | Proprietary editor only; no local runner; opaque review results | DX-01..06, VER-01/02, OPS-03 |
| **Management (MGT)** | Reduce shadow IT risk without killing productivity; cost control; no lock-in | Per-user/per-app licensing; heavy process for trivial tools | LLM-04, OPS-08, STA-03, GOV-03 |
| **Internal audit (AUD)** | Separation of duties, immutable evidence, point-in-time reports, recertification | Self-approval; mutable history; no evidence who could do what when | GOV-05, VER-03/04, LOG-01, QUA-10, GOV-13 |
| **Enablement (ENA)** | Qualification as enablement, short modules, reusable content, champions | Long mandatory courses; storing test scores; qualification as sanction | QUA-01..11, GOV-07, MIG-08 |
| **Product strategy (PRD)** | Works outside one stack, Entra path, real connectors, clear positioning | Only usable with one IdP; no data path beyond demo data | IAM-08/09, DAT-03/05, STA-01/02 |
| **Red team (RT)** | Confused deputy, token theft, prompt injection, exfiltration, bait-and-switch, reviewer attacks | Shared multi-audience tokens; LLM can publish; previews with reviewer rights | IAM-05..07, LLM-01..03, BLD-02, GOV-09 |
| **Helpdesk / L1 (HD)** *(added after review, RF-10)* | Diagnose "the app does not work" without the owner and without business data | Every incident escalates to an owner who is on leave | OPS-11 |
| **Guests and externals** *(added after review, RF-10)* | Members, volunteers, B2B guests without company account | Not representable in the data model | IAM-12, PRIV-13 |
| **Accessibility representatives** *(added after review, RF-11)* | Usability with assistive technology; public-sector procurement | Inaccessible shell or templates | UX-06, UX-07, BLD-09 |

## Conflict resolution

| Conflict | Positions | Resolution | Requirements |
|---|---|---|---|
| Service credentials vs. user-token principle | CISO, OPS, RT: no credentials. CDV, PRD, MGT: ERP and aggregation do not work without. | **Data views**: credential only in the connector configuration, data owner, fixed result schema, k ≥ 5, kill switch. The app gets a scope on the view, never the credential. Precise dealbreaker: no credentials *in apps or with builders*. | DAT-03, DAT-04 |
| IdP token exchange vs. Entra and others | CISO, RT: RFC 8693 mandatory. PRD: Entra supports only on-behalf-of. | **Gateway as STS**. Token exchange only for downstreams that need IdP tokens. Passthrough only as red legacy mode. | IAM-02, IAM-03 |
| Complete audit vs. performance monitoring | CISO, RT, AUD: every call, forensics > 90 days. WC, DPO: movement profiles. | **Two log classes**: long governance trail; pseudonymous access log with separate key, reads aggregated; break-glass with notification; security events longer. | LOG-01..04 |
| Anomaly detection per person | RT: volume per user. WC: behavioural scoring. | Primarily per app and tool; per pseudonym only absolute thresholds; alerts lead to four-eyes review, never automatic HR consequences; rules are an annex of the agreement. | LOG-05 |
| WC review per app vs. bottleneck | WC: own review stage. CISO, MGT, PRD: committee meets rarely. | **Agreement categories**: information feed with objection period and deemed consent; active review only for deviations; forbidden purposes hard-blocked. | WC-01..03, GOV-21 |
| Re-review on every line vs. hotfixes | RT: every change. DEV, AUD, CISO, WC: capability changes only. | Every change is a new hashed version through the pipeline; human review only for capability changes (including form fields that write to the store); sampling for the rest; 100 % for report-relevant apps. Possible because data flows only through the SDK and gateway. | GOV-04 |
| Separation of duties vs. small organisations | AUD: creator ≠ approver ≠ owner. MGT, OPS, PRD, USR: nobody there. | Hard rule only author ≠ approver; owner = creator allowed; preset `small` allows post-review for T/H, never for K (external DPO as reviewer if needed). | GOV-05 |
| Owner person vs. team | AUD: only a natural person is accountable. ENA: team prevents orphaning. | Team as container, named person and deputy, both qualified; automatic handover task when one leaves. | GOV-11, GOV-12 |
| Training before first prototype | CISO, RT: 15-minute basic module. CDV, USR: dealbreaker. | Q1 private without course, with contextual hints; module due at first sharing or first company-data scope, inline with immediate unlock. Preset `strict` requires the module up front. | QUA-01, GOV-02 |
| Scope of Q2 | ENA: half a day. USR, CDV, MGT, PRD: 30–45 min max. | Q2 = 30-minute module plus practice task (own first team app in review) or placement test. Long formats only for Q3/Q4. | QUA-07, QUA-08 |
| Qualification expiry | CISO: downgrade after 12 months. ENA, WC, USR: no shutdown shock, no report to managers. | Validity by level; reminders to the person first; change freeze instead of shutdown; app-related notice to the team without reason. | QUA-05 |
| Spreadsheet export | USR, CDV: core feature. CISO, AUD, RT: exfiltration, formula injection. | Export inherits class; platform exporter with escaping and cover sheet; volume threshold from `personal`. | EGR-05, EGR-06 |
| Uploading private spreadsheet data | CDV, USR: immediately. DPO, OPS: shadow copies of personal data. | Uploads private, expiring, quota-bound, column detection, Art. 9 patterns blocked; **sharing only after a data owner turns the file into a view** (tightened after review, RF-02). | PRIV-08, DAT-10 |
| Storing builder transcripts | AUD, RT: traceability. DPO, WC, USR: behavioural data. | Release stores hash, model and confirmed summary; full text separate, owner/reviewer only, 30–90 days. | PRIV-09 |
| Git mandatory vs. invisible | DEV: external Git leading. USR, MGT: never see Git. OPS: no external dependency. | Internal Git always; external remote optional; two views (versions / Git). | VER-01, VER-02, VER-06 |
| Python early vs. operating load | CDV, DEV, CISO: Python now. OPS, PRD, MGT: triples the effort. | In-browser Python (0.3) and server-side aggregation through views; server apps only after a stable static runtime, with a public roadmap. | RUN-09, RUN-10, RUN-11 |
| Separate app domain vs. onboarding | RT: mandatory. OPS, MGT: no DNS API. | One separate registrable domain for all app content, one certificate, no per-app DNS (resolved by the iframe design, RF-03). | RUN-01, RUN-02 |
| Running with author rights | CISO: author rights as ceiling. DEV, RT: breaks legitimate cases. | Author ceiling only while unreviewed; after review by someone entitled to the class it no longer applies; reach beyond author rights requires data-owner review. | IAM-05, GOV-06 |
| Previews with real data | DEV: reviewer tests for real. RT, DPO: attack on the reviewer. | Default demo connector / fixtures; real data read-only under the author ceiling; writes blocked. | GOV-09 |
| Subject search as convenience | DPO: essential. RT: strongest spying tool. | Own role, request reference, four eyes before export, notification, audit. | PRIV-06, IAM-10 |
| Detailed error messages | OPS, USR: name the cause. RT: enumeration oracle. | Users see the capability and how to request it in plain language; technical cause only in owner/admin logs and the helpdesk view (codes only). | QUA-06, OPS-11 |
| Built-in quiz as evidence | OPS, ENA: minimal solution. RT: privilege escalation. | Quiz grants at most Q2, into a signed platform attribute store; Q3+ only from IdP/LMS. | QUA-02 |
| Open-source boundary | Workshop: paid governance depth vs. free security controls. | **Superseded**: papaia Studio is entirely open source under MIT (ADR-0083). Nothing is held back. | STA-05 |
| Mandatory data sheet vs. friction | DPO: mandatory fields. USR, PRD: drives users away. | Pre-filled from code and catalog; only purpose and retention asked; legal fields added in DPO review from `personal`. | PRIV-01 |
| Supplier contact persons as personal data | DPO: personal. USR: then every purchasing tool is a case. | Separate low class `partner_contact` with template and team-lead approval. | EGR-01 |
| Inventory first vs. runtime first | Review: two products, two buyers. | Inventory works standalone from 0.1; runtime scope in 0.1 is narrow. | STA-06, [roadmap](../roadmap.md) |
