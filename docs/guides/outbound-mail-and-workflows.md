# Outbound mail and workflow webhooks

*German version: [de/ausgehende-ziele.md](de/ausgehende-ziele.md).*

Purchase requests, deadline reminders and escalations need to leave an app: as an e-mail to a
fixed mailbox, or as a call into a workflow system such as n8n. Both are **sinks** under the same
label checks as every other way data can leave (contract §5 S12,
[ADR-0043](../adr/0043-outbound-mail-and-workflow-sinks.md), [ADR-0020](../adr/0020-information-flow-labels.md)).

For requests that somebody approves, use papaia Flow instead of a mail or a webhook: the app then
also shows what became of the request ([below](#workflows-in-papaia-flow)).

## Rules that never change

- **Apps never choose addresses or URLs.** Administrators define targets; an app names a target.
- Every send is checked against the data the app has read in this session (the frame label): data
  above the target's `max_class`, or restricted to groups the target's audience does not cover, is
  refused (`ifc_egress_label`).
- `special` and `professional_secret` never go to mail. Recipients outside the organisation's own
  mail domains receive at most `preset.mail_external_max_class` (at most `partner_contact`).
- Mail is plain text: no HTML, so no tracking pixels and no scripts.
- Each target has an hourly limit (`rate_limited`).

## Targets (administrator)

Mail and webhook targets are configuration documents, applied with `papaia-studio config apply` or
`PUT /api/v1/config/egress-targets/{name}`. New targets and changes take effect after an
administrator approves them under Administration → Policies → **Pending changes**, a second one while four eyes are on. The tab
Administration → Data directory → **Outgoing targets** lists every target; mail and webhook targets are
shown there for viewing only.

```yaml
apiVersion: papaia-studio/v1
kind: EgressTarget
metadata: {name: purchasing-approvals}
spec:
  channel: mail
  target: purchasing-approvals
  recipients: [einkauf@example.com]   # fixed; apps never choose addresses
  max_class: internal
  audience_groups: [purchasing]
  max_per_hour: 30
---
apiVersion: papaia-studio/v1
kind: EgressTarget
metadata: {name: n8n-purchase-approval}
spec:
  channel: workflow
  target: n8n-purchase-approval
  url: https://n8n.example.com/webhook/papaia-studio-purchase-approval
  max_class: personal
  audience_groups: [purchasing]
```

### Workflows in papaia Flow

Apps start a workflow through a target of the channel `flow`. Nothing has to be written for it:

1. An author chooses a workflow in the builder and asks for it to be enabled. The request is a task
   for platform administrators; it opens **Outgoing targets** with the form filled in.
2. A platform administrator checks name, highest data class and the groups that read requests in Flow, and
   proposes the target. Keep the suggested name: apps that are being built already use it.
3. An administrator approves the proposal, a second one while four eyes are on. The request closes, and the workflow can be started.

**Decline** closes a request without enabling anything; give a reason, the person who asked reads it in
the builder. Integration administrators see open requests but cannot decide them. A request nobody
answers ends after 90 days. The proposal names neither an address nor an
integration: the platform's own papaia Flow is used, as the person who sends the request. Signals, and a
Flow outside the platform catalog, are set up as configuration
([contract](../contracts/studio-flow.md)).

Tenant setting `internal_mail_domains` (Administration → Settings) lists the organisation's own
domains; recipients outside them count as external.

## Mail delivery (operator)

| Variable | Default | Meaning |
|---|---|---|
| `PAPAIA_STUDIO_EGRESS_MAIL_ENABLED` | `false` | Deliver `egress.send("mail", …)`; when false, sends fail with `egress_mail_disabled` |
| `PAPAIA_STUDIO_SMTP_HOST` / `PAPAIA_STUDIO_SMTP_PORT` | — / `587` | Submission server |
| `PAPAIA_STUDIO_SMTP_STARTTLS` | `true` | `false` only together with `PAPAIA_STUDIO_SMTP_TLS=implicit` on port 465 |
| `PAPAIA_STUDIO_SMTP_USERNAME` / `PAPAIA_STUDIO_SMTP_PASSWORD_REF` | — | Sign-in name; the password as a secret reference |
| `PAPAIA_STUDIO_SMTP_FROM` | — | Fixed sender address, for example `apps@example.com` |
| `PAPAIA_STUDIO_SMTP_CA_FILE` | — | CA bundle (PEM) of a relay with a company CA; certificate and host name are always validated |

Every mail carries `From: <PAPAIA_STUDIO_SMTP_FROM>`, `Auto-Submitted: auto-generated`,
`X-Papaia-Studio-App: <app slug>` and a footer naming the app and its version, so recipients can
tell where it came from and mail rules can sort it. Attachments (exports or photos of the same
app) are limited to 5 MiB per mail and pass the same label checks.

The same relay delivers the works-council mail reminder
([ADR-0056](../adr/0056-works-council-mail-digest-through-the-gateway.md)); it is switched on
separately and needs no mail target.

To try it locally, `make mail-test-up` starts the stack with a Mailpit that requires STARTTLS
with a throw-away test CA and a webhook stub that verifies the gateway token as described below.

Recommendation: use a dedicated sending account with a low hourly limit at the mail provider as a
second barrier, and set up SPF/DKIM for the sender domain.

## In an app

```js
await studio.egress.send("mail", "purchasing-approvals", {
  subject: "New purchase request",
  text: "Request 2026-117 is waiting for your approval in the purchase app.",
});
await studio.egress.send("workflow", "n8n-purchase-approval", { request: "2026-117", amount: 1250.5 });

// Attach the app's own export: `attach: true` keeps the file for the mail instead of downloading it.
const { exportId } = await studio.export.create({ format: "csv", table: "requests", attach: true });
await studio.egress.send("mail", "purchasing-approvals", {
  subject: "Open purchase requests",
  text: "The current list is attached.",
  attachments: [exportId],
});
```

An export id is single use, belongs to the session and the app that created it, and expires with
the export; photos are attached by their attachment id from `studio.media.capturePhoto`.

The manifest declares each target:
`{kind: egress, channel: mail, targets: [purchasing-approvals]}`. Keep mail texts short and point
to the app instead of copying data into the mail: the app enforces each reader's rights, a mailbox
does not.

## Verifying deliveries in n8n

The gateway posts a JSON envelope to the workflow URL:

```json
{ "app_id": "…", "release_id": "…", "sent_at": "…", "data_class": "internal", "payload": { } }
```

with `Authorization: Bearer <gateway token>` and `X-Request-Id`. The token is an ES256 JWT from the
gateway: `iss` = the platform's public URL, `aud` = `egress:workflow/<target>`, a lifetime of at
most five minutes, `ty_app` and `ty_ver` naming the app release, `sub` the person. The keys are at
`<public URL>/.well-known/jwks.json` and rotate every 30 days (published an hour before use).

**A workflow must verify this token before it acts.** Otherwise anyone who learns the webhook URL
can trigger it. The example workflow
[examples/n8n-verify-papaia-studio.json](examples/n8n-verify-papaia-studio.json) does that:

1. **Webhook** (POST, answer from a later step).
2. **Fetch gateway keys**: HTTP request to the JWKS URL (so key rotation needs no manual step).
3. **Verify token**: a step of type `Code` that checks algorithm, key, signature, issuer,
   audience and expiry with the built-in `crypto` module. n8n must allow it:
   `NODE_FUNCTION_ALLOW_BUILTIN=crypto` in the n8n environment.
4. **Token valid?** → **Accept** (204) and continue with your workflow, or **Refuse** (401).

Import it (n8n → Workflows → Import from file), set `ISSUER` and `TARGET` in the step **Verify token** and
the JWKS URL in the step **Fetch gateway keys**, then add your own steps after "Accept". The example stores run data
only on errors (`saveDataSuccessExecution: none`), because payloads can contain personal data; align
that with your records of processing.

What the workflow must not do: send the payload on to places with weaker protection than its
`data_class` allows, or write it back into the platform through another channel. The gateway
discards the workflow's response body; only the status code reaches the app.

## Workflows: in an app

The building blocks **Start workflow** and **My requests** need no code ([builder guide](builder.md#request-with-approval)).
In code:

```js
const { runId } = await studio.flow.start("leave-request", { days: 3 });
const { status } = await studio.flow.run("leave-request", runId);   // "waiting", "approved", "rejected", ...
const mine = await studio.flow.runs("leave-request");               // the person's own requests, newest first
```

To keep the entry in a table of the app as well, save it and start the workflow in one step
([ADR-0104](../adr/0104-entries-handed-over-to-a-process.md)):

```js
const key = crypto.randomUUID();                                    // one per entry; keep it until the outcome is known
const process = { target: "driver-orders", fields: { customer: "customer", due_on: "due" }, link: { field: "order_link", screen: "orders" } };
const { ids, process: outcome } = await studio.store.insert("orders", row, { process: { ...process, key } });
if (outcome.status !== "started") await studio.flow.submit("orders", ids[0], process);   // later, as often as you like
```

The manifest declares `{kind: egress, channel: flow, targets: [leave-request]}`. The app learns the state and
the word of the decision, never who decided or a comment. When the workflow declares `notes` (Flow ADR 0187),
the person who started the run also reads them: `run.notes` is plain text by name, at most ten of at most
1000 characters, and they raise the frame to the class of the start target ([ADR-0113](../adr/0113-dispatching-orders-with-flow.md)).
While a run waits, papaia Flow 0.4 also names the step: `run.waitingStep` is `{title, kind}` (`kind` is
`approval`, `form`, `signal`, `timer`, `retry` or `other`), and the building blocks show "Waiting for: <step>". With an
older Flow the field is missing ([ADR-0123](../adr/0123-workflows-that-use-an-app-requests-and-the-waiting-step-from-flow.md)).

### Workflows: confirmations of assigned entries

A step of an assigned entry can go on to a process when the person it is assigned to confirms it
([ADR-0113](../adr/0113-dispatching-orders-with-flow.md)). The manifest declares it next to `confirm`:

```yaml
assignment:
  confirm: [accepted_at, done_at, proof]
  handover:
    - step: done_at
      target: driver-order-done
      fields: {customer: customer, due_on: due, done_at: done_at}
      link: {field: order_link, screen: orders}
```

Each confirmation starts the workflow once, as the confirming person, with the same guarantees as a new entry:
a key derived from the row and the confirmation, the state in the row, a lost answer repeated within 23 hours.
A confirmation Flow did not get stays open; the list of the person shows "Hand over" until it went on
(`studio.flow.submitStep(table, id, step)` in code). Somebody else filling the column starts nothing. The
example [flow-driver-order-done.yaml](examples/flow-driver-order-done.yaml) fits the starter "orders".

### Workflows: a run assigns an entry

A step of a run that acts as a person can give an entry to somebody, or take it back, through the operation
`assign_entry` that Studio declares in `studio.api`:

```text
POST /api/v1/apps/{app}/tables/{table}/entries/{entry}/assignment
{"person": "<subject of the person, or null>", "data_class": "<class of the run>"}
```

Only the person's exchanged token of the run is taken (`azp` `flow-engine`, groups in the token, no
service account). Studio decides as in the console: the person needs the grant `assign` of the table, the
person given the entry must be able to do the work, the rule against writing down holds, the trail records
it and the entry appears in the driver's tasks. A repeat changes nothing. The operator confirms the pairing
`flow-engine` → `papaia-studio` with the effect `w`. Which part Flow still needs before a workflow can call it
is listed in ADR-0113.

## Errors an app may see

| Code | Meaning |
|---|---|
| `egress_mail_disabled` | Mail is switched off for this installation |
| `ifc_egress_label` | The data read in this session is above what the target may receive |
| `rate_limited` | The target's hourly limit is reached |
| `undeclared` / `unapproved` | The manifest does not declare the target, or the release is not approved for it |
| `unavailable` | Delivery failed (the workflow answered with an error, or the mail server refused) |

For papaia Flow the message key names the reason (`gateway.<reason>`):

| Reason | Meaning |
|---|---|
| `flow_delegation_required` | The person has not granted Flow the delegation yet; Studio shows a button above the app that opens Flow's page in a new tab |
| `flow_not_startable` | The workflow does not exist, is not active, or the person may not start it |
| `flow_quota` | Flow takes no more requests of this kind right now |
| `flow_input_invalid` | Entries do not fit the workflow; `error.fields` names field and rule, never a value |
| `flow_target_missing` | The administration has not enabled the workflow for apps yet; an entry can be handed over later |
| `flow_sign_in_again` | The sign-in is too old for the token exchange |
