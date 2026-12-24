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
  values into data sets (`series`, at most six, the rest is "other"; not for pie and donut; stacked
  bars take no averages, because their height would be a sum of averages),
  grouping by calendar period (`dateGroup`), the number of categories (`limit`) and `drill`, which
  sets the screen's filter by choosing a category. The table alternative shows all data sets and
  offers the same choice to the keyboard. Categories beyond the limit are summed up as "other". On a
  time axis and in line and area charts the latest values are kept instead, and the block says how
  many there are: old periods added up as "other" would read like one more period. Counts and sums
  over time go on with 0 up to the current period, as the trend line does. Pie and donut name six
  slices at most, one per colour that can be told apart; the rest is "other". A value has the same
  colour in every chart of the app, and lines also differ by sign and pattern.
- **Key figures** gain a target, the direction that counts as better, a comparison and a small
  trend line. The comparison takes the current calendar period up to now against the previous one
  up to the same point in time, so that a month that has just begun is not compared with a whole
  one. Dates without a time cannot be cut at the hour: compared by day, both values are shown, with
  "yesterday (whole day)" and without a verdict; for longer periods a day counts in full on both
  sides. Comparison and trend name their periods and ignore a filter on their own date field. A
  change is shown with sign and words and begins with its period, because the large figure counts
  all of them. Without a value before, the block says that there is no comparison; from a source
  that was cut it makes none.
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
- **The list in the answer of a tool** is the one the source names (`rows`). Without a name it is
  the result itself, its `rows`, or the only list the answer wraps. An answer with several lists is
  never counted as one entry; the block says that the list is not known. The marks for missing rows
  are read next to the list and at every level above it.
- **The time of the figures** is that of the oldest one shown, also after a single block was read
  again.
- **Values can have names.** `labels` at the top level says per field what people read instead of a
  stored value (`paid`). It changes the display in tables, charts, filters and status lists, never the
  data. A status rule with `eq` shows its text without the value next to it.
- **Numbers are typed in the notation of the language.** "2.400" is 2400 in German and 2.4 in
  English; what is not certain is refused, not guessed.
- **Table pages follow the ids.** Without an order of its own, a page of the store starts behind the last
  row of the page before, so that entries added meanwhile neither repeat nor hide another one.
- **Small groups.** The answer of an aggregating view always carries `meta.small_groups_hidden`, and
  the block says that groups may be missing. The mark does not depend on the data, so it does not
  tell that a small group exists.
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
  has to aggregate: a view, or a metric of papaia Data. For app tables the gateway does it since
  [ADR-0096](0096-figures-over-a-whole-app-table.md).
- Neutral, because a chosen filter is gone after a reload.
- Neutral, because the 2000 loaded rows of a longer table are not the latest ones: the store knows no
  order by time without a date column. Changed by ADR-0096: the latest rows are loaded.

### Confirmation

`packages/core/tests/fixtures/screens` (cases 11, 15, 56 to 59, 64 and 71), run by
`packages/core/tests/test_screens.py` and `packages/blocks/test/shared-cases.test.ts`;
`packages/blocks/test/types.test.ts` compares the types with the schema;
`packages/blocks/test/env.test.ts` covers the filter state,
`packages/blocks/test/honest-figures.test.ts` the figures that could be wrong without notice, and
`packages/blocks/test/colours.test.ts` contrast and signs.

## Pros and cons of the other options

- Option 2 moves the limit of 2000 rows, but opens a second way to query data next to views, with
  its own rights check, limits and injection risks.
- Option 3 is the right place for metrics that several apps share, and stays possible (`data`
  sources). It does not help with the app's own tables and with installations without papaia Data.
