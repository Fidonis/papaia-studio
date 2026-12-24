# Developer guide

Build papaia Studio apps with your own editor, Git and tests. Apps are static web bundles (HTML, CSS,
JavaScript) that run in a sandboxed iframe without network access and use the SDK for everything
else.

## Mental model

```
your bundle (iframe, opaque origin, no network)
    │  @papaia-studio/sdk  ──postMessage──►  shell bridge  ──►  gateway  ──►  connectors / views / LLM / store
```

- `fetch`, `XMLHttpRequest`, `WebSocket`, cookies, `localStorage`, IndexedDB and service workers do
  not work — by design. Use the SDK.
- Everything the app may do is declared in `papaia-studio.yaml`. Undeclared calls fail with
  `undeclared`; declared but unapproved calls fail with `unapproved`.
- Bundles are immutable. Every push creates a draft; promotion creates a release bound to its
  digest.

## CLI

```bash
pipx install papaia-studio            # or: uv tool install papaia-studio
papaia-studio init --template kpi-dashboard my-dashboard
cd my-dashboard
papaia-studio dev                     # local shell + iframe with identical CSP, mock gateway
papaia-studio check                   # same pipeline as the server
papaia-studio login                   # device-code login against your papaia Studio instance
papaia-studio push                    # creates commits / a draft
papaia-studio versions                # list releases
papaia-studio rollback <release>      # code-only rollback (schema must be compatible)
```

`papaia-studio dev` serves your bundle with the production CSP and sandbox and answers SDK calls from
fixtures declared next to the manifest (record/replay against a staging instance follows in 0.2).
If it works in `papaia-studio dev`, it works in production.

## Manifest

`papaia-studio.yaml` (JSON Schema: `packages/core/src/papaia_studio_core/schema/manifest.v1.json`):

```yaml
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
  name: Purchase requests
  description: Collect and approve purchase requests
  team: purchasing
  purpose: Internal purchase approvals      # required from tier T
  retention_days: 365                       # required when the store holds personal data
  criticality: low                          # required from tier T
  report_relevant: false
spec:
  runtime: static
  entry: index.html
  sdk: "^1.0"
  visibility: { reach: team, groups: [purchasing] }
  permissions:
    - kind: view
      view: open-orders
      params: { region: { from_claim: department } }
    - kind: store
      tables: [requests]
    - kind: export
      formats: [xlsx, pdf]
  store:
    tables:
      - name: requests
        class: personal
        columns:
          - { name: title, type: text }
          - { name: amount, type: decimal }
          - { name: requester, type: principal, personal: true }
```

Keep permissions minimal: each one widens the review tier. Prefer a data view over a raw function,
and an aggregating view over row data.

## SDK

```ts
import { studio, ScopeMissingError, KilledError } from "@papaia-studio/sdk";

const me = await studio.user.me();                         // display name, locale
const orders = await studio.data.view("open-orders", { region: "north" });
const docs = await studio.data.call("paperless", "search_documents", { query: "invoice" });

await studio.store.insert("requests", { title: "Laptop", amount: 1200 });
const { rows } = await studio.store.query("requests", { where: { status: "open" } });

const answer = await studio.llm.chat({
  model: "default",
  messages: [{ role: "user", content: "Summarise these orders: ..." }],
});

await studio.export.create({ format: "xlsx", table: "requests" });
await studio.ui.copy("text");                               // clipboard via platform
```

### Figures and latest entries

`studio.store.query` returns at most 1000 rows per page. Do not load a table to add it up; ask for the
figures:

```ts
const [perMonth, open] = await studio.store.aggregate(
  "requests",
  [
    { column: "amount", groupBy: [{ column: "created", period: "month" }], limit: 12 },
    { where: { status: "open", amount: { gte: 100, lt: 1000 } } },
  ],
  { timeZone: "Europe/Berlin" },
);
perMonth.groups[0]; // { keys: ["2026-12-01"], rows: 41, n: 40, sum: "18250.00", min: "12.50", max: "990.00" }
open.total.rows;    // number of open requests in that range

const { rows, nextPageToken } = await studio.store.query("requests", { newestFirst: true, limit: 20 });
```

- `rows` counts entries, `n` those with a number. An average is `sum / n`; mind `n === 0`. Decimals are
  text, as in `query`.
- At most 8 queries per call, 2 groupings per query and 1000 groups. `total` covers every matching entry;
  `truncated` says that groups are missing.
- `column` needs type `integer` or `decimal`, `period` needs `date` or `datetime`. Weeks start on
  Monday; `timeZone` (default `UTC`) decides to which day a `datetime` belongs.
- The person gets figures over exactly the entries they may read: with `rows: own` over their own. Two
  people can therefore see different totals; say what a figure covers.
- `newestFirst` sorts by the order of entry and excludes `orderBy`. The time of entry is not
  available; add a `datetime` column when the app needs it. When entries are deleted while you page, an
  entry may come twice; tell them apart by `id`.
- A calculation that takes too long answers `unavailable`; use a narrower filter.

Name the column types under `columns` in the mock fixtures, so that a sum over text already fails in your
tests. Details: `packages/sdk/PROTOCOL.md`, section 4.11, and ADR-0096.

Errors are typed (`ScopeMissingError`, `QuotaError`, `RateLimitedError`, `KilledError`,
`ValidationError`, …). Show the platform's message key to users; do not invent your own wording
for denials.

Model output is untrusted: render it as text, never as HTML.

### Speech

```yaml
permissions:
  - { kind: media, capture: [speech], class: internal }
```

```ts
const { text } = await studio.media.listen({ language: "en", maxSeconds: 15 }); // 1 to 60 seconds
const { spoken } = await studio.ui.speak("12 open orders");                     // else { spoken: false }
```

The shell records in its own dialog; the app gets text, never audio. Handle two outcomes as normal:
the person closes the dialog (`MediaCancelledError`), and the installation has no speech recognition
(code `unsupported`, message key `error.speech_not_set_up`); offer typing in both. Speech and
photos are two separate `media` entries when their classes differ. The text raises the frame to the
class of the permission. `ui.speak` works only within 60 seconds after a successful `listen` in the
same frame and only with voices installed on the device. Test with `createMockSpeech` from the SDK
mock. Details: `packages/sdk/PROTOCOL.md`, section 4.10.

## Check pipeline

`papaia-studio check` and the server run: manifest lint (schema, over-broad scopes, missing purpose or
retention), capability diff, secret scan, forbidden patterns (`eval`, `new Function`, dynamic
`import()`, `document.domain`, external URLs, `window.open`, password inputs, service worker
registration, large base64 blobs), dependency allowlist against the mirror, licence compatibility,
SBOM, bundle size, accessibility (axe), personal data in fixtures. Findings of severity `block`
prevent promotion.

## Dependencies

Install packages only from the organisation's mirror; everything is vendored into the bundle at
build time. No CDN at runtime. The lockfile is part of the capability diff.

## Tests

- Unit and component tests with vitest against the SDK mock (`@papaia-studio/sdk/mock`).
- Calculator apps: `spec.tests.expectations` points to CSV tables with inputs and expected outputs;
  they run on every push.
- From 0.2, test results are shown in review (DX-04).

## Fixtures

Fixtures and expectation tables must contain **synthetic data only** (VER-09). The pipeline rejects
patterns that look like real personal data, because repositories are immutable and cannot be
erased selectively.

## Builder MCP server

Chat clients that speak MCP can use the builder MCP server (`list_templates`, `create_draft`,
`read_file`, `apply_patch`, `get_manifest_schema`, `run_check`, `request_publish`).
`request_publish` returns a console link; publishing is always a human click there. External
clients only receive demo data, schemas and fixtures up to class `internal`
([ADR-0008](../adr/0008-builder-clients-data-ceiling.md)).

## Specifications

The manifest schema and the SDK protocol are public, versioned specifications (DX-05):
`packages/core/src/papaia_studio_core/schema/` and `packages/sdk/PROTOCOL.md`.
