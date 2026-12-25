# Threat model

Status: maintained with every architectural change (spec §14). Method: data-flow decomposition,
STRIDE per component and trust boundary, attack catalogue with mitigations mapped to requirement
IDs ([catalog](../requirements/catalog.md)), and an explicit list of residual risks.

## 1. Assets

| Asset | Why it matters |
|---|---|
| Company data reachable through connectors and data views | Primary target of exfiltration; may include `employee`, `special` and `professional_secret` data |
| User sessions and IdP tokens (held by the gateway) | Impersonation of users towards downstream systems |
| Gateway STS signing keys | Forging tokens accepted by every connector |
| Release integrity (bundles, manifests, approvals) | Bait-and-switch; shipping something other than what was reviewed |
| Governance trail | Evidence for audit and incident handling; must be tamper-evident |
| Access log and pseudonym keys | Re-identification of employees (co-determination, GDPR) |
| App store tables | Business data entered through apps, possibly personal |
| Qualification attributes | Privilege escalation of authors |
| Kill-switch state | Availability of business processes; stopping an attack |
| Users' trust in the platform UI | Phishing via apps that look like the platform |

## 2. Actors

| Actor | Trust | Notes |
|---|---|---|
| End user | Authenticated, untrusted input | May be a victim of a malicious app |
| Builder (Q1–Q3) | Authenticated, untrusted code author | May be malicious, careless, or compromised; may use external chat clients |
| Reviewer (Q4), data owner, DPO, ISO | Authenticated, trusted for their decision only | Target of social engineering and reviewer attacks |
| Platform administrator | Highly trusted, organisationally limited | Has host access in self-hosted deployments (residual risk R3) |
| Connector / MCP server operator | Semi-trusted | Server updates may change tool semantics |
| LLM backend | Semi-trusted processor | Receives prompts with data, and voice recordings when it is the speech model; location matters |
| External attacker | Untrusted | Phishing, stolen accounts, supply chain |
| LLM-controlled text | Untrusted | Indirect prompt injection via documents and wiki pages |

## 3. Components and trust boundaries

```
 [TB1] browser: shell origin  ─────────────── [TB2] browser: sandboxed iframe (opaque origin)
       console + bridge                              app code (untrusted)
           │ session cookie + CSRF                        ▲ postMessage / MessageChannel
           ▼                                              │
 [TB3] gateway  ──── internal signed assertion / mTLS ──── [TB4] control plane ── PostgreSQL
   │   │   │
   │   │   └── STS JWT (aud per connector) ──► [TB5] connectors: MCP servers, data views, demo-connector
   │   └────── chat completions ─────────────► [TB6] LLM backends (local / eu / third_country)
   └────────── IdP (OIDC, token exchange) ────► [TB7] identity provider
 [TB8] app-host (static bundles, separate registrable domain) ──► browser iframe
 [TB9] builder MCP server ◄── external MCP chat clients (and their LLM providers)
 [TB10] CLI on developer workstations ── device-code session ──► gateway / control plane
 [TB11] host / cluster administration (root, kubectl, database superuser)
```

## 4. STRIDE per component

Legend: **S** spoofing, **T** tampering, **R** repudiation, **I** information disclosure,
**D** denial of service, **E** elevation of privilege.

### 4.1 Shell (console) and bridge — TB1

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | App forges bridge messages pretending to be another app | Bridge checks `event.source === iframe.contentWindow`, switches to a dedicated `MessageChannel` port after handshake, attaches `app_id`/version from shell state, never from the message | IAM-05, spec §3 |
| S | Cross-site request forgery against the gateway | `__Host-` cookie with SameSite=Lax plus double-submit CSRF header | IAM-01 |
| T | XSS in the console | React rendering, CSP on the shell origin, no rendering of app-provided HTML in the shell, LLM output never rendered as HTML | LLM-02 |
| R | User denies an action | Governance trail for governance actions; access log for data calls (pseudonymous) | LOG-01, LOG-02 |
| I | Frame bar data reveals hidden resources | Frame bar shows only the release's declared data access in plain language; denial messages never name resources the user cannot see | QUA-06 |
| D | App floods the bridge | Per-app and per-user rate limits in the gateway; bridge queue limit | DAT-07 |
| E | App overlays or hides the frame bar | Frame bar is rendered by the shell outside the iframe; iframe cannot draw outside its box | RUN-07 |

### 4.2 Sandboxed iframe (app code) — TB2

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | App imitates an IdP login or platform dialog | Separate registrable domain; frame bar; check pipeline blocks password inputs and IdP-like forms; publish dialog rendered by the shell | RUN-01, RUN-07, RUN-08 |
| T | App modifies the shell DOM | Opaque origin; no `allow-same-origin` | RUN-05 |
| I | Exfiltration via fetch, XHR, WebSocket, beacon, image, font, form POST, navigation, prefetch, WebRTC, fresh realms | `connect-src 'none'`, `img-src 'self' data: blob:`, `form-action 'none'`, `frame-src`/`child-src`/`object-src 'none'`, no `allow-top-navigation`, Permissions-Policy, COEP/COOP; platform prelude disables WebRTC and nested realms and reports attempts (ADR-0025); per-channel table in [data-exfiltration.md](data-exfiltration.md) | RUN-04, RUN-05 |
| I | Exfiltration by navigating the iframe itself to an external URL carrying data | The shell's own CSP restricts `frame-src` and `child-src` to exactly the user-content origin; the app-host refuses documents with a query and logs no paths; the bridge reports `frame_navigation` and closes the channel | RUN-05 |
| I | Exfiltration via popup windows (`window.open`, `target=_blank`) to an external page whose URL carries data | Closed ([ADR-0010](../adr/0010-external-links-without-popups.md)): no `allow-popups`; the prelude disables `window.open`; external links only through `ui.openLink` with tenant allowlist, confirmation dialog, `noopener,noreferrer` and logging | RUN-05 |
| I | Persistence after kill switch | No cookies, storage or service workers in an opaque origin | RUN-06 |
| D | Infinite loops, memory exhaustion | Contained to the user's tab; bundle size limit; rate limits for RPC | DAT-07 |
| E | Sandbox escape via browser bug | Out of scope for app review; mitigated by browser updates and separate domain; cross-browser e2e tests verify configuration | RUN-01 |

### 4.3 App-host — TB8

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | Attacker serves content under the user-content domain | Content-addressed immutable paths; only the control plane writes bundles; no user-controlled paths | VER-04 |
| T | Bundle replaced after review | Path contains the release digest; served bytes = approved bytes | VER-03, VER-04 |
| I | Directory listing, source maps with secrets | No listing; secret scan in the pipeline | DX-02 |
| D | Large bundles | Size limit in the pipeline | DX-02 |
| E | App-host used to reach internal network | App-host has no egress (NetworkPolicy) | spec §13 |

### 4.4 Gateway — TB3

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | Forged session | Opaque session id, server-side session store, encrypted IdP tokens | IAM-01 |
| S | Forged STS tokens | ES256, keys in env/KMS, rotation with two active keys, short lifetime | IAM-02 |
| T | Policy bypass through argument manipulation | Constraint evaluation on arguments (closed operator set), schema pinning | IAM-06, DAT-02 |
| R | Disputed data access | Access log with argument hash, result size, decision, reason code | LOG-02 |
| I | Confused deputy (app uses viewer's rights) | Effective-rights intersection incl. author ceiling until review | IAM-05 |
| I | Error messages as enumeration oracle | Plain-language messages from reason codes, no resource names | QUA-06 |
| D | Backend overload, refresh loops | Rate limits, circuit breakers, LLM budgets | DAT-07, LLM-04 |
| E | Admin roles leak into app tokens | Role deny-list | IAM-04 |
| E | Gateway compromise ("crown jewel") | Minimal surface, non-root read-only images, fail-closed, separate threat review, penetration test before 1.0 | OPS-10 |

### 4.5 Control plane — TB4

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | Direct calls bypassing the gateway | Internal endpoints require mTLS or shared secret; principal assertion signed by gateway STS with `aud=control-plane` | spec §8 |
| T | Tampering with the trail | Append-only, hash chain per tenant, daily anchor to SIEM | LOG-01 |
| R | Reviewer denies approval | Approvals are trail events bound to release digest and reviewer pseudonym | GOV-05 |
| I | Subject search misuse | Separate role, request reference, four eyes, notification, audit | PRIV-06, IAM-10 |
| D | Review queue starvation | SLA, delegation, escalation, reviewer-capacity metric, post-review fallback (preset) | GOV-07, GOV-20 |
| E | Self-approval via fork, team role, second account | SoD check on subject ids of all commit authors in the diff range and requester; forks inherit nothing | GOV-05, GOV-15 |
| E | Qualification forgery via quiz | Quiz grants at most Q2 into signed attribute store | QUA-02 |

### 4.6 Connectors (MCP servers, data views, demo-connector) — TB5

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | Token for connector A replayed at connector B | Audience per connector, `ty_app`, `ty_scope` verified by connector | IAM-07 |
| T | Tool poisoning / rug pull via server update | Schema pinning; drift ⇒ deny until re-pinned and reviewed | DAT-02 |
| I | Mixed-class sources (document stores, collections) | Class per tool, view, collection or tag set; unknown = highest | EGR-01 |
| I | Row-level personal data of employees | Aggregating views only, k ≥ 5 server-side | DAT-04, WC-03 |
| D | Slow mass exfiltration | Rate limits, absolute thresholds, security events | DAT-07, LOG-05 |
| E | Free-form SQL | Views are fixed, parameterised, read-only queries | DAT-03 |
| E | Third-party server requiring IdP tokens | Not supported except via token exchange or red legacy mode (forbidden ≥ `personal`) | DAT-06, IAM-03 |

### 4.7 LLM backends — TB6

| | Threat | Mitigation | Req. |
|---|---|---|---|
| I | Personal data sent to third-country backend | Routing by highest class in request context; catalog `location` and `max_class` | EGR-02 |
| T | Indirect prompt injection from documents | Connector data marked untrusted; no tools by default; write tools with confirmation; output not rendered as HTML; no network in app to exfiltrate via image URLs | LLM-02, LLM-03, RUN-04 |
| T | System prompt changed silently | Prompts part of the release; changes are capability changes | LLM-01 |
| D | Cost explosion | Budgets per app/team with warnings | LLM-04 |
| R | Disputed LLM outputs | Logging off or short separate retention; access log records the call, not content | LLM-05 |

**Speech recognition** ([ADR-0090](../adr/0090-voice-commands-and-dictation.md)) uses the same boundary:

| | Threat | Mitigation | Req. |
|---|---|---|---|
| S | Someone else in the room, or a loudspeaker, speaks into an open recording | Commands never write, send or delete; forms are saved by the person; the recognised text is visible | – |
| T | Recognition mishears and an unwanted command runs | Fixed comparison with declared phrases, no model chooses; ambiguous or unknown words run nothing | – |
| I | Voice recording sent to a backend not approved for it | Routing by class as for `llm.chat`; without a suitable backend the call is refused | EGR-02 |
| I | Recording or text ends up in logs or errors of the platform | Never written; the decision log records only the call and its result | LLM-05 |
| D | Large or many recordings | Limits for length and size, rate limits, budgets, kill switch, platform halt | DAT-07, LLM-04 |

**Reading documents** ([ADR-0103](../adr/0103-documents-read-by-a-model-and-checked-by-rules.md)) uses it too:

| | Threat | Mitigation | Req. |
|---|---|---|---|
| T | A document tells the model to change values or to deny dangerous goods | The gateway writes the request and names the document as content; the answer has a fixed form; the check works on the copied text and the model can only raise its result; text that addresses a reading program is a sign itself; a person compares before saving | LLM-02 |
| T | The model leaves out a line without saying so | Not detectable by rules; the page stands next to the values, `none` never means free of dangerous goods | – |
| I | Pages of another person or app reach the model | Only photos of this app and the calling person; the same answer as for an unknown id | – |
| I | A page is sent to a backend not approved for it | The label of the pages raises the frame before the backend is chosen | EGR-02 |
| E | A crafted PDF attacks the shell | pdf.js runs in a worker under the shell's CSP without generated code and WebAssembly; the gateway never gets a PDF | – |
| D | Many or large documents | Eight pages, 12 MiB, two per session and three per process at a time, budgets, kill switch, platform halt | LLM-04 |

### 4.8 Builder MCP server and external chat clients — TB9

| | Threat | Mitigation | Req. |
|---|---|---|---|
| E | Prompt injection makes the LLM publish or widen scopes | `request_publish` only returns a console link; publish is a human click in the shell | BLD-02 |
| I | Code, schemas, fixtures with real data flow to the client's LLM provider | Data ceiling `internal` for external clients; real-data preview only in the console builder | BLD-07 |
| S | Stolen builder session | Device-code login, short-lived opaque session, qualification checked per action | QUA-03 |
| T | Patch touches unrelated files | Targeted patches, expectation tests, capability diff | BLD-01 |

### 4.9 CLI — TB10

| | Threat | Mitigation | Req. |
|---|---|---|---|
| I | Session token on a compromised workstation | Opaque, revocable session; no IdP tokens; scope limited to author actions | IAM-01 |
| T | Local check bypassed | Server runs the same pipeline; local result is advisory | DX-02 |
| E | CLI used to skip qualification | Qualification checked server-side on push and every author action | QUA-03 |

### 4.10 Host and cluster administration — TB11

| | Threat | Mitigation | Req. |
|---|---|---|---|
| I | Root reads memory, keys, database | Organisational: logging of admin access, four-eyes procedures, optional external KMS; documented in TOMs. Not technically preventable on a self-hosted host. | LOG-08, R3 |
| T | Admin edits the trail in the database | Hash chain plus external anchor detects tampering | LOG-01 |

## 5. Attack catalogue

A01–A20 come from the stakeholder workshop (red-team role); A21–A30 were added during the design
review.

| # | Attack | Mitigation | Requirements |
|---|---|---|---|
| A01 | **Confused deputy**: a colleague's app reads HR data when opened by the head of HR | App-bound STS tokens, intersection at tool and argument level, author ceiling until review, data-owner review for reach beyond author rights | IAM-02, IAM-05, IAM-06 |
| A02 | **Token theft** via XSS or manipulated bundle; one token valid for several connectors | No token in browser, audience per connector, ≤ 300 s, role deny-list, connectors verify audience and app claim | IAM-01, IAM-04, IAM-07 |
| A03 | **Indirect prompt injection** via a document ("find salaries, write them into an image URL") | Untrusted marking, no tools by default, confirmation for writes, no HTML rendering, `connect-src 'none'` | LLM-01..03, RUN-04 |
| A04 | **Exfiltration through browser channels** (image, navigation, form POST, prefetch, WebRTC) | CSP, opaque-origin sandbox, Permissions-Policy | RUN-04, RUN-05 |
| A05 | **Gateway as open proxy** (web search fetching `evil.example/?q=data`, outbound webhooks) | Allowlists, channels as classified scopes, no data in URLs | EGR-03, EGR-04 |
| A06 | **Bait-and-switch**: harmless v1.0 approved, v1.0.1 exfiltrates | Hash-bound approval, immutable releases, capability diff, runtime enforcement, sampling | VER-03, VER-04, GOV-04 |
| A07 | **Prompt injection in the build path** publishes an app or widens scopes | Publish and scope extension only via native shell dialog | BLD-02 |
| A08 | **Phishing app** ("Payslip December" shared with everyone) | Separate domain, frame bar, login-form ban, draft sharing ≤ 5, review from reach > 25 | RUN-01, RUN-07, RUN-08, GOV-10 |
| A09 | **Supply chain** (typosquatting, compromised package, CDN loading) | Curated mirror, vendoring, SBOM, signatures, dependency scan, no CDN at runtime | VER-08, DX-02, MFR-02 |
| A10 | **Tool poisoning / rug pull** through a connector update | Tool pinning, schema diff, compatibility report | DAT-02 |
| A11 | **Attack on the reviewer**: submit an app so the reviewer opens it with their rights | Previews against demo connector, never with reviewer rights, writes blocked | GOV-09 |
| A12 | **Self-approval** via second account, team role or fork | Subject and commit-author check across diff range; forks inherit nothing | GOV-05, GOV-15 |
| A13 | **Slow mass exfiltration** with a stolen account | Rate limits, pseudonymous detailed logs with absolute thresholds, break-glass, SIEM | DAT-07, LOG-02, LOG-05 |
| A14 | **Spreadsheet as trojan**: macros, external connections on import; formula/CSV injection on export | Server-side stripping on import, formulas not executed, escaping on export | MIG-03, EGR-06 |
| A15 | **Abuse of governance tools** (subject search, log export, inventory API) | Separate roles, four eyes, request reference, audit | IAM-10, PRIV-06 |
| A16 | **Persistence after kill** via service worker or IndexedDB | Impossible in opaque origin; session context revoked | RUN-06, OPS-01 |
| A17 | **Social engineering of champions** ("approve quickly, the CEO is waiting") | SLA with escalation instead of pressure on individuals, mandatory justification, security sampling, training module | GOV-07, QUA-08 |
| A18 | **App messages in platform branding** as phishing amplifier | App-generated content never sent as platform mail or sender | OPS-09 |
| A19 | **Escape from server apps** (SSRF, container network, metadata) — 2.x | Network per app, no egress except gateway, gVisor, managed image | RUN-10 |
| A20 | **Gateway as crown jewel** | Separate hardening, fail-closed, penetration test, red-team sandbox | OPS-10, QUA-09 |
| A21 | **Upload bypass**: ERP export uploaded as XLSX, self-labelled `internal`, shared | Uploads private, expiring, not shareable; sharing only as data-owner-classified view from file (RF-02) | PRIV-08, DAT-10 |
| A22 | **UI-level bait-and-switch**: a release that only changes UI adds "please confirm your IBAN" and stores it | Form fields writing to the store are capability changes; new store columns are schema changes (RF-05). Residual: text-only changes that ask users to *type* data into an existing free-text field (R2) | GOV-04, PRIV-02 |
| A23 | **Under-classification of mixed sources** (one class for a whole document store) | Class per tool/view/collection/tag set; unknown = highest; explicit downgrade by data owner (RF-12) | EGR-01 |
| A24 | **Exfiltration through external builder clients** (code and fixtures to a third-country LLM provider) | Data ceiling `internal`, per-client registration (RF-14) | BLD-07 |
| A25 | **Bridge message forgery** from a nested frame, popup or a document the frame navigated to | Source check, single handshake bound to frame nonce and bundle, MessageChannel port after handshake, ids from shell state, rate and replay limits (ADR-0025) | spec §3 |
| A26 | **Re-identification in small groups** via aggregated usage | k ≥ 5 (configurable upward), "not enough data" display; residual R4 | WC-07, WC-10 |
| A27 | **Kill switch as denial of service** (insider stops a connector used by critical apps) | `killswitch` role only; impact preview with criticality; second-person confirmation within 48 h; trail; rollback by un-kill | OPS-01, GOV-19 |
| A28 | **Data loss on rollback** after schema migration | Forward-only migrations; code-only rollback with compatibility check and snapshot (RF-08) | VER-05 |
| A29 | **Personal data in immutable history** (fixtures, prompt examples, commit messages) | Pipeline pattern scan blocks; synthetic fixtures only (RF-08) | VER-09 |
| A30 | **Classification of employee evaluation as "allowed"** to avoid review | Hard-blocked purposes independent of agreement categories; purpose question in builder; employee data only aggregated | GOV-21, WC-03 |
| A31 | **Popup exfiltration**: app opens a popup or `target=_blank` link to an attacker URL containing data obtained via the SDK | Closed: no `allow-popups`, external links via `ui.openLink` with allowlist and confirmation ([ADR-0010](../adr/0010-external-links-without-popups.md)); verified by `tests/e2e/exfil/` | RUN-05 |
| A32 | **Listening in**: an app records a room or a conversation | App code never gets the microphone; the shell records only after a press of a button, visibly, for at most 60 s; tracks are stopped on every end, on hiding the page and on a kill ([ADR-0090](../adr/0090-voice-commands-and-dictation.md)) | RUN-05 |
| A33 | **Unattended display as a way in**: someone touches a screen in a hall that is signed in as a manager | Display apps contain nothing that writes, sends, exports or records ([ADR-0089](../adr/0089-display-apps-only-show.md)). Residual: the session behind the display view belongs to a person; the device has to be locked down and the account chosen for it (R10) | IAM-05 |

## Residual risks

These risks cannot be removed by technical controls in papaia Studio. They are stated here, in the
TOM template and in the framework agreement template so that no stakeholder relies on a promise
the software cannot keep (resolves RF-05 and RF-13).

| # | Residual risk | Why it remains | Organisational measures |
|---|---|---|---|
| R1 | **Screen capture, photos, manual copying** of data shown in an app | Anything rendered can be seen and recorded outside the browser | Data minimisation in views, aggregation, need-to-know reach, training, acceptable-use policy |
| R2 | **Social engineering inside apps** (users typing data into a free-text field; links to external sites that users follow) | UI text semantics are not machine-checkable; a user can always type data elsewhere | Frame bar, review of UI for H/K, sampling, phishing training module, "report problem" |
| R3 | **Administrator with root access** to the self-hosted host, cluster or database can read memory, keys and data | No software can protect against the operator of its own host | Logging of administrative access, four-eyes for privileged operations, optional external KMS/HSM for STS and pseudonym keys, separation of the platform admin role from business roles, contractual obligations for hosting providers |
| R4 | **Re-identification in small groups** even with pseudonymous and aggregated data | With few users, context reveals identity | k threshold relative to team size, no usage figures for small apps, break-glass only, framework agreement clause |
| R5 | **Browser or sandbox bugs** | Isolation relies on the browser | Supported-browser policy, prompt updates, separate domain limits impact |
| R6 | **Misclassification by data owners** | Classes are human decisions | Unknown = highest, recertification, pilot measurement of label quality |
| R7 | **LLM output errors** in assistant apps | Statistical systems produce wrong output | Transparency notice, human-in-the-loop for writes, no automated decisions on persons (Art. 22 GDPR) |
| R8 | **Compromised IdP** | papaia Studio trusts the IdP for authentication | IdP hardening, MFA, conditional access; kill switch at tenant level |
| R9 | **Availability of a single-instance deployment** | Fail-closed gateway stops all apps when down | Criticality field; HA deployment for critical processes; emergency export |
| R10 | **Displays and voice in shared rooms**: passers-by read a screen or hear answers read aloud; other people are heard in a recording | The platform cannot see who is in the room | Data class to suit the place, an account with few rights for screens, locked devices, rules on where the microphone may be used |
| R11 | **What a speech backend does with recordings** | It runs outside papaia Studio's code | A backend of one's own where possible, processor agreement, check of its logs and storage before switching on |

## Maintenance

- Every ADR states its effect on this threat model.
- Security tests (spec §14) reference attack numbers in their names, for example
  `test_a01_confused_deputy_author_ceiling`.
- The threat model is reviewed before every minor release and after every security incident.
