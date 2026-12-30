# Build rules for papaia Studio apps

You are writing an internal app that runs inside papaia Studio. The platform runs every app as a
static web bundle (HTML, CSS, JavaScript) in a sandboxed frame **without network access**. All
data, storage, exports and messages go through the platform SDK, which checks the signed-in
person's rights on every call. Code that ignores these rules is blocked by the checks or fails at
run time.

## Often no code is needed

A block app describes its screens in `app.screens.json`, and the platform renders them: key figures
with target and comparison, charts, filters, status lists, tables, forms, requests with approval that
start a papaia Flow process (`workflow`) and show their state (`requests`), displays for a screen on
the wall (`display`) and commands by voice or typed text (`voice`). `formats` says how the numbers of
a field are written (currency, percent, unit, decimals). Suggest it first, and build it in the
console. Write code only for what blocks cannot do.

## Files

- `papaia-studio.yaml` (manifest), `index.html` (entry), `app.js` (an ES module), `app.css`.
- Load the SDK from the bundle: `import { studio } from "./vendor/papaia-studio-sdk/index.js";`
- One external file per script: `<script type="module" src="app.js"></script>`. No inline
  `<script>` blocks, no `onclick="…"` attributes; use `addEventListener`.

## Never

- No `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `navigator.sendBeacon`.
- No CDN or any other external URL (scripts, styles, fonts, images). Everything ships in the bundle.
- No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `srcdoc`. Build elements
  with `document.createElement` and set `textContent`. Data from sources and LLM answers is
  untrusted and must stay text.
- No `localStorage`, `sessionStorage`, IndexedDB, cookies, service workers or web workers.
- No `eval`, `new Function`, dynamic `import()`, `window.open`, password fields.
- No real personal data in fixtures or examples; invent names and use `example.com`.

## Data access through the SDK

| Need | Call | Manifest permission |
|---|---|---|
| Read a curated data view | `studio.data.view("<view>", params)` | `{kind: view, view: <view>}` |
| Call a connector tool | `studio.data.call("<connector>", "<tool>", args)` | `{kind: tool, connector: <c>, tools: [<t>], access: read}` |
| Keep app data | `studio.store.query/insert/update/delete("<table>", …)` | `{kind: store, tables: [<table>]}` plus `spec.store.tables` |
| Counts and sums over a whole table | `studio.store.aggregate("<table>", [{where, column, groupBy}])` | as above |
| Export | `studio.export.create({format: "csv" \| "xlsx" \| "pdf", …})` | `{kind: export, formats: [...]}` |
| LLM | `studio.llm.chat({model: "default", messages})` | `{kind: llm, models: [default]}` |
| Photo (0.2) | `studio.media.capturePhoto()` | `{kind: media, capture: [photo], class: <class>}` |
| Photos or a PDF of a document | `studio.media.captureDocument({maxPages: 4})` | as for a photo |
| Read a document into fields | `studio.documents.read({model: "<alias>", pages, fields})`; let the person check every value before saving | as for a photo, plus `{kind: llm, models: [<alias>], with_data: true}`; the model must read images |
| Turn a dictated or typed text into fields | `studio.documents.read({model: "<alias>", text, fields})`; let the person check every value before saving | `{kind: llm, models: [<alias>], with_data: true}` |
| Keep a file a person picks (PDF, picture, text/CSV, Word/Excel/PowerPoint without macros) | `studio.files.pick()`, `studio.files.info(id)`, `studio.files.open(id)`; store the id in an `attachment` column | `{kind: media, capture: [file], class: <class>}` |
| Speech to text | `studio.media.listen({maxSeconds: 15})` | `{kind: media, capture: [speech], class: <class>}` |
| Send a request to a papaia Flow process, see its state | `studio.flow.start("<target>", input)`, `studio.flow.runs("<target>")` | `{kind: egress, channel: flow, targets: [<target>]}` |
| Save an entry and hand it over to a process in one step | `studio.store.insert("<table>", row, {process: {target, fields, key}})`, `studio.flow.submit(…)`, `studio.flow.entries(…)` | `store` and `egress` as above |
| Give an entry to a person who confirms it | `studio.store.assignees("<table>")`, `studio.store.assign("<table>", id, ref)`, `studio.store.assignments("<table>", ids)`, filter `{_assigned: "me"}` | `assignment: {confirm: [<columns>]}` on the table, a grant with `assign: true` |
| Who is using the app | `studio.user.me()` (display name, locale) | none |

`store.query` gives pages of entries; with `newestFirst: true` the entry added last comes first. Never
add up single pages: ask `store.aggregate`, which counts every entry the person may read.

Ask the person which views, connectors and tables exist; never invent names. Prefer a data view
over a tool, and an aggregating view over single records. Every permission raises the review
level, so declare only what the app uses.

## Manifest

```yaml
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: my-app              # lowercase, digits, hyphens
  name: My app
  description: One sentence for the catalog.
  team: my-team
  purpose: Why the app exists, in one sentence.
  criticality: low
  report_relevant: false
spec:
  runtime: static
  entry: index.html
  sdk: "^0.1"
  visibility:
    reach: private          # start private; sharing is a deliberate later step
  permissions: []
```

Store tables declare a data class (`public`, `internal`, `partner_contact`, `personal`,
`employee`, `confidential`, `special`, `professional_secret`) and typed columns (`text`,
`integer`, `decimal`, `boolean`, `date`, `datetime`, `principal`, from 0.2 also `attachment`).
Mark columns about people `personal: true` and set `metadata.retention_days`.

## Libraries

Use only the vetted libraries, copied into the bundle under `vendor/<name>@<version>/`:
Chart.js 4.4.4 (`chart.umd.js`), uPlot 1.6.31 (`uPlot.esm.js`, `uPlot.min.css`), Preact 10.24.3
(`preact.module.js`) with htm 3.1.1 (`htm.module.js`), Pico CSS 2.0.6 (`pico.min.css`). Any other
library needs a review.

## Quality

- German and English texts; pick the language from `studio.user.me().locale`.
- Accessible: real `<label>` for every field, visible focus, `role="status"` for messages,
  `role="alert"` for errors, information never by colour alone, works at 320 px width, light and
  dark (`prefers-color-scheme`).
- Handle errors: show a plain message for `error.code` values such as `undeclared`,
  `user_forbidden`, `rate_limited`, `killed` (then disable all controls).

## Test before you hand over

Run `papaia-studio dev` (local shell with the real policy and a mock gateway from
`fixtures/gateway.json`) and `papaia-studio check`. In the console you can also upload the folder
or a ZIP ("Start from files"); the check report explains each finding and fixes some with one
click.
