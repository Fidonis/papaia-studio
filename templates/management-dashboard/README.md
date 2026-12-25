# Template: management-dashboard

A dashboard on two pages, assembled from blocks (ADR-0088). *Revenue and invoices* shows key
figures with a comparison, a target and a trend line, two charts, the overdue invoices with a
state each and a list; one selection by date, status and customer number applies to all of it. *Customers* shows
industries, customer groups and the customer numbers. Choosing a category in a chart sets the filter.

| | |
|---|---|
| Permissions | `tool` (read): `demo/list_invoices`, `demo/search_customers` |
| Store | none |
| Risk tier as shipped | G with internal tools, private reach |

## Files

`app.screens.json` is the app in German, `app.screens.en.json` the same app in English. The app
uses `app.screens.json` only. For English, replace its content with that of `app.screens.en.json`
and set `lang` and `<title>` in `index.html`; the permissions stay the same. The other file can
then be deleted. How the start-up files, the generated files and the vendored runtime work is
described in [block-app](../block-app/README.md).

```sh
npm run build -w @papaia-studio/sdk && npm run build -w @papaia-studio/blocks
node templates/scripts/vendor-sdk.mjs templates/management-dashboard
node templates/scripts/vendor-blocks.mjs templates/management-dashboard
```

## Data

The overdue invoices are those of all years, everything else on that page counts invoices since
July 2026; the titles say so. `labels` holds the words shown instead of the codes the connector
returns (`paid`, `key_account`).

The app reads the demo connector (`services/demo-connector`, class `internal`, invented companies).
To use your own data, change the entries under `sources` to a data view or another connector.

- `list_invoices` returns at most 100 entries per call. The source therefore starts at
  `issued_from: 2026-07-01`, which fits on one page. For longer periods use a data view that
  aggregates: a sum over the first page of a longer list would be wrong.
- The demo data ends in October 2026. The comparison of quarters follows the calendar, so later
  it says that there is nothing to compare.

The answers in `fixtures/gateway.json` are those of the demo connector. A test
(`services/demo-connector/tests/test_template_fixtures.py`) compares them and says how to refresh
them.
