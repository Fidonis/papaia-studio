---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: spec principle 4; ADR-0020; workshop simulations (four of five need mail or workflows)
informed: operators, information security officers
---

# Outbound mail joins workflow webhooks as an allowlisted, label-checked sink

## Context and problem statement

Purchase approvals, deadline reminders and escalations need mail and workflow automation. Workflow
webhooks exist with label checks; mail was refused. Mail is the easiest channel to leak data
through, so it must be at least as constrained as webhooks.

## Decision drivers

- Apps never choose recipients.
- Labels, reader groups and the preset's class limits apply to text and attachments.
- No active content in outgoing mail.
- External recipients receive only low classes.

## Considered options

1. Administrator-defined mail targets with fixed recipients, four eyes, class and audience limits,
   plain-text bodies, attachment labels and per-target rate limits.
2. Recipients chosen by the app from the person's directory.
3. Mail only through a workflow tool.

## Decision outcome

Chosen option 1. Mail targets live in the existing `egress-targets` collection. A preset floor
limits recipients outside the organisation's mail domains to `partner_contact` or lower, and never
`special` or `professional_secret` by mail. Messages are plain text with fixed headers that name
the app. Workflow targets stay as they are; the documentation adds verification of the gateway
token in n8n. The SDK exposes the existing `egress.send` method.

### Consequences

- Good, because mail cannot be used to reach arbitrary addresses or to send tracking content.
- Bad, because apps that need per-request recipients must route through a workflow tool.
- Neutral, because mail stays off until an operator configures SMTP.

### Confirmation

Gateway tests against a local SMTP server for delivery, refusal by label and domain, attachments
and rate limits.

## More information

Contract §5 S12.
