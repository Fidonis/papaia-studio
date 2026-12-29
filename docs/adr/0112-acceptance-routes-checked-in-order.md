---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps), ADR-0082 (model output is data), ADR-0103 (documents read by a model and checked by rules)
informed: blocks, console and gateway maintainers, app builders, people who accept material on the strength of a laboratory report
---

# Acceptance routes checked in order

## Context and problem statement

A company that takes in mineral waste (excavated soil, rubble) receives a laboratory report with each load or
lot: twenty to forty parameters, each with a value and a unit. What it wants to know is not "within the limits or
not" but **where the material may go**: into its own recycling, into the backfilling of its own pit, onto its own
landfill, or to somebody else's landfill at a price. Each of these routes has its own limit for each parameter,
and the routes have an order: the first one that takes the material is the one to use.

The block `document` (ADR-0103) reads such a report into fields, and its limits give one traffic light from rules
where the first match decides. That cannot say which route fits, nor why the better route did not. Forty
parameters with a unit each also do not fit into forty fields. How does an app name the route, without ever
naming one by mistake, and how does it read a report this long?

## Decision drivers

- No route is named by mistake. A missing or unconfirmed value, or another unit, never leads to a route.
- A better route is never skipped because one of its values is unknown.
- The result says why: which values rule out the better routes, and which limit decides.
- A qualified person decides on acceptance. The app proposes; it accepts nothing.
- The author enters routes and limits without a developer, in the simple builder.
- The same rules as ADR-0103: units compared, never converted; a value the copied text does not confirm decides
  nothing until a person confirms it.
- A laboratory report with up to about forty parameters can be read.

## Considered options

1. **Routes as a setting of the document block**, each with a limit per parameter; a check that walks the routes in
   order. Parameters stay fields of their own.
2. **The limits of ADR-0103 with more tones**, one rule per route and parameter.
3. **A parameter table** read by the model (name, value, unit per row) instead of fields, matched by name to the
   limits.
4. **The model proposes the route.**

## Decision outcome

Option 1, with one field per parameter and a higher limit of fields per reading.

**Format.** A document block gets `routes: {title?, routes: [...], resultColumn?, routeColumn?, reasonColumn?}`.
A route has `name`, `tone` (`good` for an own route, `warn` for one outside the company), an optional `price`
shown as written ("48 EUR/t") and `limits: [{field, max?, min?, unit?}]`. `max` and `min` are included. Up to eight
routes, best first. A block has either `limits` or `routes`, never both. Both validators refuse a route without
limits (it would take everything), a limit without a bound or with `min` above `max`, a field that is no number,
a field twice in one route, a route name twice, and a unit that cannot be compared: a limit carries a unit exactly
when its field has a `unitColumn`, and all limits of one field have the same unit.

**Check** (`packages/blocks/src/checks/routes.ts`). For each route in order, each limit is one of:

| State | When |
|---|---|
| holds | the value is confirmed, in the same unit, and within `min` and `max` |
| exceeded | the value is confirmed, in the same unit, and above `max` or below `min` |
| open | the value or its unit is missing, not a number, not confirmed, or the unit is another one |

- A route with one exceeded limit is **ruled out**, also while other values are open: that confirmed value alone
  keeps the material from this route. Ruling out only ever moves to a later route, which the author ranked lower.
- A route that is not ruled out and has an open limit **stops the check**. The result is `undecided`, with the
  missing values of that route. A later route is not named, because the better one might still fit.
- A route whose limits all hold **is named**. Its tone is the result: `good` or `warn`.
- When every route is ruled out the result is `bad` ("no route fits"); without routes it is `undecided`.
- Every parameter any route needs and that is missing or unconfirmed is listed once.

The confirmation of a value works as in ADR-0103: the button "Value is right" next to a value the text does not
confirm, also for a unit field a route depends on. A value below the detection limit ("< 0.1") is no value for the
gateway. The template asks to enter the limit of detection and to confirm it: for a highest value that is the
cautious reading, because the real value lies below it.

**Result on the screen and in the entry.** The box names the route or the state, the routes ruled out with the values
and limits that rule them out ("Recycling not possible: Lead 150 mg/kg above 100 mg/kg"), the values that decide for
the route found, its price, and the missing values. It always ends with the sentence that nothing is accepted
automatically and that a qualified employee compares and decides. The note next to the save button names the result
even for an own route: it is a proposal. Saving stores the state (`good`, `warn`, `bad`, `undecided`, the same
states as the limits), the name of the route, and the reasons, in the columns the author chose.

**Long reports.** A field per parameter keeps what ADR-0103 gives each value: the comparison with the copied text,
the mark, the button to confirm it, and a column of its own. A table of rows would need a new form of answer and
matching names to limits ("Pb", "Blei", "Lead"), which is a new way to be wrong without anybody noticing. Instead
`document.read` now takes up to **56 fields** (before 40), in the block format, the SDK and the gateway alike. With a
unit field each, that is about 25 parameters next to a few fields such as the report number; several numbers may share
one unit field when the report prints one unit for all of them, which allows more than forty. A shared unit field is only
right if every number it serves is printed in that unit; the guide says so. 56 keeps a table with all fields, pages,
text and result inside the 64 columns a table may have.

**Template.** "Check acceptance of mineral waste" reads thirteen parameters (arsenic, lead, cadmium, chromium,
copper, nickel, mercury, zinc, PAH, EOX, hydrocarbons C10–C40, pH, conductivity), each number with a unit field of its
own, and comes with four routes. Unlike the template for laboratory values, which ADR-0103 delivers without limits,
this one carries **example limits**: a list of routes without values shows nothing. The values are made up and
deliberately match no regulation. The screen says above the block that they are examples and not legal values and have
to be replaced before anybody relies on them; the title of the result reads "Acceptance route (example values)" and the
price "Example: 48 EUR/t". This is a deliberate departure from "no limits are delivered, not even as examples", for this
template only.

**Builder.** The switch "Acceptance routes" adds the three columns and starts without a route. "Add route" copies the
limits of the route before it, so that the author only changes values; the first route starts with a limit that lets
nothing above 0 through. The unit of a parameter is entered once for all routes. The explanation of the order is behind
"How is it checked?" and not on the page all the time.

**Review.** Routes decide like limits do, so a change of a route, a limit, a price or a result column of a version
needs a review (`reviewed_screen_facts`, `rule` `<block>:routes`); the title is looks.

**Build helper.** The description of the block format for the build helper names `routes` and that only routes and values
the author names are taken.

### Consequences

- Good, because the result can be repeated from the stored values and explains itself.
- Good, because an unknown value can never lead to a route, nor push a material past a better route.
- Good, because it is one setting of the block that reads any paper: other routes, other parameters, other industries.
- Bad, because thirty fields are a long form. The person compares them with the report anyway; the order of the
  fields follows the report.
- Bad, because a copying error is a checking error, as in ADR-0103. A value the model misreads and the text happens to
  hold passes the comparison with the text; only the person notices it.
- Bad, because an answer for fifty fields and several pages of copied text may reach the token limit of the reading.
  That is no reading, and the app says so; `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` has to be raised for long reports.
- Neutral, because limits with a lower bound (pH) and values below the detection limit cannot be decided from "< x":
  such a value stays open until a person enters one.
- Neutral, because the template's example values must be replaced by a qualified person. Nothing in the app can tell
  whether that happened.

### Confirmation

- Check: `packages/blocks/test/routes.test.ts` (order, ruling out, open routes, units, bounds, no route).
- Block: `packages/blocks/test/document.test.ts` (screen, confirmation, saving, both templates' texts, a full report
  of the template).
- Format: `packages/core/tests/fixtures/screens/87-invalid-document-routes.json` for both validators, `types.test.ts`;
  review: `packages/core/tests/test_diff_covers_manifest.py`.
- Builder: `apps/console/test/features/documentBlock.test.tsx`.
- Limit of fields: `services/gateway/tests/test_documents.py`, `packages/sdk/test/document.test.ts`.

## Pros and cons of the other options

- Option 2 needs no new format, but four routes of thirteen parameters are fifty-two rules in one list, the first match
  cannot express "all limits of this route hold", and the reason would name one rule instead of the route.
- Option 3 reads any number of parameters, but every value loses its own place, mark and confirmation, and a name the
  model writes differently would silently match no limit.
- Option 4 cannot be explained or reproduced, and a sentence in the report could change it.
