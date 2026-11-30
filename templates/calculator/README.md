# Template: calculator

Price calculation for one quote line: quantity × net unit price, discount,
VAT, gross total and early-payment discount. Runs entirely in the browser.

| | |
|---|---|
| Permissions | none |
| Risk tier as shipped | G |
| Target-value table | `tests/expectations.csv` (declared in `spec.tests.expectations`) |
| SDK calls | `user.me` (locale), `ui.copy`, `ui.setTitle` |

## Correctness

- `calc.js` is pure (no DOM) and computes in integer cents with `BigInt`, so
  there are no binary floating-point errors.
- Each step is rounded half up to whole cents, in the order documented in
  `calc.js`. The order matters for the result, so it is part of the contract.
- Input is accepted in the user's notation (`1.234,56` in German,
  `1,234.56` in English) and converted to a canonical decimal string first.

## Expectation table format

`tests/expectations.csv` is a plain CSV file with a header row:

- `case`: an identifier for the row;
- `in.<name>`: input passed to `calculate()` as a canonical decimal string;
- `expect.<name>`: the value `calculate()` must return for `<name>`, compared
  as a string.

The template test suite (`tests/e2e/templates.unit.spec.ts`) runs every row
against `calc.js`. The reference values were computed independently with
decimal arithmetic. When a calculator is marked `report_relevant`, the table
is the evidence a reviewer checks, and the capability diff shows every change
to it.
