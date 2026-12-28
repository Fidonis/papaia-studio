---
status: accepted
date: 2026-12-24
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia core maintainers (memory, model gateway)
informed: operators through deploy/papaia-addon/README.md and the CHANGELOG
---

# An app may let the model use what the company keeps, when its manifest says so

## Context and problem statement

The core keeps short entries of the company and adds them to a model request of a module that
asks for it with `x-papaia-memory: company` (`Fidonis/papaia`, docs/memory.md, "Requests without
a person"). Apps ask models through `llm.chat`. Which of them may ask for the entries?

## Decision drivers

- Existing apps do not change.
- The entries do not reach people outside the company.
- The app itself cannot ask for them; a reviewer sees the decision.

## Considered options

1. Always, for every app
2. A setting of the installation
3. A field of the `llm` permission in the manifest

## Decision outcome

Chosen option 3, because only the author and the reviewers of an app know who reads its answers.

- `company_memory` (default `false`) on the `llm` permission. The gateway sends the header only
  for a model of such a permission; the parameters of `llm.chat` have no such field.
- A manifest with `company_memory` and any `egress` permission is invalid. The manifest names a
  channel and a target, not who reads there, so mail to colleagues is refused as well.
- Switching it on is a change of capability at tier T and needs a review; every employee can read
  the entries already.
- The gateway of the core adds entries up to `x-papaia-data-class`, which is the frame label of
  the call (ADR-0086). The answer therefore never holds more than the label the frame has.
- The builder does not send the header: it writes an app that others read later, and an entry
  would end up in its source.
- Reading a document into fields (ADR-0103) does not send it either: the fields are to say what
  the document says, not what the company knows.
- The comparison of versions lists every model that gets or loses the entries.

### Consequences

- The class of a request is the label of the frame. An app that read no data sends `public` and
  gets public entries only, and without `with_data` it always does.
- Studio never sees the entries, so its audit rows cannot name them.
- An app that serves a step of a workflow hands its result to Flow. Where the workflow sends it is
  not known here; the hint at the setting says that it is not for answers that go outside.
- A stand-alone Studio sends the header to its own backend, which ignores it.

### Confirmation

`services/gateway/tests/test_company_memory.py`, `packages/core/tests/test_company_memory.py`,
`apps/console/test/features/manifestForm.test.tsx`.
