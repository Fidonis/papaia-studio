# CONNECT-P01: Studio as a consumer of registry connections

| | |
|---|---|
| Target | `papaia-connect` |
| Status | draft, not filed |
| IDs | Studio ADR-0070 ("registry accounts are a later step") |
| Dependencies | CORE-P01 |
| Patch | follows when the design is agreed |

## Problem

Some sources need a per-person account (a mailbox, a calendar, an external SaaS login) that the
connection registry holds. Studio apps cannot use them: Studio only knows token exchange against
the platform IdP.

## Proposal

1. The registry lists connection types it can broker as catalogue entries
   (`kind: mcp`, `auth: oidc_bearer`, `audience: papaia-connect`) with a `person_account` flag.
2. A brokered call is made with the person's exchanged token; the registry looks up the person's
   own account and never returns its credentials.
3. Per-app consent: the registry refuses a brokered call for an app the person has not allowed
   (consent key = Studio app id from the verified context assertion, not a parameter).

## Acceptance criteria (tests)

- A call for a person without an account returns a typed "not connected" error and no data.
- A call from an app without the person's consent is refused; withdrawing consent takes effect on
  the next call.
- Credentials never appear in responses or logs.

## Security impact

Positive: no per-person secrets in Studio. Risk: the registry becomes a high-value target; consent
and the context assertion must be enforced there, not in Studio alone.
