---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: connector administrators, data owners
informed: app authors through the builder, people using apps through the confirmation dialog
---

# Writes into connections are confirmed in the shell

## Context and problem statement

Apps may change data at a connection (set a tag in the document system, add an entry to a
collection, delete a draft), also apps built from blocks without code (STU-03). Protocol v1 had
no channel for a confirmation: deletes were refused (ADR-0016) and other writes went through
without one. A sandboxed app cannot be trusted to ask the person, and a write must reach the
source as the person, never as the app's author (STU-02, ISB-B24).

## Decision drivers

- Nothing is written before the person confirmed a dialog the app cannot draw or press
  (STU-03-A3, kit pattern 4; pattern 5 for deletes).
- The source decides about the person's rights and keeps its own refusal (STU-03-A2).
- Deleting functions stay locked until the administration releases them for apps (STU-03-A5).
- Writing actions are classified; reversible ones offer "Undo" for at least 10 s (PLT-72).

## Decision outcome

- **Declaration.** A connector carries `write_actions` (tool name to `effect`, `title`,
  `resource`, `undo`, `affects`), validated at the boundary and treated as a protected change
  (second person). A connection from the platform catalog takes `effect`, `title` and the
  object argument (`resource.id_field`) from the catalog; `undo` and `affects` are added by the
  connector administrator.
- **Release for apps.** The pinned access of a function is the administration's release. A
  function whose effect needs more access than pinned is not offered in the builder and is
  refused by the gateway (`write_not_enabled`). Pins default to `read`, so deletes are locked.
- **Confirmation.** A `data.call` of a writing function (pinned `write` or `delete`, or a
  declared write action) without a token ends with `confirmation_required` and, beside the
  error, the dialog's content (connection, function, object, class, affected) and a token sealed
  with the gateway's key: bound to session, app release, connector, function and the SHA-256 of
  the canonical arguments, valid 60 s, accepted once (shared once-only store). The shell's
  bridge keeps the token, shows the dialog outside the frame and repeats the call with the
  token in the new envelope field `confirm` (never in `params`). Channels without a shell
  (assistant) never write.
- **Receipt and undo.** A confirmed write answers with `receipt` beside `result`: time and
  decision id ("Ausgeführt am <Zeit>. Kennung: <id>"), and for a reversible action an undo
  token bound to the reversing function with the same arguments, valid for the kit's undo
  window (15 s). The bridge strips `receipt` and every token before the answer reaches the app.
- **Refusal at the source.** A writing call the source refuses ends with `downstream_denied`,
  module code `STUDIO-RIGHT-001`; the shell says "Dafür fehlt Ihnen das Recht in <Anbindung>".
- **Blocks.** A table block may carry one row `action` (label, connector, tool, access, undo,
  arguments from row fields or fixed values). The derived manifest declares one tool permission
  per connector and access; a new write action is a permission change and needs a new review
  (STU-03-A4).
- **Classes.** `ui/write-actions.yaml` lists the classes; delete is final, a write with undo is
  reversible, every other write affects others.

### Consequences

- Good: no app, author or script inside the sandbox can write without the person's dialog;
  replaying or retargeting a confirmation fails.
- Good: deletes through apps become possible, but only after an explicit release.
- Bad: every write costs one more round trip to the gateway.
- Neutral: the audit row of each write with the correlation id follows in STUDIO-008; the decision
  log already records both calls.

## Amendment 2026-12-25: the dialog shows what is sent

The dialog named connection, function and object. An amount, an account or a text stands in another argument, and the
row action that fills it is chosen by the app. The answer now carries every argument of the call (`details`), up to 20
of them with up to 300 characters each. What does not fit is counted, per value and for the whole list, and the dialog
says so. The capability diff compares the arguments of a row action as well
([ADR-0104](0104-entries-handed-over-to-a-process.md)).
