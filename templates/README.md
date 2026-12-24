# papaia Studio templates

Starter apps for papaia Studio (spec §11). Each directory is a complete, publishable
app bundle: copy it with `papaia-studio init --template <name>`, change it, and
publish it through the normal review.

| Template | What it shows | Permissions | Tier as shipped |
|---|---|---|---|
| [form-approval](form-approval/) | Form → app store → approve/reject with compare-and-set, CSV export | `store`, `export` | H (personal columns) |
| [kpi-dashboard](kpi-dashboard/) | Aggregating data view, key figures, accessible SVG chart with table alternative | `view`, `export` | G with an internal view |
| [calculator](calculator/) | Exact decimal arithmetic, locale input, target-value table `tests/expectations.csv` | none | G |
| [document-search](document-search/) | Connector tools (`paperless`), untrusted-result handling, deep links | `tool` (read) | G with internal tools |
| [checklist](checklist/) | App store CRUD with optimistic updates | `store` | G (T when shared) |
| [summary-assistant](summary-assistant/) | Streaming LLM call, reviewed system prompt, cancel | `llm` | G, prompt reviewed at T |
| [form-capture](form-capture/) | Inspection form with a photo per check point (taken by the shell), typed signature, PDF record (0.2) | `store`, `media`, `export` | H (personal column) |
| [datev-deadlines](datev-deadlines/) | File-backed view over a DATEV export, "data as of" and stale warning, view parameter bound to the person (0.2) | `view` | H with a confidential view, K with `professional_secret` |
| [shift-checklist](shift-checklist/) | Shift handover for kiosk terminals and offline phones, no names, form clears after each handover (0.2) | `store`, `offline` | G (T when shared) |
| [christmas-bingo](christmas-bingo/) | Two roles in one app (host on the projector, players on phones), shared state polled from four app store tables, fair draws with `crypto.getRandomValues`, game rules unit tested in `bingo.js`, nicknames only, 30-day retention | `store` | G (T when shared) |
| [block-app](block-app/) | Defect report built from blocks (`app.screens.json`) instead of code, rendered by the vetted block runtime; permissions derived from the screens (0.2) | `store`, `media` | G |

Next to the templates:

| Directory | What it holds |
|---|---|
| [management-dashboard](management-dashboard/) | Block app: key figures with comparison and target, trends, filters and drill-down, states of overdue invoices | `tool` (read) | G with internal tools |
| [wall-display](wall-display/) | Block app that only shows: large figures for a screen, two pages in turn, refresh every five minutes | `tool` (read) | G with internal tools |
| [voice-app](voice-app/) | Block app operated by voice or typed commands, with dictated notes | `tool` (read), `store`, `media` | G with internal tools |
| [prompt-pack](prompt-pack/) | Build rules and a short system prompt for chat assistants (German and English), plus two example apps that pass the checks |
| [vendor-libs](vendor-libs/) | Vetted third-party libraries (Chart.js, uPlot, Preact, htm, Pico CSS), unmodified and pinned by SHA-384, with the sandbox probe used by `tests/e2e/vetted-libs.spec.ts` |

Every template starts with `visibility.reach: private`. Widening the audience
is a deliberate change that the check pipeline and the reviewer see.

## Rules every template follows

- **Only `@papaia-studio/sdk`.** No `fetch`, no storage, no external URLs, no CDN.
  The sandbox would block them anyway (spec §3); the templates do not even
  try, so they run unchanged in every engine.
- **German and English.** In hand-written templates all text comes from the `MESSAGES` catalog in
  `app.js` (plus common texts in `i18n.js`). The language follows
  `studio.user.me().locale`; numbers and dates use the full locale.
- **WCAG 2.1 AA.** Native controls with labels, visible focus, live regions
  for status (`role="status"`) and errors (`role="alert"`), no information by
  colour alone, 44 px buttons and fields, reflow at 320 px without horizontal
  scrolling, light and dark mode.
  The e2e suite runs axe against every template in Chromium, Firefox, WebKit
  and two mobile viewports.
- **Untrusted data stays text.** Dynamic markup is built with `textContent`
  (`h()` in `ui.js`); no `innerHTML`.
- **Kill switch aware.** On the `killed` event or a `killed` error every
  control is disabled and a banner explains why (`lockAfterKill` in `ui.js`).
- **Synthetic fixtures only.** `fixtures/gateway.json` uses invented names,
  `example.com`-style domains and no real identifiers; the check pipeline scans
  fixtures for personal data.

## Layout of a template

```
<name>/
├── papaia-studio.yaml          manifest (validated against packages/core/.../manifest.v1.json)
├── index.html             entry document (spec.entry)
├── app.js                 behaviour, ES module
├── app.css                template-specific styles
├── base.css, i18n.js, ui.js   shared helpers (copies, see below)
├── fixtures/gateway.json  mock gateway answers for `papaia-studio dev` and the e2e harness
├── README.md
└── vendor/papaia-studio-sdk/   the SDK, vendored at build time (not committed)
```

### Vendored SDK path convention

Apps cannot load code from anywhere but their own bundle (`script-src 'self'`,
no network). The SDK therefore ships inside each bundle at the fixed path
**`vendor/papaia-studio-sdk/`**, and app code imports it as

```js
import { studio } from "./vendor/papaia-studio-sdk/index.js";
```

The directory holds the ES module build of the app client from
`packages/sdk/dist` (`*.js`), its type declarations (`*.d.ts`, for editors and
`tsc --checkJs`) and a `VERSION` file. The shell bridge and the mock gateway
are never vendored. Create or refresh it with:

```sh
npm run build -w @papaia-studio/sdk
node templates/scripts/vendor-sdk.mjs                 # all templates
node templates/scripts/vendor-sdk.mjs path/to/my-app  # any app directory
```

The copies are ignored by git (`templates/.gitignore`); `packages/sdk` is the
source of truth. Because the bundle contains `vendor/` without a lockfile, the
check pipeline reports `dependency.no_lockfile` as a warning; it is not
blocking.

### Shared helpers

`base.css`, `i18n.js` and `ui.js` are identical in every template, because a
template must be self-contained when copied. The canonical copies live in
`scripts/shared/`; `node templates/scripts/sync-shared.mjs` writes them into
every template and `--check` fails on drift (also enforced by the e2e unit
tests).
Block apps (a template with `app.screens.json`) have no hand-written code and
are skipped. Their texts are part of `app.screens.json`; `management-dashboard`,
`wall-display` and `voice-app` carry the English version as `app.screens.en.json`.

### Block runtime

A block app carries the block runtime from `packages/blocks` next to the SDK.
`node templates/scripts/vendor-blocks.mjs [app-dir ...]` copies it to
`vendor/papaia-studio-blocks/`, copies the vetted Preact, htm and Chart.js
files from `vendor-libs/` to `vendor/<name>@<version>/`, and writes
`app.screens.js` from `app.screens.json` (an app frame cannot fetch the JSON
file). Build the runtime first: `npm run build -w @papaia-studio/blocks`.
`npm run vendor`, `typecheck` and `check` of this package do both.

### Fixtures

`fixtures/gateway.json` uses the fixture format of `@papaia-studio/sdk/mock`
(see [packages/sdk/README.md](../packages/sdk/README.md)): `user`, `app`,
`data` (`"<connector>/<tool>"`), `views`, `llm`, `store` and `scopes`. Every
template lists its manifest scopes under `scopes`, so the mock rejects
undeclared calls exactly like the gateway's rule 2.

### Expectation tables

A calculator-style app declares target-value tables under
`spec.tests.expectations`. The format used by the calculator template is
described in [calculator/README.md](calculator/README.md#expectation-table-format).

## Checks

```sh
# Platform check pipeline (papaia_studio_core.checks): zero blocking findings,
# with and without the reference catalog
npm run check -w @papaia-studio/templates

# Types (tsc --checkJs, strict) and shared-copy drift
npm run typecheck -w @papaia-studio/templates

# Lint
npx eslint templates

# Behaviour, accessibility and the expectation table, in all browsers
npm run e2e -w @papaia-studio/e2e -- templates
```

`scripts/check_templates.py` checks each template, and the two prompt-pack
examples, twice: without a catalog
(every connector tool and view counts as the highest data class, the worst
case) and with the reference catalog the templates are written against
(`paperless` and `demo` tools and the `invoice-kpis` view at class `internal`, the
file-backed `datev-deadlines` view at class `confidential`, a local `default`
model).

Templates written for release 0.2 (`form-capture`, `shift-checklist`) use
features that older platforms lack (`studio.media`, the offline queue). They
detect that at run time and degrade with a plain message instead of failing.

## Licence

MIT. Copyright Fidonis GmbH and contributors.
