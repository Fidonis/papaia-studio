---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0020 and ADR-0030 (information-flow labels), ADR-0076 (rights per table), ADR-0088 (dashboards from blocks)
informed: gateway, SDK, blocks and console maintainers, app authors
---

# Figures over a whole app table, calculated by the platform

## Context and problem statement

The block runtime loads at most 2000 rows of an app table and adds them up in the browser (ADR-0088).
Without an order of its own a page follows the random ids, so these rows are neither the oldest nor
the latest ones. As soon as a table grows beyond that, a key figure is a sum over a random part, and
the newest entry may be missing from a list. The block says so, but nobody can work with it. The
table has the time of entry and an index on it; the store only offers no way to use them.

## Decision drivers

- A figure on a dashboard covers every entry the person may read, or says that it does not.
- No new way for data to leave: rights, row filter, data label and volume budget stay in force.
- No query language in the app or in the screens file.
- The time at which a colleague entered something stays out of the app.
- Existing apps, tokens and pages behave as before.

## Considered options

1. A closed method `store.aggregate` with counts, sums, smallest and largest values and at most two
   groupings, and an order `newest_first` for `store.query`.
2. A query language that the gateway runs (option 2 of ADR-0088).
3. A higher limit of rows in the browser.
4. Stored figures that the gateway keeps up to date with every write.

## Decision outcome

Option 1. ADR-0088 refused a query language because it would be a second way to query data with its own
rights check, limits and injection risks. This is option 2 in a form narrow enough that none of the
three applies: it has no rights check of its own, fixed limits, and nothing in it is a text that could
become SQL.

**Not a new way for data to leave.** The person may read every row behind a figure; an app could page
through the table with `store.query` and add it up itself. The same rules therefore apply at the same
places:

- The scope of the table, the grant `read` and `rows: own` decide as for `store.query`, with the same
  refusal and before any column is looked at.
- Each statement carries the same condition on clearance, reader groups and owner, and the row-level
  policy of the database is set. Entries the person may not see are not counted and show neither as a
  key nor in `rows` or `truncated`.
- The frame takes the label of every visible row of the table, also when nothing matches: a zero is an
  answer about all rows (ADR-0030). In an app with model access the figures count as model output, as
  stored rows do (ADR-0082).
- Each group counts as one row against the volume budget. Figures without a grouping count as one group,
  because a filter on one entry would otherwise read its value for free.
- The decision log records the call like a query, with the number of entries held back.

**Closed form.** Columns come from the manifest, periods from a list of five, values and time zone are
parameters. System columns cannot be named. Sums need a number column; `json` and `attachment` cannot be
grouped. A call has 1 to 8 queries, a query at most two groupings and 1000 groups.

**One state.** All queries of a call read one snapshot, so that a total fits its groups and two key
figures fit each other. `total` is added up before the limit cuts the groups.

**Bounded time.** The statements of a call have 10 seconds together, set per transaction. A limit per
statement alone would let one call hold a database connection for minutes. A calculation that is cut
off answers `unavailable` with a time to wait, and the block falls back to the loaded rows with its note.
Sessions and sign-in use the same connections, and a dashboard asks several questions at once. A gateway process
therefore calculates three calls at a time and two of one person. The others wait without a connection, at most
10 seconds, so that a page with many figures still gets them all.

**Averages are left to the caller.** The answer has `sum` and `n`; averages of groups cannot be combined,
sums and counts can (ADR-0095). Decimals travel as text, so that no digit is lost.

**The order of entry becomes visible, the time does not.** `newest_first` sorts by the time of entry and
does not return it. The page token is readable for the app; it names the last rows of the page, and the
gateway looks their position up. What an app can learn is which of two entries came later. Knowing when a
colleague entered something would be a control of behaviour that nobody asked for; an app that needs a
time has a column for it, visible to the reviewer. The next page starts behind the
last of these rows that still exists. When all eight are gone, paging starts again at the newest row: rows may
then come twice, none is left out. Counting the rows shown instead would skip as many as were deleted meanwhile.

**Ranges.** A condition may hold one lower and one upper bound. A period needs both on one column, and a
filter has one condition per column.

### Consequences

- Good, because figures of long tables are right, for each person over their own rows.
- Good, because a dashboard needs one call instead of four pages of rows.
- Good, because no migration is needed: the index on tenant and time of entry exists.
- Bad, because a figure reads every visible row. The time limit bounds this; tables with very many rows
  are a case for papaia Data.
- Bad, because the mock of the SDK has to calculate the same. A shared list of cases keeps the two
  together.
- Neutral, because two people can see different totals on the same dashboard. That follows from the
  rights of the table and was so before.

### Confirmation

`packages/sdk/test/fixtures/store-aggregate.json` holds the cases that the mock
(`packages/sdk/test/aggregate.test.ts`) and the gateway on PostgreSQL
(`services/gateway/tests/test_store_aggregate_postgres.py`) both run: refusals, order, time zones across
both clock changes, exact decimals. The PostgreSQL tests also compare 2,500 entries with values
calculated from all rows, and cover hidden entries, the frame label, the time limit and paging while
entries come and go. `test_store_aggregate.py` covers the statement, the volume budget and model
output, `test_store_grants*.py` the rights per table.

## Pros and cons of the other options

- Option 2 would answer more questions, at the price ADR-0088 named.
- Option 3 moves the limit and makes every dashboard slower; the rows would still be a random part.
- Option 4 is fast to read, but a stored total covers rows its reader may not see. It would need one
  figure per combination of rights.
