# Template: wall-display

A display for a screen in the office (ADR-0089): the number of open and overdue invoices, their
development, and a list of the invoices since July with the most urgent ones first. It reads the data again every five minutes and
changes between its two pages every 30 seconds.

Open it with `/a/<short name>?view=display` to hide the console around it.

| | |
|---|---|
| Permissions | `tool` (read): `demo/list_invoices` |
| Store | none |
| Risk tier as shipped | G with internal tools, private reach |

The section `display` makes the app show-only. Forms, filters, exports and actions are refused, by
the builder as well as by the checks. Everyone in front of the screen sees the data with the rights
of the person who signed in, so show only what may be seen at that place. This template shows
counts and invoice numbers, no amounts and no customer names.

## Files

`app.screens.json` is the app in German, `app.screens.en.json` the same app in English. The app
uses `app.screens.json` only. For English, replace its content with that of `app.screens.en.json`
and set `lang` and `<title>` in `index.html`; the permissions stay the same. The other file can
then be deleted. How the start-up files, the generated files and the vendored runtime work is
described in [block-app](../block-app/README.md).

```sh
npm run build -w @papaia-studio/sdk && npm run build -w @papaia-studio/blocks
node templates/scripts/vendor-sdk.mjs templates/wall-display
node templates/scripts/vendor-blocks.mjs templates/wall-display
```

## Data

The figures *open* and *overdue* and the chart by quarter count invoices of all years; everything
else counts invoices since July 2026 (`issued_from`). The titles say which. `labels` holds the
words shown instead of the codes the connector returns.

The app reads the demo connector (`services/demo-connector`, class `internal`). To use your own
data, change the entries under `sources` to a data view or another connector. `list_invoices`
returns at most 100 entries per call; each of the three sources stays below that.

The answers in `fixtures/gateway.json` are those of the demo connector. A test
(`services/demo-connector/tests/test_template_fixtures.py`) compares them and says how to refresh
them.
