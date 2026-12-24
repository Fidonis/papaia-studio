---
status: proposed
date: 2026-11-23
decision-makers: papaia Studio maintainers
consulted: ADR-0020 (frames), ADR-0066 (Flow task list), ADR-0071 (apps start Flow workflows)
informed: papaia-flow maintainers
---

# Apps serve Flow steps and read the state of their own runs

## Context and problem statement

ADR-0071 lets an app start a Flow run or send a signal as the person. Two parts of the
integration were left out: an app could not show the state of a run it started ("läuft",
"wartet auf Freigabe", "genehmigt", "abgelehnt"), and a Flow step could not be served by a
Studio app (a form or an approval rendered by an app instead of Flow's own console). Flow's
module relay offers the routes for both (`GET /api/v1/runs/{run}`, `GET /api/v1/tasks/{task}`,
`POST /api/v1/tasks/{task}/decision`, `POST /api/v1/tasks/{task}/form`) and requires an
`Idempotency-Key` on every write.

## Decision drivers

- Flow decides who is assigned and who may see a run; Studio never decides it, but it must not
  let an app reach further than the person's own runs and the one task the app was opened for.
- A second submission (second tab, resend) must not decide twice and must say "already done".
- An app must not be able to switch its frame to another task.
- The step's input is data that leaves Flow; it needs a label like every other source.

## Decision outcome

- **Run state** (`flow.run`): the app names a declared `flow` start target and a run id. The
  gateway reads the run with the person's token (audience `flow`) and answers only when Flow
  names the person as `started_by` and the run belongs to the target's workflow; anything else
  is `not_found` without data. The answer is `run_id`, Flow's `state` and a plain `status`.
- **Start**: every start or signal carries `Idempotency-Key` (SHA-256 of session, app, release,
  scope and the envelope id, so a repeated envelope repeats the same start) and
  `X-Papaia-Origin-Label: Studio / <app>`. Flow's 422 is `invalid_params`
  (`flow_input_invalid`), 403/404 is `downstream_denied`.
- **Task reference**: Flow's step names the app in `app_ref` as `<slug>` or `<slug>:<n>`, `n`
  being the lowest release number that may serve it (Flow's step schema carries only
  `app_ref`, so the lowest release travels inside it).
- **Opening a task** (`/tasks/{task}` in the console, `GET /gw/v1/tasks/{task}`): the gateway
  asks Flow with the person's token; 403/404 is refused (`flow_task_not_assigned`) without any
  data. The answer names the app and the lowest release, never the input.
- **Frame bound to the task**: `POST /gw/v1/frames` takes `task_id`. The gateway asks Flow again,
  requires the task to name this app and the current release to meet the lowest number, and
  stores the task id with the frame (gateway migration 7). A killed app gets no frame; the task
  stays open in Flow.
- **Bridge**: `task.context` returns the step read only and raises the frame's label to
  `personal`; `task.complete` sends the decision, with form fields if there are any, or the form alone
  (a step of the kind `form` takes both, because Flow names every step with a form so) once with
  `Idempotency-Key: studio-task-<task>`. A task id other than the frame's is refused
  (`flow_task_foreign`, security event). A decided task, Flow's replay
  (`Idempotency-Replayed: true`) and Flow's "already decided" or "not open" are `conflict`
  (`flow_task_done`). The origin label names app and release, so Flow records which release
  decided. Form fields go to Flow only when the frame's label flows to `personal`.

### Consequences

- Good, because Flow stays the only judge of assignment and visibility, and Studio adds the
  narrower rules of an app (own runs, one task) on top.
- Good, because a repeated decision is answered from Flow's idempotency record, not from a copy
  in Studio.
- Bad, because the lowest release lives inside `app_ref`; a field of its own in Flow's step
  schema would be clearer (upstream proposal).
- Bad, because the step's input is labelled `personal` as a whole; Flow does not classify it.

### Amendment (ADR-0092)

What Flow really sends differs from what this record assumed, so four points changed:

- `app_ref` carries the app's id as its normal form (`<uuid>[:<n>]`); the slug keeps working.
- A decision stands in `output.decision`. `flow.run` answers it as `decision` next to `status`.
- `task.context` hands out the business values of the step, not its whole configuration.
- The key of a completion names the call (`studio-task-<task>-<call>`). The relay drops the header
  `Idempotency-Replayed`, so a fixed key would have shown a copy of the first answer as a new
  success. Flow itself refuses a second vote, and that refusal now reaches the person. A step that
  needs several votes answers "counted", not "completed".

### Confirmation

Gateway tests: run state of the person's own run and refusal of other people's runs and
workflows; idempotency key and origin on start; opening a task as the person, refusal without
data, app and release binding, killed app without a decision; context read only and label,
refusal of another task id, decision and form sent once, "already done" for replays and Flow's
codes, invalid completions not sent. SDK tests for the methods and bridge validation; console
tests for the task page.
