# Security model

This document explains *how* papaia Studio enforces its security properties and *why* each mechanism is
built the way it is. The normative definitions are in [spec.md](../architecture/spec.md); threats
and residual risks are in [threat-model.md](threat-model.md).

## 1. Enforcement point

App code is untrusted. Every permission that matters is evaluated in the **gateway**, the only
component that holds user sessions and the only component that can reach connectors, LLM backends
and app storage. Declarations in the manifest are inputs to that evaluation, never a substitute for
it (spec principle 1).

Consequences:

- An app without a declared and approved scope cannot use it, whatever its code does.
- Review effort can concentrate on capability changes, because everything that moves data is a
  gateway call that the gateway can see and refuse.
- Claims that the gateway cannot observe (what an app's UI asks users to type, what users do with
  their screen) are documented as residual risks rather than promised.

## 2. Effective rights

For every runtime call:

```
effective = user_rights ∩ app_permissions ∩ data_class_policy ∩ author_ceiling(while unreviewed)
```

| Term | Source | Why |
|---|---|---|
| `user_rights` | Connector ACL mapping and group requirements, from the user's IdP claims | An app can never give a user more than they already have |
| `app_permissions` | Scopes declared in the release manifest **and** approved for that release | Least privilege per app; approval is bound to the digest |
| `data_class_policy` | Active preset: which channels (LLM location, export, egress) are allowed per class | The class of the data, not the existence of a scope, decides where data may go |
| `author_ceiling` | Rights of the author snapshot at release time, applied only while the release is unreviewed | Prevents the confused deputy: an unreviewed colleague's app cannot use the head of HR's rights to read HR data |

Evaluation order (first deny wins, spec §5.3):

| # | Check | Reason code |
|---|---|---|
| 1 | Kill switch for tenant / app / release / owner / connector / view / scope | `killed` |
| 2 | Scope declared in release manifest | `undeclared` |
| 3 | Scope approved for this release | `unapproved` |
| 4 | User holds the downstream right | `user_forbidden` |
| 5 | Unreviewed release and author lacks the right | `author_ceiling` |
| 6 | Data-class policy for the channel | deny or obligation (for example `route_llm_local_only`) |
| 7 | Argument constraints | `constraint` |
| 8 | Rate limit | `rate_limited` |

Kill switches are checked first so that an emergency stop cannot be outweighed by any other rule.
Rate limiting is last because a call that would be denied anyway should not consume quota.

Obligations attached to an allow decision are binding for the gateway: `aggregate_min_k=5`,
`route_llm_local_only`, `confirm_destructive`, `log_detail`.

Author actions (build, share, request scope, request publish, approve) are a second dimension:
they are checked against the actor's **qualification level** on every path (console, CLI, builder
MCP). See [qualification-model.md](../governance/qualification-model.md).

## 3. Sessions and tokens

| Token | Held by | Lifetime | Purpose |
|---|---|---|---|
| IdP access/refresh/ID tokens | Gateway, encrypted at rest (AES-GCM) | As issued by IdP | Upstream identity; token exchange where required |
| `__Host-ty_session` cookie | Browser, shell origin only (HttpOnly, Secure, SameSite=Lax) | Session | Opaque id for the server-side session |
| CSRF token | Shell JavaScript, header `X-Papaia-Studio-CSRF` | Session | Double-submit protection for state-changing calls |
| STS JWT | Gateway → connector | ≤ 300 s | Per-call delegation: `sub` user, `act.sub` = `app:<id>@<version>`, `aud` connector, `ty_scope` |
| Principal assertion | Gateway → control plane | Short | `aud=control-plane`, header `X-Papaia-Studio-Principal` |
| CLI/builder session | CLI / builder MCP | Short, revocable | Opaque bearer from device-code login; author actions only |

Design rationale:

- **Why a gateway STS instead of IdP token exchange everywhere**: not every IdP supports RFC 8693,
  and on-behalf-of flows only work for APIs registered in the same IdP. Minting our own tokens
  gives per-connector audience, app binding and scope claims uniformly. Token exchange remains for
  downstreams that require IdP tokens (`auth_mode: token_exchange`). See ADR-0002.
- **Why SameSite=Lax**: deep links from mail and chat clients are top-level cross-site
  navigations; `Strict` would not send the cookie and would cause login loops. CSRF is covered by
  the double-submit header, which a cross-site page cannot set. (Resolves RF-03.)
- **Why apps have no token at all**: an opaque-origin iframe cannot hold cookies; the bridge adds
  identity on the shell side. A compromised bundle has nothing to steal.
- **Role deny-list**: configured administrative and break-glass roles are stripped before any
  STS token is minted, so a privileged user opening an app never lends those privileges.

### Key management

| Key | Algorithm | Storage | Rotation | Compromise impact |
|---|---|---|---|---|
| STS signing keys | ES256 | Env/file or external KMS | Scheduled (default 30 days); two keys active during overlap; JWKS at `/.well-known/jwks.json` with `kid` | Forged downstream tokens until rotation |
| Session encryption key | AES-256-GCM | Env or KMS | On compromise; re-login required | Decryption of stored IdP tokens |
| Pseudonym key `k_pseudo` | HMAC-SHA256 | Separate secret, optionally KMS | Per retention period; old keys destroyed after retention (crypto-shredding) | Linking pseudonyms across the access log |
| Trail mapping key | AES-256-GCM | Separate secret | Per retention period, destroyed after retention | Re-identification of trail actors |
| Internal service credential | mTLS certificates or shared secret | Secret store | Yearly or on compromise | Calls to internal control-plane endpoints |
| Bundle signing key | Sigstore keyless or configured key | CI / control plane | Per policy | Forged release provenance |

Keys are separated so that one compromise does not unlock everything; in particular, the
pseudonym and trail-mapping keys are not available to the gateway's request path beyond HMAC
computation. On a self-hosted host, a root administrator can still read keys from memory; this is
residual risk R3 and is handled organisationally (resolves RF-13).

## 4. Browser isolation (CSP and sandbox)

Apps run in `<iframe sandbox="allow-scripts allow-forms allow-modals">` loaded from a
separate registrable domain. Without `allow-same-origin` the document has an opaque origin: no
cookies, no localStorage, no IndexedDB, no service workers. There is no `allow-popups`,
`allow-top-navigation*` or `allow-downloads` (ADR-0010).

App-host response headers (spec §3, ADR-0025):

```
Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:;
  connect-src 'none'; form-action 'none'; frame-src 'none'; child-src 'none'; worker-src 'none';
  object-src 'none'; manifest-src 'none'; base-uri 'none';
  require-trusted-types-for 'script'; trusted-types 'none'; frame-ancestors <shell-origin>
  [HTML documents: ; sandbox allow-scripts allow-forms allow-modals]
Permissions-Policy: accelerometer=(), camera=(), clipboard-read=(), clipboard-write=(), ... (48 features)
Cross-Origin-Embedder-Policy: require-corp
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Resource-Policy: cross-origin
X-DNS-Prefetch-Control: off
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Access-Control-Allow-Origin: *
```

| Directive | Closes |
|---|---|
| `connect-src 'none'` | fetch, XHR, WebSocket, EventSource, beacon — the main exfiltration path. Non-negotiable. |
| `img-src 'self' data: blob:` | Image-URL exfiltration used in prompt-injection attacks |
| `form-action 'none'` | Form submission to any target (`allow-forms` stays only so that `submit` events fire) |
| `frame-src`, `child-src`, `object-src 'none'` | Nested browsing contexts and plugins |
| `worker-src 'none'` | Workers and service workers |
| `manifest-src 'none'` | Manifest fetches |
| `base-uri 'none'` | Base-tag hijacking of relative URLs |
| Trusted Types `'none'` | HTML sinks (`innerHTML`, `document.write`, `DOMParser`) where supported |
| `frame-ancestors <shell>` | Framing of app content by other sites |
| `style-src 'unsafe-inline'` | Accepted for usability of generated UIs; styles cannot make network requests under `default-src 'none'` except via allowed sources |

The shell's own CSP restricts `frame-src` and `child-src` to exactly the user-content origin, so
the iframe cannot be navigated to an external URL. The app-host refuses HTML documents requested
with a query, outside an iframe or containing frame markup, and logs no paths or queries.

**Platform prelude.** CSP cannot govern WebRTC (ICE candidates go to any STUN/TURN server) or a
fresh JavaScript realm from a same-origin `about:blank` frame. The app-host therefore inserts a
prelude as the first script of every app document. It pins throwing stubs over network, WebRTC,
worker and window APIs, refuses frame-like elements on every insertion path, reports every
blocked attempt and CSP violation to the shell, and performs the bridge handshake. Every channel,
its controls, tests and residual risk are listed in [data exfiltration](data-exfiltration.md).

**External links** go through `studio.ui.openLink()`: tenant allowlist, https only, a shell
confirmation dialog showing host and full address, opened with `noopener,noreferrer`, logged
(ADR-0010).

Camera and microphone stay off in every app frame. Photos and speech are taken by the console's own
dialogs, whose documents alone carry `camera=(self), microphone=(self)`; the app receives the photo's
id or the recognised text (ADR-0042, ADR-0090). A recording is passed to the configured model and
dropped; the [threat model](threat-model.md) lists the remaining risks.

### Bridge

- The shell accepts a handshake only from `iframe.contentWindow`, only once, and only with the
  frame nonce (`name="ty:<nonce>"`) and the framed bundle's `<tenant>/<digest>`, then talks over a
  dedicated `MessageChannel` port.
- Requests are validated by schema and size, rate limited (token bucket) and never replayed (id
  window); the prelude and SDK never post with a wildcard target origin.
- `app_id` and version come from shell state, never from the message.
- Downloads, clipboard and printing are SDK calls (`studio.export`, `studio.ui.copy`), so they
  are policy-checked egress.

## 5. Data classes and channels

`public < internal < partner_contact < personal < employee < confidential < special < professional_secret`

Classes attach to tools, views and collections / tag sets. App tables track
`effective_class = max(declared, observed)`. Unknown class is treated as the highest.

| Channel | Policy (preset `midsize`) |
|---|---|
| LLM | `special`, `professional_secret` → `local` only; `internal`..`confidential` → `local` or `eu` (with processor agreement); `third_country` only for `public` |
| Export | Up to `personal` allowed (each format is its own scope, platform exporter only); `employee`, `confidential` only aggregated; `special`, `professional_secret` denied |
| Egress (webhook, mail, web search) | Allowlisted targets only, up to class `personal` |
| Builder clients (external) | ≤ `internal` (demo data, schemas, fixtures) |

### Information-flow labels (ADR-0020)

Each result carries a label: the class of what was returned (after server-side
field masking against the reader's clearance) and the reader groups of its
source. The label of the calling *frame* (one app iframe, or the person x
release when the shell sends no frame) only rises and is checked at every
sink:

| Sink | Check |
|---|---|
| Store | Rows are written with the frame label; readers see a row only with clearance ≥ its class and one group of each reader clause; updates raise a row's label |
| LLM | The frame label is the prompt's class; only a backend approved for it is used |
| Export | Export scope, class rule of the preset on the file's label, watermark (pseudonym, time, decision id) |
| Egress | Scope, preset ceiling, allowlisted target, target ceiling and audience groups |

Denials keep their error code, add `reason_codes` and a `decision_id`, raise a
security event and land in the pseudonymous decision log
(`GET /gw/v1/admin/decisions`, simulator at `POST /gw/v1/admin/simulate`).
Daily row budgets per person and app stop bulk reads; a spike raises
`anomaly.volume` and can freeze the app automatically.

### Channels and step-up (ADR-0021)

CLI and builder use device sign-in tokens (`ty_channel` `cli` / `builder`,
class ceiling `internal`). The gateway lets them reach a closed allowlist of
control-plane routes only: they can never publish, roll back, approve or read
production data. In the browser, publishing and approving need a sign-in
younger than 15 minutes (`step_up_required`).

## Logging classes

| Class | Content | Identity | Retention | Integrity |
|---|---|---|---|---|
| Governance trail | Create, update, fork, scope change, review, publish, visibility, owner change, kill, freeze, archive, policy change, schema drift | Pseudonym; mapping encrypted with separate key | Long (per agreement, typically ≥ 6 years for audit) | Hash chain per tenant; daily anchor to SIEM |
| Access log | App, release, scope, decision, reason code, result size, latency, argument hash. **No payloads, no arguments.** | `HMAC-SHA256(k_pseudo, tenant|sub)` | 90 days detailed, then aggregated | Append-only |
| Security events | Deny bursts, kill switch, anomaly thresholds | Pseudonym, re-identifiable via break-glass | Per framework agreement | Forwarded to SIEM |

Reads are aggregated per app/tool/minute; writes, denies, egress and LLM-with-data are logged per
call. Owners see usage only from k ≥ 5 users. papaia Studio sends no telemetry to anyone.

In release 0.1 the gateway emits the access log and keeps no copy: the 90-day detailed
retention and later aggregation are configured in the operator's SIEM, and break-glass
re-identification covers governance-trail actors only (ADR-0019).

Exports: syslog (RFC 5424), JSON lines, OpenTelemetry logs.

## 6. Break-glass

| Step | Rule |
|---|---|
| Who | Role `iso_breakglass` (never combined with platform admin in preset `codetermined`) |
| When | Security incident or legal obligation |
| How | Justification text and incident reference required; scope limited to named pseudonyms and time window |
| Notification | DPO and works council automatically, immediately |
| Review | DPO and works council review within 72 h |
| Evidence | The re-identification itself is a trail event; access to logs is logged |

The kill switch is the other emergency tool: it requires the `killswitch` role, no four eyes to
trigger (speed matters), but it must be confirmed within 48 h, by a second person while the
platform four-eyes setting is on; unconfirmed kills are escalated. See [lifecycle.md](../governance/lifecycle.md#kill-switch) and
[incident-response.md](../operations/incident-response.md).

## 7. Administrative roles

Administrative powers are split so that no single role can both act and hide the action:

| Role | Can | Cannot |
|---|---|---|
| `platform_admin` | Configure platform, connectors, presets (by proposal and approval, see [four-eyes.md](../governance/four-eyes.md)) | Read business data, re-identify logs |
| `connector_admin` | Register connectors, views, pin tools | Approve apps beyond their reviewer level |
| `killswitch` | Trigger and lift kill switches | Change policy |
| `privacy_coordinator` | Subject search and erasure with request reference, approval before export | Re-identify access logs |
| `iso_breakglass` | Re-identify pseudonyms with justification | Silence notifications |
| `helpdesk` | Diagnostics view (status, codes, owner availability) | See business data or personal logs |
| `works_council_reader`, `dpo_reader`, `auditor` | Read registry, approvals, aggregated usage, trail | Change anything |

## 8. Supply chain

Mirrored dependencies, vendoring at build time, no CDN at runtime, SBOM (CycloneDX) per bundle and
per image, signed images, pinned CI actions, dependency and licence scanning. See
[cra-and-product-liability.md](../compliance/cra-and-product-liability.md).
