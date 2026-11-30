# Connector conformance

> Status: Draft 1. Applies to MCP connectors registered with `auth_mode: gateway_sts`.
> The bundled demo connector (`services/demo-connector`) is the reference implementation; its
> test suite doubles as a conformance test template.

papaia Studio never lets app code reach a connector directly. The gateway evaluates every call
([spec §5.3](../architecture/spec.md)) and then forwards it with a short-lived STS token
([spec §4](../architecture/spec.md), [ADR-0002](../adr/0002-gateway-as-token-service.md)). The
connector is the second line of defence: it must refuse anything the token does not cover, so that
a compromised or misconfigured gateway route, a replayed token or a direct network call cannot
read data. This page lists what a connector must do to be registered without a red flag in the
inventory.

The key words MUST, SHOULD and MAY are used as in RFC 2119.

## 1. Transport

- MUST speak MCP over **Streamable HTTP**.
- SHOULD run stateless (`stateless_http` / JSON responses). The gateway sends one self-contained
  request per call with a fresh token; server-side sessions add state without adding security.
- MUST NOT be reachable from browsers or app bundles. Network policy allows ingress from the
  gateway only (spec §13).
- SHOULD enable DNS-rebinding protection with an explicit list of accepted `Host` values.

## 2. Token validation

Every HTTP request carries `Authorization: Bearer <STS JWT>`. The connector MUST validate, in this
order, and answer `401` (with `WWW-Authenticate`) when any check fails:

| # | Check | Why |
|---|---|---|
| 1 | Signature with a key from the gateway JWKS selected by `kid`; algorithm **ES256 only**. Ignore the token's `alg` beyond requiring `ES256`; never accept `none` or HMAC. Ignore JWKS entries that are not P-256 signing keys. | Forged tokens, algorithm confusion |
| 2 | `iss` equals the configured gateway issuer. | Tokens from other issuers |
| 3 | `aud` equals **this connector's audience**, as a single value (a one-element array is accepted). Multi-audience tokens are rejected. | Replay at another connector ([threat model §4.6](../security/threat-model.md)) |
| 4 | `exp`, `iat`, `sub` present; not expired (leeway ≤ 10 s); `exp - iat ≤ 300 s`. | Long-lived tokens |
| 4b | Header `typ` is `JWT`, and the token has no `ty_tok` claim. | The gateway signs its app context assertions (`typ: papaia-studio-context+jwt`) with the same key and issuer; an assertion seen in a header or a log must never pass as a bearer token |

Discovery requests (`initialize`, `tools/list`) need checks 1 to 4 only: the gateway lists tools
when it pins schemas, and that request is not made on behalf of an app.

Every **tool call** additionally requires:

| # | Check | Failure |
|---|---|---|
| 5a | `ty_app` and `ty_ver` are non-empty strings. | Tool error `denied: token is not bound to an app release` |
| 5b | `act.sub == "app:<ty_app>@<ty_ver>"`. | Tool error `denied: actor does not match the app release` |
| 5c | `ty_scope` (space separated) contains the **exact** canonical scope of the tool, see §3. | Tool error `denied: scope not granted` |

JWKS handling:

- Cache keys; refresh after at most 5 minutes and on an unknown `kid`, but **at most once per
  10 seconds** for unknown key ids, so random `kid` values cannot turn the connector into a request
  amplifier against the gateway.
- During rotation the gateway publishes two keys. Keep previously fetched keys when a refresh
  fails; never fall back to "accept".

Never log tokens, never forward the STS token to another service, and never copy roles or groups
from the token into downstream calls. The token proves the call was authorised; it is not a
credential for anything else.

## 3. Scope granularity

- One scope per tool and access mode: `tool:<connector>/<tool>:<access>` with
  `access ∈ {read, write, delete}` (spec §5.2, `papaia_studio_core.scopes`).
- Matching is **exact string equality** on the canonical form. No wildcards, no prefixes, no
  implication (`write` does not imply `read`).
- A tool MUST NOT mix access modes. A tool that can read and write is two tools.
- A tool SHOULD return data of one data class. If a tool can return several classes (for example a
  document store with tag sets of different sensitivity), either split it per class or declare the
  highest class it can ever return. The catalog treats an unknown class as the highest
  (`professional_secret`).

## 4. Tool metadata (`_meta`)

Tools declare their governance facts in the MCP `_meta` object of the tool definition, under the
`papaia-studio/` prefix. The control plane uses them to pre-fill the connector catalog; an
administrator confirms them, and **the catalog, not the connector, is authoritative**. The gateway
enforces the catalog values. Declaring a lower class than the data warrants is a conformance
failure, not a way to lower the review tier.

| Key | Type | Required | Meaning |
|---|---|---|---|
| `papaia-studio/data_class` | string | MUST | Highest data class the tool can return or write: `public`, `internal`, `partner_contact`, `personal`, `employee`, `confidential`, `special`, `professional_secret` |
| `papaia-studio/access` | string | MUST | `read`, `write` or `delete` |
| `papaia-studio/scope` | string | SHOULD | Canonical scope for the default connector id (informational; the gateway computes the scope from the registered connector id) |
| `papaia-studio/granularity` | string | MUST for classes ≥ `personal` | `row` (individual records) or `aggregate` |
| `papaia-studio/k_min` | integer ≥ 5 | MUST with `aggregate` | Minimum number of distinct individuals behind every returned group |
| `papaia-studio/untrusted_content` | boolean | MUST when true | Results contain free text from third parties (documents, mails, tickets) that may carry prompt-injection payloads |
| `papaia-studio/deprecated` | object | when deprecated | See §8 |

Example from the demo connector:

```json
{
  "name": "employee_absence_stats",
  "annotations": { "readOnlyHint": true, "destructiveHint": false, "openWorldHint": false },
  "_meta": {
    "papaia-studio/data_class": "employee",
    "papaia-studio/access": "read",
    "papaia-studio/scope": "tool:demo/employee_absence_stats:read",
    "papaia-studio/granularity": "aggregate",
    "papaia-studio/untrusted_content": false,
    "papaia-studio/k_min": 5
  }
}
```

The standard MCP annotations MUST be consistent with `papaia-studio/access`: `readOnlyHint: true`
exactly for `read`, `destructiveHint: true` for `delete`. Annotations are hints for clients;
the `_meta` values and the catalog are what governance uses.

## 5. Inputs and outputs

- Every tool MUST publish an `inputSchema` with bounds: maximum string lengths, numeric ranges,
  patterns for identifiers and closed enumerations wherever the domain is closed. Closed sets
  keep calls constrainable by the gateway's argument constraints
  ([ADR-0009](../adr/0009-argument-constraints-closed-operator-set.md)).
- Every tool MUST publish an `outputSchema` and return `structuredContent` that validates against
  it. A text block mirroring the structured content is allowed. Apps consume structured data;
  the gateway pins both schemas per release and treats any change as drift (spec §9).
- Output schemas SHOULD be closed (`additionalProperties: false`) so that new fields are a
  deliberate, reviewable change.
- Tools returning third-party text MUST set `papaia-studio/untrusted_content` and SHOULD also mark the
  record (the demo connector returns `"untrusted": true` in document details).

## 6. Pagination

- List and search tools MUST paginate with an opaque `page_token` input (optional) and a `limit` input
  (1 to 100, default 20) and return `items` plus `next_page_token` (`null` on the last page).
- Page tokens MUST be opaque, bounded in length, and bound to the query they were issued for; a page token
  reused with different filters is an error (`invalid_argument`), not a silent restart.
- Order MUST be stable across pages. Offset or page-number parameters MUST NOT be exposed: they
  invite unbounded scans and are not stable under concurrent writes.

## 7. Behaviour

- **Aggregation**: tools with `granularity: aggregate` enforce `k_min` server-side, counting
  distinct individuals that contribute to a group, and report how many groups were withheld.
  Filters MUST NOT allow narrowing a group below `k_min`. `k_min` can be raised by configuration,
  never lowered below 5.
- **Writes**: write tools SHOULD accept an idempotency key (`client_reference`) scoped to the
  calling user, so that a retried call does not create duplicates.
- **Errors**: tool errors carry stable codes (`denied: …`, `not_found`, `invalid_argument: …`)
  and MUST NOT reveal names or ids of resources the caller cannot see, stack traces, or token
  contents.
- **Logging**: no payloads, arguments or results in logs (spec §7). The gateway's access log is the
  record of data access.
- **No egress**: connectors MUST NOT render or fetch URLs found in data on behalf of the caller.

## 8. Versioning and deprecation

Because the gateway pins tool schemas per release, any change to a tool's name, description,
input schema or output schema makes existing releases fail with `schema_drift` until an
administrator re-pins and, for capability-relevant changes, a reviewer approves. Therefore:

1. Never change an existing tool incompatibly. Introduce a new tool (for example
   `search_documents_v2`) and deprecate the old one.
2. Announce deprecation in the old tool's `_meta`:
   ```json
   "papaia-studio/deprecated": { "since": "2026-11-01", "sunset": "2027-02-01", "replacement": "search_documents_v2" }
   ```
   The control plane shows affected apps and owners in the inventory.
3. Keep a deprecated tool working for **at least 90 days** after `since`; remove it only after
   `sunset`.
4. Raising a tool's data class, adding a write path or widening its output is a new capability:
   ship it as a new tool so that it goes through review, never as an in-place change.
5. Version the connector itself (MCP `serverInfo.version`, semantic versioning). Patch and minor
   versions MUST NOT change existing tool schemas.

## 9. Conformance checklist

A connector is conformant when its test suite demonstrates:

- [ ] `401` without a token, with a wrong audience, a multi-audience token, a wrong issuer, an
      expired token, a lifetime above 300 s, an unknown key, `alg: none` and HMAC algorithms.
- [ ] `401` for a gateway context assertion presented as the bearer token (`typ`
      `papaia-studio-context+jwt`, or any token carrying `ty_tok`).
- [ ] `tools/list` works with a valid token that is not bound to an app.
- [ ] For **every** tool: denied without its scope, denied with the scope of another tool, another
      connector or another access mode, allowed with its exact scope.
- [ ] Tool calls denied without `ty_app`/`ty_ver` or with a mismatching `act.sub`.
- [ ] Every tool has `papaia-studio/data_class`, `papaia-studio/access`, an `outputSchema` and returns
      `structuredContent`.
- [ ] Pagination walks every record exactly once; a page token reused with other filters fails.
- [ ] Aggregating tools never return a group below `k_min`.

The corresponding tests of the reference implementation are in
`services/demo-connector/tests/test_http_auth.py`, `test_verifier.py` and `test_tools.py`.
