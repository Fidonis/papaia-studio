# Template: datev-deadlines

Upcoming filing deadlines per client from a nightly DATEV export, with a visible "data as of"
line and a stale-data warning (contract §6 C3). The backlog called this idea "DATEV CSV
dashboard"; the template name follows the binding contract. The full pattern (export, drop
folder, view definition, classes) is in
[docs/guides/datev-csv-pattern.md](../../docs/guides/datev-csv-pattern.md).

| | |
|---|---|
| Permissions | `view:datev-deadlines` with `staff` bound to the caller's `preferred_username` |
| Store | none |
| Risk tier as shipped | depends on the view class: `internal` → G/T, `confidential` → H. A file view can never be `professional_secret` (preset floor for platform-identity views); tax and law firms export a name-free extract instead |
| SDK calls | `user.me`, `data.view`, `ui.setTitle` |

## What the view must return

A file-backed view (`kind: file`, `format: datev_extf` or `csv`) with these columns:

| Column | Content |
|---|---|
| `client_no` | Client number (no names) |
| `kind` | Type of filing, as text from the export |
| `period` | Period, for example `2026-10` or `2025` |
| `due` | Due date, `YYYY-MM-DD` |

The view filters on `staff` (the person responsible for the client) so each person sees only their
own clients. The gateway adds `meta.as_of` (the file's modification time) to every answer; the view
may set `stale_after_hours` (the template assumes 26 hours, one nightly export plus slack).

## Behaviour

- Overdue deadlines always stay in the list, marked "overdue" in words.
- Filters: due within 7, 14, 30 or 90 days; type.
- No export and no copying of client data: the app shows; DATEV stays the system of record.

## Adapting

- Add columns only if the view provides them; keep names of clients out of the view.
- For a firm without the staff column, bind a group instead
  (`params: {team: {from_claim: department}}`) and filter in the view on that.
