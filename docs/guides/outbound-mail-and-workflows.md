# Outbound mail and workflow webhooks

Purchase requests, deadline reminders and escalations need to leave an app: as an e-mail to a
fixed mailbox, or as a call into a workflow system such as n8n. Both are **sinks** under the same
label checks as every other way data can leave (contract §5 S12,
[ADR-0043](../adr/0043-outbound-mail-and-workflow-sinks.md), [ADR-0020](../adr/0020-information-flow-labels.md)).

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

Administration → Data catalog → **Outbound targets**. New targets and changes take effect after a
second administrator approves them (four eyes).

```yaml
- channel: mail
  target: purchasing-approvals
  recipients: [einkauf@example.com]   # fixed; apps never choose addresses
  max_class: internal
  audience_groups: [purchasing]
  max_per_hour: 30
- channel: workflow
  target: n8n-purchase-approval
  url: https://n8n.example.com/webhook/papaia-studio-purchase-approval
  max_class: personal
  audience_groups: [purchasing]
```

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

## Errors an app may see

| Code | Meaning |
|---|---|
| `egress_mail_disabled` | Mail is switched off for this installation |
| `ifc_egress_label` | The data read in this session is above what the target may receive |
| `rate_limited` | The target's hourly limit is reached |
| `undeclared` / `unapproved` | The manifest does not declare the target, or the release is not approved for it |
| `unavailable` | Delivery failed (the workflow answered with an error, or the mail server refused) |
