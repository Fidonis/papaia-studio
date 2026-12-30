# Pattern: DATEV exports as data for apps

Tax and accounting firms and many small companies keep their bookkeeping in DATEV. DATEV has no
API the platform could use, but it exports CSV files on a schedule. This guide turns such an
export into a **file-backed data view** with a visible freshness date (contract §6 C3). The
template [`datev-deadlines`](../../templates/datev-deadlines/) is the matching app.

> Correction: the roadmap of release 0.1 and ADR-0006 described file-backed views as shipped. They
> were not implemented in 0.1; they arrive with release 0.2 as described here.

## Overview

```
DATEV (scheduled export, CSV / EXTF)
   │  writes nightly into a drop folder on a file server
   ▼
drop folder ──(read-only mount)──► gateway: PAPAIA_STUDIO_FILE_SOURCES_DIR
                                         │  data source kind: file, format datev_extf
                                         ▼
                                   view "datev-deadlines" (columns, filters, k_min)
                                         │  data.view → rows + meta.as_of
                                         ▼
                                   app shows "Data as of …", warns when stale
```

The platform never writes to the folder and never reaches DATEV. If the export stops, the app
says so instead of showing an old list as current.

## 1. Export from DATEV

Set up a recurring export in the DATEV program the firm uses (for example a list of filing
deadlines per client, open items, or a posting batch in the DATEV format "EXTF"). Rules:

- Export **client numbers, not names**. The app works with numbers; names add professional
  secrecy and personal data without helping the app.
- Include a column with the responsible staff member's user name (the same name as in the
  identity provider), so each person can be limited to their own clients.
- Schedule it nightly, before working hours; let it overwrite one fixed file name.

## 2. Drop folder and mount

- A folder on a file server that only the export job can write to, for example
  `\\fileserver\exports\datev\deadlines.csv`.
- Mount it **read-only** into the gateway container under the directory set by
  `PAPAIA_STUDIO_FILE_SOURCES_DIR` (Compose: `/var/lib/papaia-studio/file-sources`). The Compose and Helm
  files of the deployment show the mount. In the papAIa add-on the host folder is
  `addon-data/papaia-studio/file-sources` in the workspace of the core, or the one
  `PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR` names; you back up and delete the files yourself
  ([README](../../deploy/papaia-addon/README.md#data-files)).
- Paths in data sources are relative to that directory; absolute paths and `..` are refused.

## 3. Register the export and define the view

```yaml
kind: DataSource
name: datev-exports
spec:
  kind: file
  path: datev/deadlines.csv
  format: datev_extf        # skips the EXTF format line, reads the header from line 2
  encoding: cp1252          # DATEV default; use utf-8 for files you produce yourself
  delimiter: ";"
  decimal: ","
---
kind: View
name: datev-deadlines
spec:
  source: datev-exports
  class: internal               # an extract without names; see section 4
  columns: [client_no, kind, period, due]
  filters:
    - {column: staff, param: staff}
  params:
    staff: {type: string}
  stale_after_hours: 26
```

> Field names follow the data catalog; the authoritative schema is the control-plane API
> (`DataSourceIn`, `ViewIn`).

- File views have no SQL: a column list, filters bound to parameters, optional `group_by` and
  aggregates (`sum`, `count`, `avg`, `min`, `max`). Aggregating views keep the `k_min` rule.
- `meta.as_of` in every answer is the file's modification time (UTC). The app compares it with
  `stale_after_hours` and warns in words.
- In the app's manifest, bind the parameter to the person:
  `params: {staff: {from_claim: preferred_username}}`. The app cannot choose another value.

A new data source needs an administrator's approval, of a second one while four eyes are on
([catalog-changes.md](../operations/catalog-changes.md)).

## 4. Classes and review

File views run with the platform's identity: a file knows no persons, so the view definition and
its claim-bound parameters are what limits each person. Platform-identity views are capped by the
preset's `service_view_max_class`, and a floor that no preset can lower keeps them away from
`special` and `professional_secret` ([data-views-identity.md](../connectors/data-views-identity.md)).

| Organisation | Content of the export | Class of the view | Possible? |
|---|---|---|---|
| Tax advisers, auditors, lawyers (§ 203 StGB) | Client names, amounts, engagement details | `professional_secret` | **No.** Never in a file view (floor). |
| Tax advisers, auditors, lawyers | Deadline type and date per client **number**, responsible staff member, no names or amounts | `internal` or `confidential`, as the data protection officer judges it | Yes. The `professional` profile caps platform-identity views at `internal`; `confidential` needs an approved preset change that raises the cap. |
| Other companies | Open items, bookkeeping extracts | `confidential` | Yes, up to the preset cap (`confidential` in `midsize` and `large`); review tier H. |
| Any | Payroll data | `employee` | Only aggregating views (k ≥ 5), works council; usually better left in DATEV. |

The release 0.2 contract (§6 C3) mentions `professional_secret` for this pattern; that would
contradict the floor of §5 S5, so the stricter rule applies and this guide documents the extract
approach instead.

## 5. Operate

- Check the freshness line after the first nights; the gateway log records the file time on each
  read.
- Rotate nothing by hand: the export overwrites the file; the platform reads the newest version.
- When the export changes its columns, adjust the view (a protection-relevant change, which needs an approval).
- Retention: the file is DATEV's copy, outside the platform's store; delete old exports in the
  drop folder according to the firm's retention rules.

## Limits

- No writes back to DATEV; no live data. The freshness line is the honest answer to "how current".
- One file per data source; for several clients' files, export one combined file.
- Encodings other than UTF-8 and Windows-1252 are not supported.

## The other way: an import file

Many business systems import CSV files, for example a booking proposal. A table of the app can write
such a file with the same words as the file data source above
([ADR-0114](../adr/0114-values-matched-against-a-list-and-import-files.md)). The delivery-note template writes one
when "booking proposal" is chosen; there every saved note was compared by a person, so it has no `only`. An example:

```json
{ "id": "notes-table", "type": "table", "source": "notes", "export": true,
  "file": {
    "label": "Booking proposal",
    "columns": [
      { "header": "Document number", "field": "note_no" },
      { "header": "Document date", "field": "delivered_on" },
      { "header": "Supplier", "lookup": "supplier_no" },
      { "header": "Quantity", "field": "weight" },
      { "header": "Dangerous goods", "field": "dg_result", "map": { "found": "yes", "possible": "check", "unreadable": "check", "none": "no" } },
      { "header": "Booking kind", "value": "GR" }
    ],
    "only": [{ "column": "confirmed", "value": true }],
    "delimiter": ";", "decimal": ",", "dateFormat": "dd.mm.yyyy", "encoding": "cp1252", "header": true,
    "lookup": { "source": "orders", "field": "order_no", "column": "order_no" } } }
```

- `only` takes the entries whose columns hold these values, for example those a person released. Without it the
  file holds every entry of the table.
- `lookup` finds one row of a source per entry, for example the order with the number of the delivery note. When
  entries have no match, the app names them (by the first column of the table) and asks before it makes the file:
  leave these entries out, or create no file. It never writes rows with empty looked-up columns silently. A list
  that cannot be read in full gives no file.
- While a search or filter of the table hides entries, the person chooses whether the file holds only the shown
  entries or all that meet `only`.
- Numbers get the decimal sign, dates the date format; a negative amount stays a number. Every text is protected
  against formulas as in every export.
- With `cp1252` a character Windows-1252 cannot hold becomes `?`, and the app says how many. Choose `utf-8` when the
  other system reads it.
- The file is an export of the app: the class rules of exports, the decision log and the session-bound download
  apply, and the export permission has to be granted.
