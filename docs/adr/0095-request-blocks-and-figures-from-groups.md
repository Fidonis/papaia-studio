---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps), ADR-0071 and ADR-0092 (papaia Flow as the person), ADR-0088 (dashboards from blocks), ADR-0089 (display apps)
informed: blocks, core, builder and console maintainers, authors, administrators
---

# Requests with approval from blocks, and figures only where groups can be combined

## Context and problem statement

A form, an approval and an answer for the person who asked is the first use of most departments. The
`workflow` block existed, but the palette hid it, its fields were written by hand, and after sending
only a number remained. Separately, key figures and charts added up every figure of papaia Data, also
averages and numbers of different values, and showed wrong numbers without a sign.

## Decision drivers

- An author needs neither code nor a configuration document.
- "Rejected" must never read "completed", and an unknown state must be said, not guessed.
- Enabling a process stays a decision of two administrators.
- No figure is better than a wrong one.
- Screens files of released apps stay valid and unchanged; a missing Flow is a quiet state.

## Considered options

1. Extend the `workflow` block, add a block `requests`, and derive the combination rule from the
   aggregate that Data sends.
2. Embed Flow's own form and run list in the app frame.
3. Forbid splitting Data metrics that cannot be added up.

## Decision outcome

Option 1. Option 2 would put another module's page and session into the sandbox. Option 3 would also
forbid what is right: an average per region is a correct chart.

- **Fields come from the process.** The builder takes them over from Flow's input schema (`boolean`
  and `choice` are new field types, at most 50 fields). Authors edit texts only. When the process changes,
  the builder offers to take it over again and keeps the labels.
- **A block names a target, also before it exists.** For a process that is not enabled the block carries
  the name the proposal suggests (the workflow name in lower case). When the administration keeps it,
  the finished app works without a further change; otherwise the builder offers the new name.
- **State.** After sending, the block asks for the state every 5 seconds in the first minute, then every
  15, for at most 10 minutes and only while the page is visible. `requests` lists the person's own runs with
  a refresh button. Both name a state in words and shape; anything they do not know is "not available".
- **Rights.** Both blocks derive one `{kind: egress, channel: flow, targets}`. A display app refuses both:
  everyone in front of the screen would see one person's requests.
- **The proposal** from the administration page goes through the existing configuration route without `url`
  and `connector`. The page adds no way around the second administrator.
- **Figures of Data.** `sum` and `count` add up, `min` and `max` choose, everything else, also an aggregate
  this version does not know, is shown per group or not at all. An `aggregate` in the block that
  contradicts the metric is treated alike. Pie, ring and stacked bars need figures that add up.
- **A refused selection** (`data_selection`) has its own text without "Try again".

### Consequences

- Good, because the release story "ask, decide, see the answer" needs no code.
- Good, because a wrong total from averages can no longer appear.
- Bad, because an app that showed such a total now shows a sentence instead of a number. That is intended.
- Neutral, because apps with an older vendored runtime keep the old behaviour until they are published again.

### Confirmation

`packages/core/tests/fixtures/screens` holds the cases both implementations run. `data-figures.test.ts`
covers every aggregate with one and two dimensions, a page filter and "Other"; `requests.test.ts` the
states; `processes.test.tsx` and `flowTargets.test.tsx` the builder and the proposal.
