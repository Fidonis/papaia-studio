---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: threat model (TB8), security model §4
---

# App-host: kill list, HTML revalidation and validated CSP templates

## Context and problem statement

The app-host serves immutable bundles under `/a/<tenant>/<digest>/<path>` with long-lived caching
and the headers of [spec §3](../architecture/spec.md). Three details are not settled by the spec:

1. A kill switch (spec §6.5) is enforced in the gateway, but the bundle code stays downloadable
   from the app-host, and an `immutable` response is reused by the browser without asking the
   server again. How does a killed release stop *loading*?
2. The threat model (TB8) says the app-host has no egress, yet it needs the list of killed
   releases from the control plane.
3. The CSP is a "tenant-configurable template" in which only `connect-src 'none'` is pinned. A
   free-form template can re-open the network through other directives (`img-src https:`, a
   missing `default-src`, `report-uri`).

## Decision drivers

- A kill switch must stop new loads of a release within seconds, also from browser caches.
- Fail closed: an app-host that cannot tell whether a release is killed must not serve it.
- Minimal egress for the app-host.
- No configuration may weaken the exfiltration barriers of the bundle CSP.

## Considered options

For (1): A. `immutable` for every file; B. revalidate every file; **C. revalidate HTML entry
documents only, `immutable` for everything else, `Clear-Site-Data` on killed responses**.

For (2): A. no kill list in the app-host; **B. poll the control plane (internal endpoint) or read a
file written by the control plane**; C. push from the control plane.

For (3): A. copy the template and overwrite `connect-src`; **B. parse and validate the template
against an allowlist and force the barrier directives**.

## Decision outcome

**1C.** HTML documents are served with `Cache-Control: private, no-cache` and a strong `ETag`; a
reload costs one conditional request answered with `304`. Static assets keep
`private, max-age=31536000, immutable` (the path contains the digest, so their bytes never change;
`private` keeps internal app code out of shared caches). A killed release answers every path with
`404`, `Cache-Control: no-store` and `Clear-Site-Data: "cache", "storage"`, which purges cached
assets of the user-content origin when the entry document is requested again.

**2B.** The control plane resolves kill switches at the levels that affect bundles (tenant, app,
release, owner) into tenant ids and release digests. The app-host obtains that list from one of
two sources, chosen by configuration:

- HTTP: `GET /internal/v1/killswitch/version` (`{"version": <int>}`) every
  `PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL` seconds (default 1, as the gateway), and on a version
  change `GET /internal/v1/killswitch/releases`. Authentication as for all internal endpoints
  (shared secret as `Authorization: Bearer`, or mTLS). Egress is limited to this one internal
  endpoint by network policy.
- File: the same JSON document in a file on a shared read-only volume
  (`PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE`), for deployments that keep the app-host free of any egress.

Document shape (unknown keys are rejected):

```json
{ "version": 42, "tenants": ["t-closed"], "releases": [{ "tenant": "acme", "digest": "<64 hex>" }] }
```

Until the first list is loaded and whenever the last successful refresh is older than
`PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS` (default 30 s), bundle requests get `503` and
`/readyz` fails. A lower version than the current one is ignored (stale replica).

**3B.** Templates are parsed. Only fetch and navigation directives are allowed; reporting
directives are rejected because a report is an outbound request. Sources are limited to `'self'`,
`'none'`, `data:` and `blob:`, plus `'unsafe-inline'` in style directives. `default-src 'none'`
and `connect-src 'none'` are forced and `frame-ancestors` is always the configured shell origin.
Overrides are logged at start-up; invalid templates stop the process. SVG files get a fixed policy
without scripts and with `sandbox`.

### Consequences

- Good, because a kill takes effect for new loads within the poll interval, including cached
  bundles, and an unreachable control plane cannot lead to serving killed code.
- Good, because no template can add hosts, schemes, nonces, `'unsafe-eval'` or report endpoints.
- Bad, because the app-host becomes unavailable (503) when the kill list cannot be refreshed for
  longer than the staleness bound. Operators trade availability against kill latency through
  `PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS`.
- Bad, because HTML documents cost one conditional request per load.
- Neutral, because the control plane must provide `/internal/v1/killswitch/releases` (or write the
  file); this is part of the internal API (spec §8 `internal/v1/*`).
- Neutral, because `Clear-Site-Data` is honoured only in secure contexts; the user-content origin
  is served over HTTPS in every supported deployment.

### Confirmation

`services/app-host/tests` assert the exact header set, the revalidation and immutable policies,
`Clear-Site-Data` on killed releases, `503` without a fresh list, and the rejection of loosening
templates.

## More information

Revisit when the S3 bundle store is added (the kill list is independent of the store) or when
ADR-0010 changes the iframe sandbox.
