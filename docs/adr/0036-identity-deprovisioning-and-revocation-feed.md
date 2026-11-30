---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: internal security review 2026-11 (SR-10); ADR-0021, ADR-0030; workshop simulations
informed: operators, IdP administrators
---

# Deprovisioning ends sessions and grants within seconds through a revocation feed

## Context and problem statement

When a person is deactivated in the IdP, control-plane calls stop at once (ADR-0030), but browser
sessions run until their idle or maximum time and CLI and builder grants until they expire (up to
12 hours). Four of five organisations named this a blocker (leavers, temporary staff).

## Decision drivers

- Effective within seconds on every gateway replica.
- No new inbound channel from the control plane to the gateway.
- Works with SCIM provisioning and with IdPs that only offer OIDC back-channel logout.
- Group changes reach long-lived grants without re-consent.

## Considered options

1. A revocation feed in the control plane, polled by the gateway together with the kill-switch
   version; OIDC back-channel logout at the gateway; grant snapshots refreshed from the principal
   cache.
2. A push call from the control plane to each gateway replica.
3. Shorter grant lifetimes only.

## Decision outcome

Chosen option 1. The control plane appends to `subject_revocations` on SCIM deactivation,
deletion and group changes, on administrator action, on kiosk device revocation and on back-channel
logouts the gateway reports. Each append bumps the kill-switch version, so the gateway's
one-second poll fetches the new entries and deletes sessions, revokes grants and tokens, drops
exchanged-token caches or marks grants for refresh. The gateway implements OIDC Back-Channel
Logout 1.0 with replay protection and stores the IdP session id per session. Grants re-read groups
and the active flag from the control plane at least every 15 minutes and immediately after a group
change.

### Consequences

- Good, because deprovisioning takes effect within two seconds on every replica.
- Good, because it reuses the kill-switch polling path and adds no new trust relationship.
- Bad, because a gateway that cannot reach the control plane keeps serving existing sessions
  until it can (it already fails closed for new releases).
- Neutral, because IdPs without SCIM or back-channel logout still rely on token expiry.

### Confirmation

Gateway tests for back-channel logout validation and each revocation kind; control-plane tests for
SCIM effects and the feed; a full-stack test that a deactivated person's browser session and CLI
token stop within five seconds.

## More information

Contract §4 M6.
