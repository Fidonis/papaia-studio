# Studio and papaia Flow

Status: version 2 (ADR-0071, ADR-0077). Applies to papaia Studio from the release after 0.2 and to the papaia
Flow API `/api/v1`.

Apps start papaia Flow workflows and send them signals through an administrator-defined **egress
target** on the channel `flow`. The app names only the target; the target fixes the Flow API, the
workflow and, for signals, the one signal name. The call runs as the signed-in person.

## Administrator side

Two configuration documents, both changed with a second administrator (ADR-0035):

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
   configuration document to `PUT /api/v1/config/egress-targets/{name}`:

   ```yaml
   apiVersion: papaia-studio/v1
   kind: EgressTarget
   metadata: {name: leave-request}
   spec:
     channel: flow
     target: leave-request
     url: http://papaia-flow-api:8080           # Flow API base (module relay); http only for flow targets
     connector: flow
     workflow: leave-request
     mode: start                                 # or: signal (then `signal:` is required)
     max_class: personal
     audience_groups: [staff]                    # optional reader clause, as for every target
   ```

The control plane refuses incomplete targets (`egress_flow_incomplete`), a `signal` on a start
target or a missing one on a signal target (`egress_flow_signal`), Flow fields on other channels
(`egress_flow_fields`) and plain `http` on webhook targets (`egress_url_https`). The Flow host must
be on `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` when that list is set.

## Network

papaia Flow reaches other modules only through its **module relay** (`flow-module-relay`, compose
profile `flow-modules` of papaia-flow). The relay answers as `papaia-flow-api:8080` on the external
network `${PAPAIA_PROJECT}-papaia-flow-modules` and forwards only the routes of its contract
(`contract/relay-routes.yaml` of papaia Flow), among them `POST /api/v1/runs`,
`POST /api/v1/workflows/{name}/signals`, `GET /api/v1/runs/{run_id}` and the task routes
`GET /api/v1/tasks/{task}`, `POST /api/v1/tasks/{task}/decision` and `/form`; every other path is
answered with 404 by the relay. The gateway joins that network through the overlay
`deploy/compose/docker-compose.flow.yml`.

With the suite PKI (`PAPAIA_PKI_DIR`, see `platform-pki.md`) the relay serves TLS: the target URL
becomes `https://papaia-flow-api:8080`, verified against the suite `ca-bundle.crt`.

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
```

Both are `egress.send` calls with `channel: "flow"`. The bridge accepts only a target name and a
JSON object; a signal payload carries exactly `correlation` (1 to 512 characters) and an optional
`payload` object.

## Gateway behaviour

In order, before anything leaves the platform:

1. scope `egress:flow/<target>` approved for the release, kill switches, policy decision;
2. the target is in the tenant's allowlist; the frame's data label is at most `max_class` and its
   reader clauses fit `audience_groups` (`ifc_egress_label`, `ifc_egress_restricted`,
   `ifc_egress_target`);
3. the target's connector exists and has a token exchange; the Flow host passes the outbound
   allowlist;
4. the person's token is exchanged for the connector's audience (RFC 8693);
5. start: `POST {url}/api/v1/runs` with `{workflow, input}`;
   signal: `POST {url}/api/v1/workflows/{workflow}/signals` with `{signal, correlation, payload}`.

Flow records the person as `started_by`. Studio sends no app or user ids in the body; the request
id travels in `X-Request-Id`. Of Flow's answer the app receives only `run_id` and `state` (start)
or `woken` (signal), each type- and pattern-checked; everything else is dropped. Errors map to
`data_class`, `user_forbidden`, `invalid_params` and `unavailable` (with `retry_after`).

## Version 2: run state and Studio apps as Flow steps (ADR-0077)

Every start and signal carries `Idempotency-Key` (one per call: a repeated envelope repeats the
same start) and `X-Papaia-Origin-Label: Studio / <app>`. Flow's `422` maps to `invalid_params`
(`flow_input_invalid`), `403`/`404` to `downstream_denied`.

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
as the person. Only a run that Flow names as started by the person (`started_by`) and that
belongs to the target's workflow is answered, with `run_id`, Flow's `state` and `status`
(`running`, `waiting`, `approved`, `rejected`, `completed`, `ended`); anything else is
`not_found` (`flow_run_not_found`).

**Studio app as a step.** A Flow approval or form step names the app in `studio_app.app_ref`:
`<slug>` or `<slug>:<n>`, where `n` is the lowest release number that may serve the step. The
task links to `/tasks/{task}` in the Studio console (target `studio:task`). The gateway uses the
Flow settings of the task list (`PAPAIA_STUDIO_FLOW_URL` and the `PAPAIA_STUDIO_FLOW_*` exchange
settings):

1. `GET /gw/v1/tasks/{task}`: Flow's `GET /api/v1/tasks/{task}` as the person; not assigned
   (`403`/`404` from Flow) is refused with `flow_task_not_assigned` and no data. The answer names
   `app_slug` and `min_release`, never the step's input.
2. `POST /gw/v1/frames` with `task_id`: the same check, plus the task must name this app and the
   current release number must be at least `min_release` (`flow_task_app_mismatch`,
   `flow_task_release_too_old`). The frame is bound to the task for its life.
3. `studio.task.context()` returns the step read only (`input`, `outcomes`, `form`, ...) and
   raises the frame's label to `personal`. Another task id is refused (`flow_task_foreign`).
4. `studio.task.complete({decision, fields})` sends `POST /api/v1/tasks/{task}/decision`
   (approval) or `/form` (form step) with `Idempotency-Key: studio-task-<task>` and the origin
   `Studio / <app> (<release>)` (see "Origin label"). A second submission is `conflict` (`flow_task_done`).

A killed app is not started; the task stays open in Flow.

## Not yet covered

- Flow calling back into Studio apps beyond the task list (see the upstream proposals).
- Discovery of workflows from the platform services catalogue (`kind: flow_provider`, ADR-0070)
  and the builder's choice of workflows from that directory.
