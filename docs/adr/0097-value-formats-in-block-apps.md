---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps), ADR-0070 (sources), ADR-0088 (dashboards from blocks), ADR-0095 (figures from groups), ADR-0096 (figures over a whole table)
informed: blocks, core, builder and console maintainers, app authors
---

# Value formats in block apps

## Context and problem statement

The block runtime guesses from a value how to write it. A number, a date and a decimal that arrives as
text are recognised. What a number means is not: 26455.43 can be euros, kilograms or a share, and 1067
can be an amount or a postcode. Only a key figure could be given a currency or a unit, for itself alone. The
same amount therefore reads "26.455,43 €" in one block and "26.455,43" in the next, and some systems send
nine places, so that a price reads "19.000000000".

## Decision drivers

- Authors say once what a number is, and every block follows.
- The data stay as they are: filters, sums and files work with the stored value.
- A code is never turned into a number by a guess.
- Existing files stay valid and look the same.
- The builder and the check pipeline know what is allowed, in both implementations.

## Considered options

1. `formats` at the top level of the screens file, by field name, like `labels`.
2. A format in every block that shows the field.
3. A format at the column of an app table and in the description of a view.
4. Better guessing from field names at run time.

## Decision outcome

Option 1. A field has one meaning in an app, and `labels` already works this way. Option 2 would repeat
the setting in every block, and forget it in one. Option 3 does not reach tools and Data, and a view belongs
to the administration. Option 4 guesses; the builder may propose a format from the name, but the author
takes it over (ADR-0098).

```json
"formats": {
  "net": { "kind": "currency", "unit": "EUR", "decimals": 2 },
  "discount": { "kind": "percent" },
  "postcode": { "kind": "text" }
}
```

- **Kinds.** `number`, `integer`, `currency`, `percent` (a stored 0.25 is 25 %) and `text` (as stored, on
  the left). `unit` stands behind a number or an integer. For `currency` it is a code of three capital
  letters, default `EUR`. `decimals` goes from 0 to 6. Unit and decimals are refused where the kind has no
  use for them.
- **Where.** Table, chart (table, axis, readout and names of categories), filter options, status list,
  key figure, and the texts of the blocks documents, page and ask. A label of a value goes before the format.
  Links are never formatted.
- **Key figures** with a `format` or a `unit` of their own keep it. Counts take none: the number of
  invoices is no amount. The mean of whole numbers is shown with decimals. A share changes by percentage
  points, as before.
- **What is no number stays.** An empty cell, a word or a truth value in a field with a format is shown as
  without one.
- **Files** hold the stored values. A format is for reading.
- **Without a format** a decimal that arrives as text is a number up to 12 places. At least two places are
  shown, zeros beyond them are dropped. Whole numbers sent as text stay text, because "01067" is a postcode.
- **The builder's assistant** sets a format only when name, type or description leave no doubt. When a field
  goes because its source does not return it, its format goes too.

A field name that occurs in two sources with different meanings gets one format for both. The author then has to
rename the field in a view, or do without.

### Consequences

- Good, because one setting changes every block, and a reviewer reads it in one place.
- Good, because nothing is derived from it: no permission, no table, no path to data.
- Bad, because two sources that use one field name for different things cannot be told apart.
- Neutral, because decimals sent as text now read "3,50" instead of "3,5" without any setting.
- Neutral, because apps with an older vendored runtime refuse a file with `formats`; publishing the app again
  brings the runtime along.

### Confirmation

`packages/core/tests/fixtures/screens` (cases 77 to 79), run by `packages/core/tests/test_screens.py` and
`packages/blocks/test/shared-cases.test.ts`; `packages/blocks/test/types.test.ts` compares the types with the
schema; `packages/blocks/test/value-formats.test.ts` covers every kind in German and English and every block;
`services/gateway/tests/test_builder_screens.py` the format of a removed field.
