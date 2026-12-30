# Shared block-app cases

Each `*.json` file here is one case for the two implementations of the block-app rules
(ADR-0058): `papaia_studio_core.screens` (Python) and `@papaia-studio/blocks` (TypeScript).
Both test suites read the same files.

```json
{
  "description": "What the case shows",
  "screens": { "version": 1, "screens": [] },
  "derived": { "permissions": [], "store": { "tables": [] } },
  "issues": [{ "code": "unknown_source", "path": "/screens/0/blocks/0/source" }]
}
```

- `screens` is the `app.screens.json` document.
- A valid case has `derived`: the exact output of the derivation, order included. It may list
  `issues` that are warnings (`"severity": "warning"`).
- An invalid case has `issues` and no `derived`. Every listed issue must be reported with the
  same `code` and JSON pointer `path`; schema errors carry the code `schema`. An implementation
  may report further issues.

Derivation rules (both implementations):

| Screens | Manifest |
|---|---|
| a view source read by a block (`source`, or `sources` of a custom block) | `{kind: view, view, params}`, sorted by view name |
| `tables` | `spec.store.tables` and one `{kind: store, tables}`; `choice`/`longtext` -> `text`, `photo` and `file` -> `attachment`; a `personal` column raises the table class to at least `personal` |
| `workflow` and `requests` blocks, forms and documents with a `process` | one `{kind: egress, channel: flow, targets}`, every target once, sorted |
| a table block with `export: true` | `{kind: export, formats: [csv]}` |
| the source of a document field's `lookup` or of a table's import `file` (ADR-0114) | read by the block: a view, tool or table permission as for `source`; the import file adds nothing beyond the export |
| a photo column in a form, a list of entries (`requests` with `table`, `assignments`) or a step of an assignment | `{kind: media, capture: [photo], class}` with the highest class of those tables |
| a file column in a form or a list of entries (`requests` with `table`, `assignments`), ADR-0117 | `{kind: media, capture: [file], class}` with the highest class of those tables, a separate entry after the photo one |
| a `document` block | its table and article list in the store permission, the photo entry as for a photo column (not with `input: text`), and last one `{kind: llm, models, with_data: true}` with every model named |
| `assignment` of a table | `assignment.confirm` of the store table: the columns of the steps, in their order, and `screen`: the first screen with an `assignments` block of view `mine`; who may assign is a grant and never derived |
| a form with `offline: true` | `spec.offline.tables`, sorted; tables named by hand stay |
| `voice` | `{kind: media, capture: [speech], class}` with the class of the voice section (default `internal`), a separate entry after the photo one |
| `labels` and `formats` | nothing: they change what people read, never the data |
| `display` | nothing of its own; the rules refuse every block and option that writes, asks, exports or listens, so only reading is derived |
| a `data` source (a metric version of papaia Data, S-15) | nothing: values are read from Data with the person's rights, so no view, store or export permission is derived |
