---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3; ADR-0003; cross-browser sandbox tests (tests/e2e)
informed: app-host and console maintainers
---

# App-host sends `Access-Control-Allow-Origin: *` on bundle files

## Context and problem statement

App documents run in an iframe without `allow-same-origin`, so their origin is
opaque (`null`). Browsers fetch ES module scripts (`<script type="module">`
and every `import`) in CORS mode. A request from an opaque origin to the
app-host is therefore cross-origin, and without an
`Access-Control-Allow-Origin` header Chromium, Firefox and WebKit all refuse
to execute the module. The header set of spec §3 has no such header, so no
app using ES modules (including every template and the `@papaia-studio/sdk` client)
can start. The cross-browser harness in `tests/e2e` showed this in all three
engines.

## Decision drivers

- Apps and the SDK are ES modules (spec §11 vendors an ESM build).
- The header must not widen what an app can do or what a third party can read.
- Behaviour must be identical in Chromium, Firefox and WebKit.

## Considered options

1. `Access-Control-Allow-Origin: *` on every bundle response
2. `Access-Control-Allow-Origin: null` (only opaque origins)
3. Classic scripts only (no ES modules) for apps and the SDK

## Decision outcome

Proposed option: **1**. Bundle files are static, carry no credentials and are
served under content-addressed paths; anyone who knows a URL can already fetch
it without CORS, so `*` exposes nothing new. `*` never applies to credentialed
requests, and the app-host sets no cookies. Option 2 grants the same access to
every sandboxed document anywhere (all opaque origins serialise to `null`)
while looking more restrictive than it is. Option 3 would forbid the module
system the SDK and the templates are built on.

Changes required if accepted:

- spec §3 header list gains `Access-Control-Allow-Origin: *` for bundle files
  (not for the shell or the gateway);
- `services/app-host` adds the header to bundle responses;
- `papaia-studio dev` serves the same header.

### Consequences

- Good, because ES module apps run in every engine without weakening the sandbox.
- Neutral, because `connect-src 'none'` still prevents apps from reading
  anything themselves; the header only lets the browser execute modules the
  document already references.
- Bad, because one more header must stay in sync between app-host, the dev
  runner and the e2e harness.

### Confirmation

`tests/e2e/harness/config.ts` (`APP_HEADERS`) emulates the app-host with this
header; every harness suite loads the SDK as an ES module in Chromium,
Firefox and WebKit. `sandbox.spec.ts` asserts the full header set.

## More information

Fetch standard, "main fetch" CORS check for `script-like` module destinations;
HTML standard, "fetch a single module script" (mode `cors`).
