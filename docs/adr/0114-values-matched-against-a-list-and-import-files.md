---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0020 (information flow), ADR-0058 (block apps), ADR-0082 (model output is data), ADR-0090 (voice), ADR-0103 (documents), DATEV CSV pattern (file data sources)
informed: blocks, gateway, SDK and console maintainers, data protection officers
---

# Values matched against a list, and import files for another system

## Context and problem statement

People on site dictate a note on the phone: customer, site, an order number, what happened. The
document block (ADR-0103) already turns a dictated text into fields, and the person compares them
before saving. But "Musterbau" is not a customer: the business system knows customer K-1001 with the
name "Musterbau GmbH". A note filed under a name that is spelt a little differently each time cannot be
listed per customer. And a model that is shown the customer list would pick one, plausibly and
sometimes wrongly, and the list would go to the model's backend.

The second case runs the other way. Delivery notes are checked with the document block; their values
should go into the business system as a booking proposal. Business systems import CSV files, each with
its own separator, decimal sign, date format, encoding and header. The platform exporter writes one
fixed CSV, and it escapes a leading minus, so `-12.50` arrives as text.

## Decision drivers

- Nothing is guessed silently: a value that matches no row stays visibly without a match.
- The rows of a list never go to a model.
- Reading a list is reading a source: grants, rows, classes, kill switches and audit hold as for any
  block, and the manifest declares it.
- One exporter. An import file is a CSV export with another layout, not a new way out.
- Generic: no business system, customer or format is built in.

## Considered options

1. A `lookup` on a field of the document block, matched in the block by fixed rules; a `file` on the
   table block, whose rows go to `export.create` with a CSV layout.
2. The model gets the list and fills in the key.
3. A new block for "choose from a source", and a new export format per business system.
4. The gateway joins and formats the import file itself from a table and a view.

## Decision outcome

Option 1.

**Lookup.** A text field of a document block may name `lookup: {source, labelField, keyField?,
keyColumn?, within?}`. The source is any source of the app: a data view, a reading tool or an app
table. While the person compares the fields, the block reads its rows (as for any block, at most 2,000)
and offers up to five suggestions, ordered by fixed rules: case, umlauts, accents, punctuation and legal
forms do not count, words may stand in another order, a word heard a little differently still fits, and
a number counts when it is the key. The rules only order; **nothing is picked for the person**, also not
an exact match. Picking a row puts its label into the field and its key into `keyColumn`. Typing other
words gives the pick up. A value without a pick is saved as it was said, `keyColumn` stays empty, the
field says "not matched" and the note before saving names it. `within` narrows a list to the rows of
another pick (the sites of the chosen customer). A list that cannot be read, or is longer than what was
read, is said so.

The model is asked for the field as for any text field. The rows stay in the page; the request to the
model holds no row. The source of a lookup counts as read by the block when the manifest is derived, so
its view or tool is declared and reviewed like every other one.

**Import file.** A table block on an app table with `export: true` may name `file: {label, columns,
only?, delimiter?, decimal?, dateFormat?, encoding?, header?, filename?, lookup?}`. Each column is a
column of the table, a field of the row found by `lookup` (for example the order with the number of the
delivery note) or a fixed text; `map` replaces stored values, for example the result of the check for
dangerous goods by a mark. `only` takes entries whose columns hold given values. The block reads the
entries through `store.query` with that filter, the lookup source through the hub, and sends the rows to
`export.create` with `csv: {delimiter, decimal, date_format, encoding, header, headers, types}`.

The gateway writes numbers and dates by the type the app names, without a formula escape (a written
number or date cannot be a formula); every text is escaped as before. The words follow the file data
sources of the DATEV pattern (`delimiter`, `decimal`, `encoding` with `cp1252` for Windows-1252), so an
import file and a file view describe a file the same way. A character that Windows-1252 cannot hold is
written as `?`; the answer counts them and the block says how many. A file that would miss entries
(more than 2,000, so that the rows fit into one request to the gateway) or rows of the list to look up (a list longer than was read, or none) is not made.
An entry whose order is not found keeps empty columns, and the block says how many.

What "confirmed" means is the app's: in the delivery-note template every saved note was compared and
saved by a person, so the booking proposal takes all of them; an app with a separate approval column
names it in `only`. When the template also hands notes over to a process for approval, the decision of the
process is not a column of the table; the booking proposal then still holds every saved note, approved
or not. A column for the decision is a follow-up.

### Consequences

- Good, because a dictated note ends up under the customer number the business system knows, and an
  unknown customer is visible instead of guessed.
- Good, because the list never leaves the page towards a model, and reading it is declared and checked
  like any other source.
- Good, because one exporter keeps the class rules, the decision log, the watermark in the file name
  and the session-bound download for import files as well.
- Bad, because matching in the page reads the whole list (up to 2,000 rows); a longer list needs a view
  that narrows it, and the block says that not every row can be suggested.
- Bad, because the rows of an import file are sent by the app, so the file takes the class of the frame
  (as every export of rows), not of the table alone.
- Neutral: a lookup or an import file adds no permission of its own; the views, tools and the export
  were already permissions.

### Confirmation

`packages/blocks/test/lookup.test.ts` (no row in the request to the model, nothing picked, key only
after a pick, narrowed sites, unknown value, unreadable list, accessibility),
`packages/blocks/test/import-file.test.ts` (conditions, map, lookup, incomplete list, empty file),
`services/gateway/tests/test_import_file.py` (layout, negative numbers, dates, Windows-1252, refused
layouts) and the shared cases `22-lookup-and-import-file` and `87-invalid-lookup-and-import-file` of both
validators.

## Pros and cons of the options

### Option 2: the model fills in the key

- Good, because no rules are needed.
- Bad, because the model picks plausibly and sometimes wrongly, and nobody sees that it guessed.
- Bad, because the whole list goes to the backend with every note.

### Option 3: a new block and a format per system

- Good, because each could be shaped exactly.
- Bad, because the document block already reads, compares and saves; a second block would repeat it.
- Bad, because a format per business system ties the platform to vendors.

### Option 4: the gateway joins and formats

- Good, because the file would take the class of the table and the view exactly.
- Bad, because it is a new data path that reads a view on behalf of an export, with its own rules for
  rights, k-limits and audit.

## More information

Guides: [documents.md](../guides/documents.md#values-matched-against-a-list),
[datev-csv-pattern.md](../guides/datev-csv-pattern.md#the-other-way-an-import-file). Not covered: a lookup
on fields of the form block, and setting up lookups and import files in the simple builder (they are
written in `app.screens.json`).

## Amendment 2026-12-30: the table download as shown, names for values, entries without a match

A usability review found the plain CSV of the table block unusable in a German spreadsheet (comma, technical column
names, ISO dates, decimal point, codes) while the import file of the same app was right.

- The layout takes `labels`, the text a person reads instead of a stored value, by column. A label is escaped like
  every text.
- The table block writes its "Download as CSV" with this layout: column labels as headers, the names for values of
  `app.screens.json` and yes/no for booleans, separator, decimal sign and date format of the person's language, UTF-8
  with a byte order mark. `export.create` without a layout stays the machine-readable variant.
- A number is no text in any export: a JSON number, or a value of a column the table declares as `integer` or
  `decimal`, is written as plain digits, also when the store hands it over as text. Every text keeps the formula
  guard, also one that looks like a number.
- While a search or filter hides entries the person chooses whether the download and the import file hold only the
  shown entries (by their ids, at most 1,000) or all.
- An import file with entries that have no match in the list to look up is not written silently: the block names
  them and the person leaves them out or makes no file. Marking entries as exported needs a column of the table and
  is left to a later change.
