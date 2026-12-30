---
status: proposed
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0091 (Studio for other modules), ADR-0092, ADR-0104 (entries handed over, assigned entries), ADR-0072 (assistant calls)
informed: papaia-flow maintainers, authors of apps with assigned entries, administrators, operators
---

# Dispatching orders with papaia Flow: confirmations go on, runs assign, notes come back

## Context and problem statement

ADR-0104 lets a dispatcher give an order to a driver, who confirms it on the phone, accepted and done. What
follows still needed paper or a phone call: dispatch learns "done" only by looking at the list, a workflow that
plans the day cannot give an order to a driver, and a driver who started a run reads only "approved" or
"rejected", never what the workflow has to say.

Three gaps, then:

1. A confirmation of an assigned entry reaches no process.
2. A workflow cannot assign an entry or take it back.
3. Studio shows the state and the decision of a person's own run, not what the run returns.

## Decision drivers

- The guarantees of ADR-0104 hold for every hand-over: one start per confirmation, never lost, state in the row,
  the run belongs to the person.
- A workflow has no more rights in an app than the person it acts for, and goes through the same checks as the
  console: decision, grant `assign`, row scope, rule against writing down, trail, the driver's task.
- No new way around grants, row scopes, class rules, four-eyes or audit.
- Nothing speculative: Studio uses what Flow returns today and says plainly what Flow still needs.

## Considered options

For the confirmation:

1. The app calls `flow.submit` after the confirmation.
2. The gateway hands the confirmation over inside the confirming `store.update`, with its state in the row.

For the assignment:

1. A step of the run calls an MCP tool of Studio.
2. A REST route of the gateway, declared as an operation of `studio.api`, called with the person's token of the run.
3. Flow starts an app frame that calls `store.assign`.

For the result of a run:

1. Studio reads `output` of the run view.
2. Studio reads `notes` of the run view (Flow ADR 0187), only when Flow shows the payload in full.
3. Studio waits for workflow-level outputs.

## Decision outcome

Option 2, option 2 and option 2.

### A confirmation goes on to a process

- `assignment.handover` declares, per confirmation step (a DATETIME column of `confirm`), a start target, the
  names of the process mapped to columns and optionally a field for the entry's address and the screen it
  opens. Photos and JSON columns are not handed over; the link leads to them. The start target must be a
  declared flow egress target, and the builder adds it by itself. A new or changed hand-over is a change of
  kind `handover` and needs a review (table tier).
- The confirming `store.update` marks the step in the new system column `_step_flow` (`{column: mark}`) in
  the same statement, and only when the column was empty and the row is assigned to the writer. Somebody else
  filling the column, the dispatcher too, starts nothing.
- After the write the gateway runs a nested `flow.submit` per marked step, as the confirming person, with its
  own decision and audit. The key for Flow is derived from tenant, app, table, row, step, target, person and
  the time of the assignment: each confirmation after a new assignment is a start of its own, a repeat of the
  same one never is. Claim, `sent` before the request, settle, a repeat within 23 hours: all as in ADR-0104.
- The answer of the update carries `handovers`; a confirmation Flow did not get stays `open`, and the list of
  the person shows "Hand over" (`flow.submitStep`). After a model answer the dialog of ADR-0104 applies.
- `store.assignments` shows per step `open`, `unclear` or `submitted`, and "you" or "somebody else", never whose
  run it is. For the person who confirmed, a step Flow got is read back from Flow as that person, the way
  `flow.entries` reads the runs of a form: the state of the run now (`running`, `waiting`, `approved`,
  `rejected`, `completed`, `ended`, or `unknown` while Flow does not answer), its decision and its notes,
  under the same label. Nobody else's run is read; for them the step stays `submitted`. Neither is a run whose
  label is above the person's own clearance (a target without a ceiling counts as the class of a Flow step,
  `personal`), and notes above it are left out: loading the list must not lift the frame above the driver, or
  their next confirmation would be a row they could not read back, which ADR-0104 refuses.

### A run assigns an entry

- `POST /api/v1/apps/{app}/tables/{table}/entries/{entry}/assignment` with `{"person": <subject>|null,
  "data_class": <class of the run>}` is the gateway's own route, registered before the API proxy. The catalog
  entry `studio.api` declares it as `assign_entry` (`effect: write`, `retry: idempotent`).
- Only the person's exchanged token of a run is taken: signature, issuer, exactly the audience
  `papaia-studio`, `azp` `flow-engine`, no `client_id` (a service account of Flow has no grant in an app), a
  short lifetime, and groups in the token. The groups of an older console sign-in, which the task routes fall
  back to, are not used for a right to assign.
- The call is `store.assign` on the channel `flow`: a transient session that is never stored, the release in
  force for that person (`release=current` at the control plane, with the same visibility rules; the shell
  cannot ask for it), a fresh frame
  raised to the run's class, then the code the console uses. A repeat changes nothing, so the
  `Idempotency-Key` header needs no memory.
- The driver learns it from their tasks; ADR-0104 has no mail notice for assignments, and this ADR adds none.

### What a run says comes back

- `output` of Flow's run view is the engine's own summary, not a business result. Flow has no workflow-level
  outputs. A workflow's `notes` (up to ten templated texts of up to 1000 characters) are rendered at the end and
  returned as payload: in full to the person who started the run, redacted or withheld for everybody else.
- Studio passes them on in `flow.run`, `flow.runs`, `flow.entries` and `store.assignments` only for the person's own runs and only
  when `payload_view` is `full`: plain text, names as Flow allows them, control characters dropped. They are
  content of the run, so the frame is raised to the start target's ceiling (without one, to the installation's
  `egress_max_class`), not to the capped class of a state. The blocks show them as text under the state.

### What Flow still needs

The Studio side of the assignment is complete and tested. A workflow cannot call it yet, because Flow (release
0.4.0):

1. turns catalog operations into steps that always call MCP `tools/call`; `via: rest`, `method` and `path` are
   ignored. Flow needs to execute `via: rest` operations: method, path with `{name}` placeholders filled from the
   input, the remaining input as JSON body.
2. takes the address of a link from `FLOW_LINK_SERVERS` set by hand. It should take `address` from the catalog.
3. sends `Idempotency-Key` only from `flow:` sections. Catalog steps should send it as well (`<run>:<step>:<attempt>`).
4. gets a person token for a catalog step only when the entry's `azp` names `flow-engine` (Flow ADR 0196). The
   operator confirms the pairing `flow-engine` → `papaia-studio` with `w`; the exchanged token must carry the
   person's groups.
5. needs the app's slug, the table and the entry id in the workflow. The hand-over's link field has the form
   `<studio>/a/<slug>/<screen>/<id>`; either a function in Flow's expressions takes it apart, or the
   hand-over declares the three as fields of their own.
6. must put the run's `data_class` into the body itself, never a value the workflow author writes: the route
   starts the frame from it, so a lower value would weaken the rule against writing down.

### Consequences

- Good: "done" reaches dispatch without anybody looking, exactly once, as the driver.
- Good: a planning workflow can give orders to drivers, with no more rights than its person.
- Good: the driver reads what the workflow has to say about their confirmation.
- Bad: the run route works only once Flow calls REST operations; until then it is unused and answers
  `403` to everything but a person token of `flow-engine`.
- Bad: a run whose start target has no ceiling raises the frame to the installation's egress ceiling once it
  shows notes.
- Bad: the class of the run in the body is stated by Flow; Studio cannot check it. A wrong value can only
  lower the frame's starting point, never widen a right: grant, row scope and the table's class still decide.
- Neutral: one more system column, `_step_flow`, added like `_flow`; there is no numbered migration.

### Confirmation

`services/gateway/tests/test_step_handover.py` runs the confirmation against PostgreSQL and the Flow stand-in:
once as the driver, the dispatcher starts nothing, Flow down, answer lost, a new assignment, a model answer;
and the run route: assign and take back as the dispatcher, a driver's run refused, a person who cannot do the
work, every wrong token, the route off without the channel. `test_flow_seam.py` covers the notes and their class,
`test_consumer_contracts.py` the release in force, `packages/core/tests/test_step_handover.py` manifest and
review, `packages/blocks` and `packages/sdk` what the person reads.

## Pros and cons of the options

### Confirmation: the app calls `flow.submit`

- Good, because nothing new is needed in the update.
- Bad, because a phone that goes offline between the two calls loses the hand-over, and every app repeats the logic.

### Assignment: an MCP tool

- Good, because Flow calls MCP tools today.
- Bad, because Studio has no MCP server for persons of other modules and would need a second channel with
  its own token rules for the same check.

### Assignment: an app frame started by Flow

- Bad, because a frame is a browser session; a run has none.

### Result: `output`, or waiting for outputs

- `output` names the engine's outcome, which Studio already reads as the decision. Waiting leaves the driver
  without an answer although Flow returns notes today.
