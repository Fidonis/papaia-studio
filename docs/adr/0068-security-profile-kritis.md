---
status: proposed
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: papaia core maintainers (the platform-wide security profile)
informed: operators of the add-on and of the Helm chart
---

# Security profile `kritis`

## Context and problem statement

Operators of critical infrastructure run the suite with the platform-wide switch
`PAPAIA_SECURITY_PROFILE=kritis`. papaia Studio has many settings that are reasonable for a
development stack or a small office but weaken a hardened installation: plain-HTTP links between
services, a shared secret instead of a client certificate, optional database TLS, a syslog target
without TLS. Each of them is documented, but nothing stops one from being left on by mistake.

## Decision drivers

* A weakening setting must stop the start, not be logged and ignored.
* One switch for the whole suite; a module may be stricter than the platform, never weaker.
* All findings at once, so an operator fixes them in one round.
* `standard` changes nothing for existing installations.

## Decision outcome

Every service reads `PAPAIA_STUDIO_SECURITY_PROFILE` (control plane:
`PAPAIA_STUDIO_CP_SECURITY_PROFILE`), falling back to `PAPAIA_SECURITY_PROFILE`, default
`standard`. Values are `standard` and `kritis`; any other value stops the start in every profile,
so a typing error never falls back to `standard`. `standard` under a `kritis` platform stops the
start. The Compose files hand the platform value through; the Helm chart sets
`global.securityProfile`.

Under `kritis` each service collects every refused setting and refuses the start with one error
that names them all (`papaia_studio_core.security_profile.enforce`). The rules live next to each
service in `hardening.py`.

### Refused at start

| Service | Setting | Refused value |
|---|---|---|
| gateway | `PAPAIA_STUDIO_PUBLIC_URL`, `_OIDC_ISSUER`, `_CONTROL_PLANE_URL`, `_OTEL_EXPORTER_OTLP_ENDPOINT`, `_BUILDER_LLM_URL`, `_KNOWLEDGE_MAP_URL`, `_POWERBI_BASE_URL`, `_GRAPH_BASE_URL`, `_FLOW_URL`, `_DATA_URL` | not `https` |
| gateway | `PAPAIA_STUDIO_SYSLOG_TARGET` | `udp://`, `tcp://` (only `tcp+tls://`) |
| gateway | `PAPAIA_STUDIO_INTERNAL_MTLS_CERT` | missing (shared secret towards the control plane) |
| gateway | `PAPAIA_STUDIO_DATABASE_URL` | missing (in-memory development mode), without `sslmode=verify-full` (ADR-0073) |
| gateway | `PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT` | missing while `PAPAIA_STUDIO_INTERNAL_LISTENER_PORT` is set (ADR-0073) |
| gateway | `PAPAIA_STUDIO_REDIS_URL` | not `rediss://` |
| gateway | `PAPAIA_STUDIO_IFC_REQUIRE_FRAMES` | `false` |
| gateway | `PAPAIA_STUDIO_LLM_TLS_MIN_VERSION` | `1.2` |
| control plane | `PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE` | `secret` (only `mtls` or `mtls_header`) |
| control plane | `PAPAIA_STUDIO_CP_DATABASE_STATEMENT_TIMEOUT_MS` | `0` |
| control plane | `PAPAIA_STUDIO_CP_DATABASE_URL` | without `ssl=verify-full` (or `sslmode=verify-full`) (ADR-0073) |
| control plane | `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL`, `_APP_HOST_URL`, `_CONSOLE_URL`, `_SIEM_URL` | not `https` |
| app-host | `PAPAIA_STUDIO_CONTROL_PLANE_URL` | not `https`; without `PAPAIA_STUDIO_INTERNAL_MTLS_CERT` |
| app-host | `PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA` | `true` |
| app-host | `PAPAIA_STUDIO_CSP_TEMPLATE`, per-tenant templates | without `require-trusted-types-for 'script'` |
| builder-mcp | `PAPAIA_STUDIO_PUBLIC_URL`, `_BUILDER_RESOURCE_URL`, `_API_URL` | not `https` (`http` is otherwise accepted for localhost) |

### TLS towards the language models

The gateway calls the model backends of the catalog and the builder model through its own HTTP
client. It verifies them against `PAPAIA_STUDIO_LLM_TLS_CA_FILE` (else the system CAs), presents
`PAPAIA_STUDIO_LLM_TLS_CLIENT_CERT`/`_CLIENT_KEY` when set, and requires at least
`PAPAIA_STUDIO_LLM_TLS_MIN_VERSION` (`1.2`). Under `kritis` the lowest version is TLS 1.3, an
explicit `1.2` is a finding, and catalog backends without `https` are refused (below). The same
client TLS rules (`papaia_studio_core.tlsclient`) serve the SIEM sinks.

### SIEM links and the trail export

The gateway's security events and access records go to the SIEM over syslog with TLS
(`tcp+tls://`) or OTLP over `https`; both use `PAPAIA_STUDIO_SIEM_TLS_CA_FILE` and the client
certificate `PAPAIA_STUDIO_SIEM_TLS_CLIENT_CERT`/`_CLIENT_KEY`. Under `kritis` plain `udp://`,
`tcp://` and `http://` are refused at start and the lowest version is TLS 1.3.

The control plane exports the hash-chained governance trail to `PAPAIA_STUDIO_CP_SIEM_URL`
(`https`, mTLS through `PAPAIA_STUDIO_CP_SIEM_TLS_*`) **at least once**: per tenant it stores the
sequence number of the last event the SIEM acknowledged (`trail_export_positions`) and sends the
events after it in chain order, in batches, as a scheduler job. The position moves in the same
transaction as the acknowledgement; a failed batch is sent again on the next tick, so the receiver
deduplicates by `(tenant, seq)` and can check the chain by `prev_hash`/`hash`. Events carry what
the trail stores, pseudonyms and no names. The control plane's `/metrics` exposes
`papaia_studio_trail_export_backlog_events` (events not yet acknowledged, all tenants),
`papaia_studio_trail_export_events_total`, `_failures_total` and
`_last_success_timestamp_seconds`; an alert on a growing backlog belongs in the operator's rules.

### Refused in the catalog (control plane, at submit and from the seed)

| Entry | Refused |
|---|---|
| Connector | `auth_mode: legacy_passthrough`; `context_assertion: off`; a `url` that is not `https` |
| Data source | a `base_url` that is not `https` |
| Model alias | a backend `base_url` that is not `https` |

The answer is `422` with the code `security_profile_kritis` and the refused fields. Entries that
exist already are not changed; an operator lists them before switching the profile.

### Looked at, not refused

* Closed by [ADR-0073](0073-internal-tls-from-the-suite-pki.md): the internal certificates come
  from the suite PKI (`PAPAIA_PKI_DIR`); with it the add-on speaks TLS between all its services and
  to PostgreSQL, so a database URL without `verify-full` is now refused.
* Settings whose weak value is already refused in every profile (CSP `'unsafe-eval'`, bundle
  limits, token lifetimes with fixed ceilings) need no profile rule.
* The console serves static files and has no setting to refuse.

### Consequences

* Good, because a hardened installation cannot run with a forgotten development setting, and the
  error names every setting to change.
* Bad, because the bundled add-on starts under `kritis` only with the suite PKI
  (`PAPAIA_PKI_DIR`, ADR-0073). This is intended; the German admin guide lists the steps.
* Neutral, because `standard` behaves as before.

### Confirmation

`packages/core/tests/test_security_profile.py` (resolution and refusal), each service's
`test_security_profile.py` / `test_main.py` (all findings named, the start refused, a hardened
configuration passes) and the catalog tests for the `422`.
