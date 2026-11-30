---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: backlog-0.2 contract; ADR-0035, ADR-0036, ADR-0037, ADR-0039, ADR-0040, ADR-0042
informed: console, gateway and deploy maintainers
---

# Control-plane choices where the release 0.2 contract left room

## Context and problem statement

The release 0.2 contract (`docs/architecture/backlog-0.2-contract.md`) fixes routes, tables and
codes. Building the control-plane side showed a few places where it is silent or would contradict
itself. This record states what the control plane does there, so console, gateway and docs read
the same behaviour.

## Decisions

1. **Release status for a live team or organisation release without human review (B-BADGE).**
   The contract's five values (`private`, `testgroup`, `post_review_pending`, `reviewed`,
   `preview`) have no value for a tier-G release that needed no review. Such a release reports
   `reviewed`: the platform's automatic checks are its review, and every reach wider than
   `private`/`testgroup` passed them. `private` and `testgroup` are reported for unreviewed releases
   of that reach; `post_review_pending` while a post-review is open. The internal
   `/internal/v1/releases/resolve` keeps its 0.1 values (`draft`, `team`) because the gateway
   consumes them.
2. **MS SQL connection strings (M7).** The control plane accepts the password-free string in the
   field `dsn` (`mssql://user@host:port/db?encrypt=on` with
   `trust_server_certificate=false`), stores it in `data_sources.options` and emits it as `dsn_ref`
   in the policy bundle, which the gateway's `DsnRef` type accepts for `mssql://`. The password
   always comes from `credential_ref`. `encrypt=strict` (TDS 8.0) is refused when the source is
   saved, because the gateway's driver speaks TDS 7.4 only (ADR-0051, decision 1); this was
   aligned during integration.
3. **Pending creations (B-4EYES).** A creation request stores a disabled placeholder
   (`state = pending_creation`) so the proposer and approvers see what waits; the policy bundle,
   the release-time catalog and listings for people without catalog roles leave it out, tool pins
   answer `409 pending_creation`, a rejection deletes it. Repeating the request while it waits
   proposes again; the newer proposal supersedes the older one.
4. **Self-service subject requests (S10).** A request made through "My data" searches the app
   stores for the caller's own subject only and is otherwise an ordinary subject request
   (`origin = self`), so the privacy coordinators' existing four-eyes approval completes it.
5. **Works-council objection versus the administrators' unfreeze (M8).** `:unfreeze` lifts every
   freeze reason except `works_council_objection`; an app frozen only by an objection answers
   `409 works_council_objection`. Only the works council's withdrawal or recorded agreement lifts
   it. The feed mode is copied onto the feed item when it is published, so a later preset change
   does not change the rule for items already in their objection period.
6. **Unknown principals in the grant refresh (M6).** `GET /internal/v1/tenants/{t}/principals/{sub}`
   answers 404 for a subject the control plane has never seen; the gateway treats that like an
   inactive principal (fail closed).
7. **Peer reviews and notifications (M9).** A `peer` approver holds no platform role, so
   review-requested and overdue notifications go to the preset's `review_fallback.notify_roles`.
8. **Kiosk revocations (S9).** A device revocation is a feed entry with `kind =
   kiosk_device_revoked`, the device id in `device_id`, and the synthetic subject `kiosk:<id>`
   (the feed requires a subject; no person is affected).
9. **Weakening marks in the preset diff (C6).** The marks are a reading aid for the approver, not a
   gate (every preset change already needs a second person): a lower k or sample rate, a higher
   class ceiling, fewer approvers or forbidden purposes, more allowed purposes, or a protection
   switched off counts as weaker.

## Deferred in the control plane (not faked)

- **M5 import routes**: deferred by this builder and added during integration
  (`services/imports.py`, `api/imports.py`, job `import_purge`). Choices made there: a new app's
  slug is derived from the name plus a random six-character suffix (the form has no slug field); an
  upload into an existing draft keeps the draft's manifest when the upload has none, instead of
  resetting it to a generated private one; fixes can only be applied while the draft is still at
  the upload's commit (`409 draft_moved` otherwise); the response also names the `draft`.
- **M8 mail digest** through `PAPAIA_STUDIO_CP_SMTP_URL`: the works council is notified through
  the existing notifications only.
- **S6** needs no control-plane code beyond passing the column type through
  `/internal/v1/tenants/{t}/apps/{id}/store-schema`, which already happens for `attachment`.

## Consequences

- Console labels need no sixth release status.
- The gateway needs no MS SQL-specific field in `DataSourceConfig`.
- Deferred items of the control plane are listed in the contract's deferred register (§9.3) and
  reported with the release; see the roadmap.
