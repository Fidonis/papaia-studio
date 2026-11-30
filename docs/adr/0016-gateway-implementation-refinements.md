---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Refinements made while implementing the gateway

## Context and problem statement

Implementing `services/gateway` ([spec §3, §4, §5.3, §7, §9](../architecture/spec.md)) required
decisions that the specification leaves open: how the gateway talks to the control plane, how tool
pins are computed, how confirmations and aggregate-only exports work without a protocol channel,
and which errors the shell sees. Where should these be recorded so that the control plane, the
console and the SDK can implement their side?

## Decision drivers

- Fail closed: anything unspecified must deny, not allow.
- The control plane is the only writer of policy; the gateway caches but never decides alone what
  is published or visible.
- Credentials of connectors, data sources and LLM backends must not travel through APIs or logs.
- One function per shared computation (pin hash, scope strings), used by every component.

## Considered options

1. Wait for the control plane and the console before fixing the contracts
2. Fix the contracts now, implement them in the gateway, and record them here

## Decision outcome

Chosen option: **2**.

### Internal control-plane contract

All calls go to `PAPAIA_STUDIO_CONTROL_PLANE_URL` with `Authorization: Bearer <PAPAIA_STUDIO_INTERNAL_SECRET>`
or with mTLS. Response bodies are closed JSON objects; unknown fields are a contract violation.

| Call | Result |
|---|---|
| `GET /internal/v1/killswitch/version` | `{version, policy_version}`; polled every second |
| `GET /internal/v1/killswitch` | `{version, switches: [{tenant, level, target}]}` |
| `GET /internal/v1/policy-bundle?tenant=` | preset, connectors, data sources, views, LLM models, budgets, egress targets |
| `GET /internal/v1/releases/resolve?tenant=&slug=&release=` | the release with manifest, approved scopes, author, tool pins, system prompts; `404`/`403` when unknown or not visible to the user named in `X-Papaia-Studio-Principal` |
| `POST /internal/v1/drift-reports` | best effort; a pinned tool whose live definition changed |

A change of `policy_version` empties the gateway's release and bundle caches at the next poll, so
policy changes take effect within the polling interval, like kill switches.

### Principal assertion

The gateway proxies `/api/v1/*` to the control plane and adds `X-Papaia-Studio-Principal`, an ES256
token from the gateway's own key ring (`aud=control-plane`, 60 s). Unlike downstream tokens it
carries **all** roles, including those on `PAPAIA_STUDIO_ROLE_DENYLIST`: the control plane is where
administrative roles are exercised. The role deny-list applies to every token that leaves towards
connectors.

### Secret references

The policy bundle names credentials as `env:PAPAIA_STUDIO_SECRET_<NAME>` or `file:<path>` below
`PAPAIA_STUDIO_SECRETS_DIR`. Other variables and paths cannot be referenced, so a tampered bundle cannot
make the gateway disclose its session key or arbitrary files.

### Tool pins

A pin is `sha256:` plus the hex digest of the canonical JSON (sorted keys, no spaces, UTF-8) of
`{name, description, inputSchema, outputSchema}` as listed by the MCP server. The control plane
computes pins with the same function when a release is approved. A missing pin counts as schema
drift.

### Decisions refused for lack of a protocol channel

- **Destructive tool calls** (`confirm_destructive` obligation) are refused with the new error
  code `confirmation_required` until protocol v1 gains a confirmation step rendered by the shell.
- **Exports of classes with `aggregate_only`** are refused: the exporter cannot prove that
  arbitrary rows are aggregates of at least k people. Such data is exported through aggregating
  views.

### Error codes and messages

In addition to the codes of the SDK protocol the gateway answers `csrf_failed` (403),
`confirmation_required` and `unavailable` (503, with `retry_after`). Gateway-specific messages use
keys `gateway.<code>` (English and German in the gateway); policy denials keep the core's
`policy.<reason>` keys. The core reasons `class_policy` and `llm_route_unavailable` map to the
protocol code `data_class`, `tenant_mismatch` maps to `not_found`.

### Further refinements

- **Stale kill-switch state fails closed.** Without a successful poll for
  `PAPAIA_STUDIO_KILLSWITCH_MAX_STALENESS` seconds every call is refused with `unavailable`.
- **Data context lives in the session row.** The highest data class an app instance has received
  is stored per session and release and drives LLM routing and export rules; a new session starts
  at the app's declared class.
- **App ids are lower case, digits and `-`.** The app's storage schema `app_<id>` replaces `-`
  with `_`; the restriction keeps that mapping injective. Store tables reserve the column `id`;
  decimals are returned as strings to keep precision.
- **LLM responses are not streamed** in this release; `stream: true` is answered in one piece.
- **Rate limits fall back to in-memory buckets** while Redis is unreachable (availability control,
  not an access decision).

### Consequences

- Good, because the gateway is complete and testable before the control plane implements its side.
- Good, because every fail-open gap found during implementation is closed and documented.
- Bad, because the control plane must follow a contract it did not design; changes need a joint
  update of both services and this ADR.
- Neutral, because destructive tools and aggregate-only exports stay unavailable until the
  protocol grows the missing channel.

### Confirmation

Gateway tests cover each rule: CSRF, spoofed app ids, undeclared scopes, author ceiling, kill-switch
propagation, STS claims, role deny-list, schema drift, k-minimum, LLM routing, formula escaping.

## More information

Deferred to later releases: egress delivery (0.3, the hook raises `NotImplementedError`), bearer
sessions for the CLI (device code), back-channel logout, LLM streaming.
