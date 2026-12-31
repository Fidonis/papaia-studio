# @papaia-studio/blocks

The vetted block runtime for papaia Studio block apps (ADR-0058). A block app
is described by `app.screens.json` (schema `screens.v1.json` in
`packages/core`); this package validates it, derives the manifest part that
follows from it, and renders it inside the app sandbox.

```ts
validateScreens(input): { ok: true; value: ScreensV1 } | { ok: false; errors: { path; message }[] }
deriveManifestSpec(screens): ManifestSpecPart          // spec.permissions + spec.store
renderApp(root, screens, options): { update(screens, options?), destroy() }
starterScreens(kind, { title?, locale? })              // example app; kinds: STARTER_KINDS
neutralScreens(kind, { title?, intro?, fields?, locale? }) // the same kinds without example content
sampleClient(screens, { viewSamples? })                // in-memory client for previews
bootBlockApp({ root, client, screens, modules? })      // start-up used by block apps
screensModule(screens)                                 // source of app.screens.js
```

## Validation

Error paths are JSON Pointers into the screens file (`""` is the root).
Beyond the schema, the validator checks references (sources, tables,
columns, fields), duplicate ids, the reserved column name `id`, that one
view is not used with different parameters (the gateway binds parameters per
view), that periods get a date and aggregates a number, that start values fit
their filter control, that voice commands point at existing parts, and that a
display app holds nothing that writes, asks, exports or listens. The Python
implementation runs the same cases (`packages/core/tests/fixtures/screens`).

## Derived manifest part

- every view a block uses: `{kind: view, view, params}` (sorted, deduplicated); the source of a
  field's `lookup` and of a table's import file counts as used;
- every tool source a block uses: one `{kind: tool, connector, tools}` per
  connector with read access (sorted). In `apply_manifest_spec` read tool
  permissions are replaced by these; tool permissions with write or delete
  access stay as written;
- `store.tables`: all declared tables; `choice` and `longtext` become `text`,
  `photo` becomes `attachment`; a table with a personal column is at least
  `personal`;
- one `{kind: store, tables}` with the tables blocks use;
- `{kind: export, formats: [csv]}` when a table block has `export: true`;
- `{kind: media, capture: [photo], class}` when a form or a list of entries has a photo field,
  with the most sensitive class of those tables;
- `{kind: media, capture: [speech], class}` when the file has `voice`, as an
  entry of its own.

- `offline.tables` with the tables of forms with `offline: true`.

The manifest has no `spec.media`; photos and speech are only `permissions`
entries, and `ManifestSpecPart.media` is always undefined. The result is
deterministic and valid against `manifest.v1.json`.

## Tool sources and the documents, page and ask blocks

A source `{kind: "tool", connector, tool, args?, rows?}` reads a pinned
connector tool through `studio.data.call`, so the gateway checks the manifest
permission, the person's rights, the data class and kill switches (including
`source_missing` for a platform source that is gone, ADR-0070). `args` are
fixed values only; who is asking reaches the connector through the gateway's
token exchange, never as an argument. `rows` is the dotted path to the list
in the result; without it the result itself, its `rows`, the only list it
wraps (`items`, `data.items`), or a single object is used. An answer with
several lists is not counted as an entry.

- `documents {source, titleField, textField?, dateField?, linkField?, searchArg?, pageSize?}`:
  a list; with `searchArg` (tool sources only) the search text is passed as
  that argument. Only `https` links are offered, and they open through
  `ui.openLink`, which asks the person.
- `page {source, field, titleField?}`: the text of the first row, as paragraphs.
- `ask {source, questionArg, answerField, citationsField?, label?}`: a question
  box on a tool source; the tool is called only when the person submits.

Results are rendered as text only; nothing from a source is parsed as HTML.

## Workflow block

`{type: "workflow", target, title?, label?, fields?, successMessage?}` starts a papaia Flow run
through the flow egress target `target` (ADR-0071, ADR-0095) with the entered fields (`text`,
`longtext`, `number`, `date`, `boolean`, `choice` with `options`; at most 50). The run starts as the
signed-in person. Errors per field (`error.fields` of the SDK) mark the field, and the first one gets
the focus. After the start the block follows the state with `flow.run`: every 5 seconds in the first
minute, then every 15, at most 10 minutes, only while the page is visible. In the editor preview
nothing is sent.

`{type: "requests", target, title?}` lists the person's own runs of the target with date and state
(`flow.runs`), with a refresh button. It reads again when a workflow block sent something through the
same target. The preview shows samples and says so.

The derivation adds one `{kind: egress, channel: flow, targets}` for both. A display app takes neither.

## Document block

`{type: "document", model, table, fields: [{column, label?, hint?, unitColumn?, lookup?}], input?, maxPages?, pageColumn?,
morePageColumns?, textColumn?, checks?, limits?, submitLabel?, successMessage?, process?}` reads a photographed document or a PDF into the columns of an app table
(ADR-0103). The shell takes the pages (`media.captureDocument`), a model that sees images copies them
(`documents.read`), and the person compares, corrects and saves a new row. A value that was not read stays
empty with a note; one that the copied text does not hold is marked.

`pageColumn` keeps the first page, `morePageColumns` the next ones in their order: whoever may read the entry may see them, so
give every page a column when others decide on it. `process` works as for a form (below).

`input` is `document` (default), `text` (a dictated or typed text, no photo permission) or `both`.

`lookup {source, labelField, keyField?, keyColumn?, within?: {field, column}}` on a text field matches what was
read against the rows of a source (ADR-0114, `src/render/lookup.ts`): up to five suggestions by fixed rules, the
person picks one, nothing is picked for them. The pick puts its label into the field and its key into `keyColumn`;
without a pick `keyColumn` stays empty and the note at the save button says so. The rows never go to the model.

## Import file of a table block

`file {label, columns: [{header, field?|lookup?|value?, map?}], only?, delimiter?, decimal?, dateFormat?,
encoding?, header?, filename?, lookup?}` on a table block with `export: true` over an app table writes a file for
another system (ADR-0114, `src/render/import-file.ts`). The block reads the entries that meet `only`, looks each
one up in `lookup.source`, and sends the rows to `export.create` with a `csv` layout; the gateway formats numbers
and dates by type. A file that would miss entries or rows of the lookup list is not made.

`checks [{kind: "dangerous_goods"|"hazardous_waste", resultColumn?, signsColumn?, articles? {table,
articleColumn, unColumn}}]` run on the text and the fields: one engine (`src/checks/engine.ts`) and one set of
rules per kind. A new kind is a new set in `src/checks/index.ts`. The states are
`found`, `possible`, `none` and `unreadable`; `none` is no all-clear, and the block says so. The view of the
model can only raise the result.

Each result (checks and limits) stands in three places with the same words: a line above the first field that
leads to the box, the box with the evidence, and a note at the save button unless the result is `none` or
`good`. Only the live region of the app speaks: once per changed result, after a pause in typing.

`limits {title?, rules: [{field, op, value, unit?, tone: good|warn|bad, text}], resultColumn?, reasonColumn?}` is
a traffic light from the customer's own limits (`src/checks/limits.ts`). The first rule that matches decides; a
missing value or another unit gives `undecided`, and `good` needs every rule decided.

The derivation adds the photo permission and one `{kind: llm, models, with_data: true}`. A display app does not
take the block. The preview shows a made-up reading and says so.
## Screens for some people only

`onlyFor {table, right}` of a screen leaves it out for people without this right (`read`, `insert`, `update`, `delete`,
`assign`) on a table of the app. The runtime asks `app.info` once; until the answer is there the screen is missing, and
without an answer it is shown. **It is a convenience and protects nothing.** The screens file is part of the app and
readable for everybody who opens it, and the gateway decides on every call by the grants of the table alone. One screen has
to be there for everybody.

## Entries assigned to a person

`assignment {steps: [{label, column, photo?}]}` of a table names what the person an entry is assigned to confirms
(ADR-0104): `column` is a `datetime`, `photo` a `photo` column. Forms cannot fill these columns. `{type: "assignments", table,
view, title?, labelColumn?, columns?, dateColumn?}` shows the entries: `view: "mine"` those assigned to the
person, with a button for the next step and, with `dateColumn`, first those of today and what is open from before; `view:
"all"` every entry the person may read, with a choice of people for whoever may assign. The derivation writes
`assignment.confirm` into the store table. Who may assign is a grant and never derived. A step is written only
while it is open, so pressing twice or again after a lost answer never changes the first time.

## Entries handed over to a process

`process {target, fields: [{name, column}], link?}` of a `form` or a `document` hands every saved entry over to a papaia Flow
process (ADR-0104), `offline: true` lets new entries wait on the device (table class up to `internal`). `requests` with
`table`, `labelColumn?` and `columns?` lists the entries of that table with their state and a button to hand
over or to ask again. The address `/<screen>/<entry id>` opens one entry above that list.

The form keeps one key per entry until it knows the outcome:

| Outcome | What the form does |
|---|---|
| no answer (`transport_error`, `timeout`, `internal`) | locks the fields, sends the same entry under the same key again, or starts over |
| saved, content refused (`fields`) | marks the fields; "send" corrects the saved entry and hands it over |
| saved, not started for another reason, or without an answer of Flow | is free for the next entry; a button hands this one over |
| declined in the shell's dialog | nothing was saved, the entries stay |

## Figures of Data metrics

`src/render/combine.ts` says how groups of a Data metric become one figure: `sum` and `count` add up,
`min` and `max` choose, everything else (`avg`, `count_distinct`, unknown) stands alone. Key figure,
comparison, trend, chart and the group "Other" use it; where several groups cannot be combined, the
block shows a sentence instead of a figure. `aggregate` of the block counts only when it agrees with the
metric.

## Dashboards, display apps and voice

- `kpi` takes `target`, `better`, `compare {field, period}` and `spark {field, period}`;
  `chart` the kinds `area`, `donut`, `stacked_bar`, `horizontal_bar` and `series`,
  `dateGroup`, `limit`, `drill` (ADR-0088).
- `chart` with a sum or average of `y` and no `series` may name `plan`, a field with the planned
  value: it is drawn as a second, dashed data set, the table adds the deviation absolute and in
  percent, and a line says actual against plan, judged after `better` as for a key figure.
- `filter {fields: [{field, control, label?, default?}]}` filters the rows of the blocks on the
  same screen; `status {source, labelField, valueField, rules}` shows entries with a state each.
- `labels {field: {value: text}}` at the top level names stored values for people.
- `formats {field: {kind, unit?, decimals?}}` at the top level says how the numbers of a field are
  written: `number`, `integer`, `currency`, `percent` (0.25 is 25 %) or `text` (ADR-0097).
- `display` at the top level marks an app that only shows data (ADR-0089).
- `voice` at the top level adds commands by voice or typed text (ADR-0090). Commands are compared
  with `foldPhrase`; none of their actions writes.

### Tables with more than 2000 entries

The hub loads the newest 2000 entries of a table (`newestFirst`). When there are more, `src/render/whole.ts`
turns the choices of the screen into a `Where`, and the blocks ask `studio.store.aggregate` (ADR-0096):
one request per block with at most 8 questions, shared between blocks that ask the same and dropped with
the rows. Key figure, comparison, trend, chart, options of a filter and counts of a status list then cover
the whole table. With a filter chosen, lists read the newest 2000 entries that meet it. Text for
searching waits 300 ms.

When a choice cannot be expressed, or the platform gives no answer, a block works with the loaded entries
and says that others are missing. A new block type that reads a source extends `SourceBlock` and
overrides `questions`; whatever it does not ask stays marked as incomplete.

Blocks use two interfaces of `Env` for this: `env.filters` (choices of the screen, `apply` for
rows) and `env.voice` (blocks register what can be read or filled, the voice bar dispatches).

Bars above the screen, outside the editor:

- **Refresh**: in every app with a readable source, a button, an automatic refresh (off, 1, 5 or
  15 minutes) and the time of the data. Refreshes never overlap and wait while the page is hidden.
- **Display** (apps with `display`, instead of the refresh bar): previous, next, start and stop of the
  rotation, arrow keys, clock, time of the data, and a clear note when figures are out of date.
- **Voice** (apps with `voice`): text field, microphone and "What can I say?". Without speech
  recognition the microphone disappears after the first try. In the editor the bar appears only with
  `interactive`, and never with a microphone.

## Custom blocks

The default export of a module gets an element and a context: `rows(source)`, `table(name)`,
`announce(message)`, `filter(rows)` and `onChange(listener)`. `filter` applies the choices of the
screen. The listener runs after a refresh, a change of a declared table and another choice:

```js
export default function (element, ctx) {
  const show = async () => {
    element.textContent = String(ctx.filter(await ctx.rows("orders")).length);
  };
  ctx.onChange(() => void show());
  return show();
}
```

A block with sources that never calls `filter` gets the note "Not filtered by" while a filter is set.

## Rendering

Preact and htm, imported from the vetted files
(`../preact@10.24.3/preact.module.js`, `../htm@3.1.1/htm.module.js` relative
to `vendor/papaia-studio-blocks/blocks.js`). Chart.js 4.4.4 is a classic
script the page loads; without it, charts show their data table. The runtime
uses no `innerHTML`, no style attributes, no `eval` and no dynamic import, so
it runs under the app CSP with Trusted Types.

Options of `renderApp` beyond the client:

| Option | Meaning |
|---|---|
| `screenId`, `onScreenChange` | Current screen and navigation callback. |
| `locale` | `de` or `en` for the runtime's texts and number formats. |
| `editor: { selected, onSelect, interactive }` | Builder preview: blocks are outlined and selectable; with `interactive` they can be tried out. Writes still go to the given client. |
| `modules` | Custom block modules keyed by their `module` path; pages import them statically. |
| `headingOffset` | Heading level of the screen title, default 1. Heading blocks of level 1/2 and card titles render one and two levels below (default h2/h3, card titles h2). A host page with its own h1, such as the console's builder preview, passes 2. |

`update(screens, options?)` re-renders in place; `options` may change single
options such as `editor.selected`.

## Build

`npm run build` writes `dist/blocks.js` (for apps, imports the vetted files),
`dist/index.js` (bare imports, for bundlers), `dist/blocks.css` and types.
`templates/scripts/vendor-blocks.mjs` copies the runtime and the vetted
libraries into an app; see `templates/README.md`.
