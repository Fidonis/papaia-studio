# Template: kpi-dashboard

Key figures with change against the previous period, a monthly bar chart, and
the same figures as a table. Reads one admin-curated, aggregating data view.

| | |
|---|---|
| Permissions | `view:invoice-kpis`, `export:csv` |
| Store | none |
| Risk tier as shipped | depends on the view's class; G with an `internal` view, private reach |
| SDK calls | `user.me`, `data.view`, `export.create`, `ui.setTitle` |

## Why a data view

The data owner defines the view (query, data class, minimum group size `k`).
The dashboard receives aggregates only and never sees single invoices, which
keeps the review small and is mandatory for employee data (spec §6.2).

## Expected view result

The gateway answers `data.view` with a table (`{ columns, rows, truncated }`,
spec §9). The view returns one row per key figure and one row per month;
columns a row does not use are `null`, and `n` is the group size the
aggregating view is checked against (`k_column`):

| kpi | current | previous | month | revenue | invoices | currency | as_of | n |
|---|---|---|---|---|---|---|---|---|
| `revenue` | 1284500 | 1192300 | | | | EUR | 2026-10-31 | 25 |
| `open_invoices` | 37 | 42 | | | | EUR | 2026-10-31 | 25 |
| | | | `2026-10` | 132800 | 77 | EUR | 2026-10-31 | 77 |

Key figures the dashboard knows: `revenue`, `open_invoices`,
`overdue_amount`, `days_to_pay`. `fromRows` and `parseView` in `app.js`
accept exactly this and drop anything else; adapt them and the `KPIS` list
when your view differs. `fixtures/gateway.json` holds the same table for
`papaia-studio dev`.

## Accessibility

The chart is an SVG with `role="img"`, a title and a description naming the
lowest and highest month. The table under "Show figures as table" is the full
text alternative. Change is shown with words ("better", "worse") as well as
colour and arrows.
