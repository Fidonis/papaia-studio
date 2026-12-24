---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps), ADR-0070 (sources), ADR-0076 (rights per table), papaia Data handover (S-15, S-16)
informed: blocks, console, gateway and core maintainers
---

# Dashboards from blocks: filters, periods and states in the block runtime

## Context and problem statement

A block app can show key figures, three kinds of charts and tables. A dashboard needs more: a
choice that applies to everything on the screen, figures compared with a period before, data sets
side by side and a list that says which entries need attention. Until now this took a custom
block, which means code, a higher review effort and no help from the builder.

## Decision drivers

- Everyone can build it without code, and the reviewer sees what it does.
- Existing apps stay valid and look the same.
- No figure is silently wrong, and no state is shown by colour alone.
- The rights stay where they are: the gateway decides which rows a person gets.

## Considered options

1. Optional parts in the screens file, computed in the browser from rows the app may read anyway.
2. A query language in the screens file that the gateway runs.
3. Dashboards only from papaia Data.

## Decision outcome

Option 1.

- **The format grows, the version stays.** Every addition to `screens.v1.json` is optional. A file
  without them validates, derives and renders as before.
- **Charts** gain `area`, `donut`, `stacked_bar` and `horizontal_bar`, a field that splits the
  values into data sets (`series`, at most six, the rest is "other"; not for pie and donut),
  grouping by calendar period (`dateGroup`), the number of categories (`limit`) and `drill`, which
  sets the screen's filter by choosing a category. The table alternative shows all data sets and
  offers the same choice to the keyboard. Categories beyond the limit are summed up as "other". On a
  time axis and in line and area charts the latest values are kept instead, and the block says how
  many there are: old periods added up as "other" would read like one more period.
- **Key figures** gain a target, the direction that counts as better, a comparison and a small
  trend line. The comparison takes the current calendar period up to now against the previous one
  up to the same point in time, so that a month that has just begun is not compared with a whole
  one. Comparison and trend name their periods and ignore a filter on their own date field. A change is shown with sign and words. Without a value before, the block says that there is
  no comparison.
- **The filter block** changes one state per screen that is kept in memory only. It is not stored,
  not part of a link and not sent to the platform. It applies to the rows of every block of the
  screen that carry the field. A block whose rows do not carry it says that it is not filtered. A
  field can be filtered once per screen, because two controls for one state would contradict each
  other. A date range starts with a named range that moves with the calendar or with fixed dates.
- **The status block** shows entries with a state each. The first rule that matches decides. Every
  rule has a text, and every tone a shape of its own.
- **Limits are visible.** The runtime loads at most 2000 rows of an app table. The answer of a view
  or a tool is used in full; when it says that rows are missing (`truncated`, a token for the next
  page), or a table has more rows, every block that uses the source says so. The gateway sets
  `truncated` when a row limit of the permission shortens the answer of a tool.
- **One set of rules, two implementations.** The Python and the TypeScript validator run the same
  cases. A period needs a date, comparing sizes needs numbers, a start value fits its control.
  Types are only known for the app's own tables; for views and tools the block says at run time
  that a field does not fit.

A filter is a convenience, not a protection: the browser has already received the rows. What a
person may not see has to be kept back by the view, the rights of the table or the connection.

### Consequences

- Good, because a dashboard is reviewed like any other block app: no new permission, no new path
  to data.
- Good, because filter, drill-down and voice commands (ADR-0090) change the same state.
- Bad, because sums over more than 2000 rows are not possible in the browser. For those the source
  has to aggregate: a view, or a metric of papaia Data.
- Neutral, because a chosen filter is gone after a reload.

### Confirmation

`packages/core/tests/fixtures/screens` (cases 11, 56 to 59 and 64), run by
`packages/core/tests/test_screens.py` and `packages/blocks/test/shared-cases.test.ts`;
`packages/blocks/test/types.test.ts` compares the types with the schema;
`packages/blocks/test/env.test.ts` covers the filter state.

## Pros and cons of the other options

- Option 2 moves the limit of 2000 rows, but opens a second way to query data next to views, with
  its own rights check, limits and injection risks.
- Option 3 is the right place for metrics that several apps share, and stays possible (`data`
  sources). It does not help with the app's own tables and with installations without papaia Data.
