# Studio and papaia Flow

Status: version 4 (ADR-0071, ADR-0077, ADR-0092, ADR-0104). Applies to papaia Studio from 0.3 and to the papaia
Flow API `/api/v1`. papaia Flow publishes its side as `contract/relay-routes.yaml`.

Apps start papaia Flow workflows and send them signals through an administrator-defined **egress
target** on the channel `flow`. The app names only the target; the target fixes the Flow API, the
workflow and, for signals, the one signal name. The call runs as the signed-in person.

## Administrator side

In the papaia stack one configuration document per workflow is enough. Studio finds Flow in the
platform catalog (entry `flow.runs`, audience `flow`; ADR-0091) and uses its address and its own
sign-in client for the token exchange. The target names neither (ADR-0092):

```yaml
apiVersion: papaia-studio/v1
kind: EgressTarget
metadata: {name: leave-request}
spec:
  channel: flow
  target: leave-request
  workflow: leave-request
  mode: start                                 # or: signal (then `signal:` is required)
  max_class: personal
  audience_groups: [staff]                    # optional reader clause, as for every target
```

An administrator approves it like every target (ADR-0035), a second one while four eyes are on (ADR-0106). Such targets work without
`PAPAIA_STUDIO_EGRESS_ENABLED`; that switch keeps governing webhooks, and setting it to `false`
explicitly closes this way out as well. Where the platform offers no Flow, a call is refused with
`flow_not_connected` and nothing is sent.

Authors see the workflows they may start in the builder and ask there to have one enabled. An open
request is listed for platform and connector administrators and is a task for the platform
administrators, who alone may decide it. It ends when a start target for the workflow is in force, when it
is declined with a reason, or after 90 days.

### Flow outside the platform catalog

A target may name another Flow. It then carries `url` and `connector`, always both, and needs a
connector document. Changes of both documents need the same approval:

1. A **connector** whose token exchange reaches Flow as the person. It needs no tools; only its
   `token_exchange` block is used. The Keycloak client of the gateway needs an audience mapper for
   `flow` (the default of `FLOW_OIDC_AUDIENCE`).

   ```yaml
   apiVersion: papaia-studio/v1
   kind: Connector
   metadata: {name: flow}
   spec:
     url: http://papaia-flow-api:8080/mcp          # not called for egress
     transport: streamable_http
     auth_mode: token_exchange
     audience: flow
     token_exchange:
       kind: rfc8693
       token_endpoint: ${OIDC_ISSUER}/protocol/openid-connect/token
       client_id: papaia-studio-gateway
       client_secret_ref: env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET
       audience: flow
     location: local
     processor_agreement: true
   ```

2. One **egress target** per workflow (start) or per workflow and signal (signal), sent as a
   configuration document to `PUT /api/v1/config/egress-targets/{name}`: the fields above plus

   ```yaml
     url: http://papaia-flow-api:8080           # Flow API base (module relay); http only for flow targets
     connector: flow
   ```

Existing targets of this form keep working unchanged.

The control plane refuses incomplete targets, also one with only one of `url` and `connector`
(`egress_flow_incomplete`), a `signal` on a start
target or a missing one on a signal target (`egress_flow_signal`), Flow fields on other channels
(`egress_flow_fields`) and plain `http` on webhook targets (`egress_url_https`). The host of a
target with `url` must be on `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` when that list is set.

## Network

Other modules reach papaia Flow only through its **module relay** (`flow-module-relay`), which
belongs to Flow's normal set of services. It answers as `papaia-flow-api:8080` on the external
network `${PAPAIA_PROJECT}-papaia-flow-modules` and forwards only the routes of its contract; every
other path, and every other query, is answered with 404. Studio's gateway calls:

| Route | For |
|---|---|
| `GET /api/v1/me/tasks`, `/summary` | the list of open tasks |
| `GET /api/v1/tasks/{task}` | a step served by an app |
| `POST /api/v1/tasks/{task}/decision`, `/form` | its decision or form |
| `GET /api/v1/workflows?startable=true&channel=studio` | the workflows the person may start, with their input schemas |
| `POST /api/v1/runs` | a start |
| `POST /api/v1/workflows/{name}/signals` | a signal |
| `GET /api/v1/runs/{run_id}` | the state of a run |

Only the gateway joins that network: as an add-on through the network its manifest names, stand-alone
through the overlay `deploy/compose/docker-compose.flow.yml`.

The scheme comes from the address of `flow.runs` in the platform catalog: `http` in the profile
`standard`, `https` under `kritis`, verified against the suite's `ca-bundle.crt` (see
`platform-pki.md`). The certificates alone do not switch the relay to TLS. A target with its own
`url` names the scheme the relay really serves.

The longest deputy period is the suite-wide `PAPAIA_DEPUTY_MAX_DAYS` (ADR-0074); papaia Flow reads
the same variable, so both modules allow the same periods.

## App side

Manifest permission, derived automatically for block apps with a `workflow` block:

```yaml
permissions:
  - {kind: egress, channel: flow, targets: [leave-request]}
```

SDK (`@papaia-studio/sdk`):

```ts
const run = await studio.flow.start("leave-request", { days: 3 });       // {delivered, runId?, state?}
const woke = await studio.flow.signal("leave-approved", "req-7", {});     // {delivered, woken?}
const state = await studio.flow.run("leave-request", run.runId);          // {runId, state, status, decision?}
const mine = await studio.flow.runs("leave-request");                     // [{runId, startedAt, status, decision?}]
```

The first two are `egress.send` calls with `channel: "flow"`. The bridge accepts only a target name and a
JSON object; a signal payload carries exactly `correlation` (1 to 512 characters) and an optional
`payload` object.

## Gateway behaviour

In order, before anything leaves the platform:

1. scope `egress:flow/<target>` approved for the release, kill switches, policy decision;
2. the target is in the tenant's allowlist; the frame's data label is at most `max_class` and its
   reader clauses fit `audience_groups` (`ifc_egress_label`, `ifc_egress_restricted`,
   `ifc_egress_target`);
3. the target has an address and a connector with a token exchange, and the host passes the
   outbound allowlist; or it has neither, and the platform offers Flow (`flow_not_connected`
   otherwise);
4. the person's token is exchanged for Flow's audience (RFC 8693);
5. start: `POST {url}/api/v1/runs` with `{workflow, input}`;
   signal: `POST {url}/api/v1/workflows/{workflow}/signals` with `{signal, correlation, payload}`.

Flow records the person as `started_by`. Studio sends no app or user ids in the body. The request
id travels in `X-Request-Id`, the correlation id in `X-Papaia-Correlation-Id`: it is the one of
Studio's audit row for the same call, so both sides can be read together. Of Flow's answer the app receives only `run_id` and `state` (start)
or `woken` (signal), each type- and pattern-checked; everything else is dropped.

**Refusals.** Studio reads the code of Flow's problem document, never its texts, and answers with
a reason of its own in German and English:

| Flow | Reason | Protocol code |
|---|---|---|
| `FLOW-DELEGATION-REQUIRED` | `flow_delegation_required` | `downstream_denied` |
| `FLOW-RUN-NO-START-TRIGGER`, `FLOW-API-NOT-ACTIVE` | `flow_not_startable` | `downstream_denied` |
| `FLOW-QUOTA-RUNS-EXCEEDED`, `FLOW-QUOTA-CONCURRENT-EXCEEDED` | `flow_quota`, with `retry_after` | `quota_exceeded` |
| `FLOW-RUN-INPUT-INVALID`, `FLOW-FORM-INVALID` | `flow_input_invalid`, with `fields` | `invalid_params` |
| `FLOW-APPROVAL-SELF` | `flow_task_self_approval` | `user_forbidden` |
| `FLOW-APPROVAL-STALE` | `flow_task_changed` | `conflict` |
| status `401` | `flow_sign_in_again` | `downstream_denied` |
| no address or stopped, or the identity provider issues no token for Flow | `flow_not_connected` | `method_not_allowed` for an app without Flow, else `unavailable` |

Any other code keeps the mapping of its status: `403`/`404` is `downstream_denied` for a start and
`flow_task_not_assigned` for a task, `422` is `invalid_params`, everything else `unavailable` with
`retry_after`. `fields` holds at most 50 entries `{field, rule, min?, max?}`; `field` is a name the
app sent or the step's form has, and empty for anything else; `rule` is one of `required`, `type`,
`range`, `length`, `date`, `choice`, `unknown`, `invalid`.

## Run state and Studio apps as Flow steps (ADR-0077, ADR-0092)

Every start and signal carries `Idempotency-Key` and `X-Papaia-Origin-Label: Studio / <app>`. The
key belongs to one call of one loaded app document: the same envelope sent twice repeats the start,
a call after a reload never does.

A start that belongs to a stored entry (below) has a key of its own instead: it is derived from tenant,
app, table, row and target, so every repeat for the same entry carries the same one.

**Origin label.** Flow's relay accepts the label as one line of 1 to 120 characters without
control characters, and HTTP header values travel as ASCII. Studio therefore sends printable
ASCII only, and Flow shows the value as sent; neither side decodes it:

- the app name is folded to ASCII (`ä` `ö` `ü` `ß` become `ae` `oe` `ue` `ss`, other accents are
  dropped, control characters and line breaks become single spaces); a name with nothing left
  gives the app's slug;
- a label that would exceed 120 characters has its app name shortened with `...`; the release id
  of a decision (`Studio / <app> (<release>)`) is kept, so the deciding release stays readable.

Example: the app "Anträge für Einkauf" starts runs as `Studio / Antraege fuer Einkauf`.

Run ids are Flow's integer run ids (`^[0-9]{1,18}$`), like task ids; anything else is refused
with `invalid_params` before Flow is called.

**Run state.** `studio.flow.run(target, runId)` (`flow.run`) reads `GET {url}/api/v1/runs/{run}`
as the person. Only a run that Flow names as started by the person (`started_by`, compared with the
person id and the subject) and that belongs to the target's workflow is answered, with `run_id`,
Flow's `state`, `status` (`running`, `waiting`, `approved`, `rejected`, `completed`, `ended`) and,
once a decision is made, `decision`; anything else is `not_found` (`flow_run_not_found`). The
decision is `output.decision` of the last approval step, `output.outcome` for an older Flow, or the
`outcome` of the last entry in `decisions` where the person may not see the output. Only a word of
at most 64 characters is taken; names, comments and `decided_by` never leave the gateway.

**Own runs.** `studio.flow.runs(target)` (`flow.runs`) lists the runs the person started from this
app and target, newest first, at most 20. The control plane keeps run id, app, target, person and
time for 90 days; the state of each run is read from Flow as the person on every call. A run
without an answer has the status `unknown`. The rights are those of `flow.run`; shared terminals and
apps without the target are refused.

**Entries (ADR-0104).** A form can save a row and start a process with it in one step
(`store.insert` with `process`), and `flow.submit` starts it later. What Studio relies on in Flow:

- `POST /api/v1/runs` with the same `Idempotency-Key`, person and body answers with the first run for 24
  hours; the same key with another body is `FLOW-API-IDEMPOTENCY-KEY-REUSED`; a failed request leaves no key.
  Studio repeats an unanswered start for 23 hours with the stored input, and never after that.
- Rights and quotas are checked before the key. A refusal of a *repeat* therefore does not prove that the first
  start failed: the entry stays "unclear". `FLOW-RUN-INPUT-INVALID` does prove it.
- The input holds text, number, whole number, date (`YYYY-MM-DD`) and yes/no. Flow has no field for a file: a
  photo is left out, and a text field can take the address of the entry
  (`https://<studio>/a/<app>/<page>/<entry>`). It opens nothing by itself: Studio asks for the sign-in, and
  shows the entry and its photo only to people with a right to read the entry.

The state of the hand-over stands in the entry (system column `_flow`): target, time, run id, and the input as
long as no answer came. It is deleted with the entry and is no part of what the app or an export sees.

**Label.** An answer of `flow.run`, and one of `flow.runs` that is not empty, raises the frame's label to the
target's `max_class`, at least `internal` and at most `personal` (`personal` for a target without one). What
became of a sick note therefore no longer leaves through a target for internal data, while the form of the
same target still sends. A target with `max_class: public` takes nothing more in that frame: give a target
whose runs are listed at least `internal`.

**Studio app as a step.** A Flow approval or form step names the app in `studio_app.app_ref`. The
normal form is the app's id, `<uuid>` or `<uuid>:<n>`, where `n` is the lowest release number that
may serve the step; Flow's editor stores the id, which stays when an app is renamed. `<slug>` and
`<slug>:<n>` keep working. A value that reads as an id is only compared with the app's id. The
task links to `/tasks/{task}` in the Studio console (target `studio:task`). The gateway uses the
platform's Flow, or the settings `PAPAIA_STUDIO_FLOW_*` where they are set:

1. `GET /gw/v1/tasks/{task}`: Flow's `GET /api/v1/tasks/{task}` as the person; not assigned
   (`403`/`404` from Flow) is refused with `flow_task_not_assigned` and no data; a missing, stopped or
   unpaired Flow answers `503` with `flow_not_connected`. The answer names
   `app_ref` (id or slug), `app_slug` (null for an id) and `min_release`, never the step's input.
2. `POST /gw/v1/frames` with `task_id`: the same check, plus the task must name this app and the
   current release number must be at least `min_release` (`flow_task_app_mismatch`,
   `flow_task_release_too_old`). The frame is bound to the task for its life.
3. `studio.task.context()` returns the step read only (`input`, `outcomes`, `form`, ...) and
   raises the frame's label to `personal`. Flow's `parameters` are the whole configuration of the
   step; `input` holds its business values only: the initial values of the step's form
   (`form.initial`) and every key that is no setting. Assignees, escalation, quorum, outcomes, due
   time, form and `studio_app` stay out. Another task id is refused (`flow_task_foreign`).
4. `studio.task.complete({decision, fields})` sends `POST /api/v1/tasks/{task}/decision` when it names a
   decision, else `/form`. Flow names every step with a form `form`, also an approval that only shows its
   values: such a step takes a decision as well, with or without fields. With fields alone it goes on with
   the first of its outcomes, so an app that offers a choice always names the decision. Both calls carry `Idempotency-Key: studio-task-<task>-<call>` and the origin
   `Studio / <app> (<release>)` (see "Origin label"). Flow counts one vote per person: a second
   submission is `conflict` (`flow_task_done`).
5. Where Flow answers `decided: false`, the step needs more votes. The app gets
   `{completed: false, counted: true, votes, quorum}`; another vote of the same person is `conflict`
   (`flow_task_voted`), because the step is still open.

A killed app is not started; the task stays open in Flow.

**Waiting step (ADR-0123).** While a run waits, Flow 0.4 names the step in `waiting_step`
(`{id, title, kind}`, Flow ADR 0236). The gateway passes `{title, kind}` on as `waiting_step` of
`flow.run`, `flow.runs`, `flow.entries` and the hand-over of a confirmation; the title is one line of
at most 120 characters without control characters, `kind` one of `approval`, `form`, `signal`,
`timer`, `retry`, `other`. A missing or malformed field (Flow 0.3) is no step.

## Processes for the builder (ADR-0092)

Console routes with the person's session; shared terminals are refused, writes need the CSRF token.

| Route | Answer |
|---|---|
| `GET /gw/v1/flow/processes` | `{state, items}`: the workflows Flow lists for this person, with title, description, fields, the start target in force, whether enabling was requested, and in `declined` (`{at, reason, expired}`) the answer to the person's own last request |
| `POST /gw/v1/flow/enable-requests` `{workflow}` | 202 `{state: requested}`; the workflow must be in the person's list, the title comes from Flow, the build right is needed |
| `GET /gw/v1/flow/enable-requests` | open requests, for platform and connector administrators |
| `POST /gw/v1/flow/enable-requests/{id}/decline` `{reason}` | 204; platform administrators only, `reason` (at most 500 characters) is for the person who asked |
| `GET /gw/v1/flow/delegation` | `{url}`: Flow's page for the delegation (`flow:delegation` of the platform catalog), or null |
| `POST /gw/v1/flow/app-uses` `{apps: [{id, slug, serves, assigns}]}` | `{state, apps: {<id>: {uses, truncated}}, console}` (ADR-0123): at most 50 apps; Flow's `GET /api/v1/studio-apps/{ref}/workflows` for id and slug of apps that serve a step, `GET /api/v1/catalog-operations/studio.api/assign_entry/workflows` once for apps with entries to assign; each use has `workflow`, `title`, `status`, `has_active`, `serves_step`, `assigns` (`fixed`, `run` or null) |
| `GET /gw/v1/flow/workflow-requests` | `{state, items, open_max, console}`: the person's own requests (Flow's `GET /api/v1/me/workflow-requests`) with state, reason and, once done, the workflow |
| `POST /gw/v1/flow/workflow-requests` `{title, description, key, app?}` | 201 `{id, state}`: Flow's `POST /api/v1/workflow-requests` with `Idempotency-Key: studio-request-<sha256 of session and key>` and the origin `Studio / <app>`; refusals `flow_request_invalid`, `flow_request_limit`, `flow_requests_unsupported` (404) |

`state` is `ready`, `absent`, `stopped` or `unavailable`, always with status 200; the routes of
ADR-0123 add `unsupported` for a Flow whose relay does not know the route (`404`, `405`, `501`), and
the console then keeps the earlier words and the text to copy. Fields follow the
input schema: `string` is `text`, with `maxLength` over 200 `longtext`, with `format: date` `date`,
with `enum` `choice`; `integer` and `number` are `number`, `boolean` is `boolean`; a type list of one of
them and `null` counts as that type. A name has letters, digits and `_` only, as in `screens.v1.json`.
Everything else, secret fields (`writeOnly`) included, has no field: a required input is named in `unsupported` and
keeps the process out of the builder, an optional one is left out.

## Not yet covered

- Flow calling back into Studio apps beyond the task list (see the upstream proposals).
- Deciding a step in an app as the deputy of an assignee: Flow's task routes take no
  `on_behalf_of`.
