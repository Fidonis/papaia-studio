---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps), ADR-0070 (connector tools as sources), ADR-0088 (dashboards from blocks), ADR-0089 (display apps), ADR-0097 (value formats)
informed: console and blocks maintainers, authors
---

# A dashboard or display starts with its data

## Context and problem statement

"Dashboard" and "Display" on the start page created an app over a table of its own. For a display this
could never work: a display takes no input (ADR-0089) and no other app writes into its tables, so it
stayed empty for good. The same app came out of the fallback after a description and out of the template
gallery. For a dashboard, company data were not mentioned at all; they had to be found on the Data tab
after the first page had been built for something else. Separately, authors could not say that a number is
an amount, a share or a code.

## Decision drivers

- The preview shows the real fields from the first moment.
- No start path ends in an app that cannot work.
- Nothing is guessed that then looks like a fact: no invented field names, no silent formats.
- The rights of the author decide what can be chosen, and a refusal says why.
- Existing apps stay as they are.

## Considered options

1. Ask for the source on the start page, before anything is created.
2. Create the app as before and lead to the Data tab.
3. Let the assistant choose the source from the description.

## Decision outcome

Option 1. Option 2 keeps the wrong first page. Option 3 depends on a model that not every installation has,
and a wrong choice is hard to notice.

- **Three ways.** A reading function of a connected system, a data view, or a table of the app itself with
  a form. The question appears after the tile; nothing is created before the last click.
- **What a source needs is asked at once**: the list, when a function answers with several; every required
  argument as a fixed value; every required parameter of a view as a fixed value or an attribute of the
  signed-in person. A function that requires anything other than text, a number or yes/no cannot be chosen.
  The values can be changed on the Data tab.
- **The first page follows from the types of the fields**: number of entries, a sum over the first number, a chart
  over the first choice or short text, a trend over the first date, a list of at most six fields, and for a dashboard a
  filter. A name can only rule a field out: a customer number, a share or a rate is not added up, and nothing
  is grouped by the currency of the amounts. A field without a type is used in the list only. When the source does not describe its fields, the page holds the count and the
  list, and the app says so.
- **No display over a table of its own.** Whatever a start path produces (tile, description with and without the
  assistant, a draft from a chat, guided form, template) passes one function. A display that reads its own tables
  becomes an ordinary app with a page for entries, and the notice explains how to show it with **Show on
  screen**. The switch **Show only** in the workspace still allows it and keeps its warning, because the author
  may be about to connect company data.
- **Number formats** (`formats`, ADR-0097) are set per field on the Data tab, with a short choice next to the field in
  key figures, charts, tables and status lists. The builder proposes a format from the type and the words of the name,
  shows it as a proposal with an example and applies it only after a click. Names of codes, accounts and years get none, nor do
  hours, weights and other measures: "net" or "total" makes an amount only where no measure stands beside it. The kind
  percent makes 25 % of 0.25; whole numbers and columns of the app's own tables, where people type 25, get a number with
  the unit %.
  Removing a source removes the formats of fields no other source has; while a source does not describe its fields,
  all are kept.

### Consequences

- Good, because the first preview already has the structure of the real data.
- Good, because an empty display on a wall can no longer come from the start page.
- Bad, because a dashboard takes two clicks more than before.
- Bad, because an ordinary app on a screen keeps its buttons (ADR-0089). The guide says so.
- Neutral, because words of names in other languages than German and English lead to no proposal.

### Confirmation

`startSource.test.tsx` runs every start path and checks that none leaves a display over its own table, and that every
first page is valid and names only known fields. `valueFormats.test.tsx` covers proposals, examples, undo and removal.
