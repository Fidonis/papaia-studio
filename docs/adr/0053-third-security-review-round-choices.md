---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: internal security review 2026-11 (third round); ADR-0017, ADR-0030, ADR-0035, ADR-0036, ADR-0039, ADR-0042, ADR-0048
informed: operators, connector authors, works councils, data owners
---

# Choices made while fixing the third security review round

## Context and problem statement

The third round of the November 2026 review (red team plus a live walk-through of the console)
found ways around the product's two hard promises: data never leaves through apps, and every call
runs with the signed-in person's rights. Several fixes needed a choice between options with
different costs for operators. This record keeps those choices and their reasons. The findings
themselves are listed in `docs/security/review-2026-11.md`, section "Third round".

## Decision drivers

- No single person may lower the class of data, switch codetermination off, or widen a
  terminal, a view or a tool on their own.
- A fix must not need a schema migration where a pending change can do the same work.
- Operators must be told, not surprised, when a default changes.

## Decision outcome

1. **New views and new tool pins (RT-04).** Creating a view stores nothing until a second person
   approves; the API answers `202` with the pending change and a placeholder that is disabled and
   not in the bundle. A newly pinned tool is stored at once, but at the strictest protection
   (`access: read`, the highest data class, the proposed groups) with the proposed protection as
   `pending_change`, which a data owner confirms through the existing `:approve-change` action.
   Alternative considered: a `pending` state column for both. Rejected for now: it needs a
   migration and changes every bundle query, while the chosen form reuses the approved paths.
   The seed directory still creates entries directly, as in ADR-0035.
2. **Works-council objections are per app (RT-03, RT-16).** An objection holds every later
   release of the app until the works council withdraws it or records an agreement; a new release
   does not restart the silence period. A member withdraws only their own objection. A
   withdrawal on behalf of the whole body is possible with a resolution reference (minimum three
   characters) and is recorded in the trail. Alternative considered: refuse publishing while an
   objection stands. Rejected: authors must be able to publish the fix the works council asked
   for.
3. **Codetermination settings need the works council (RT-10).** While the active preset has a
   works council, a proposal that changes any `works_council` field is activated by a member of
   the works council (role `works_council`), not by a second administrator; the works council is
   notified when it is proposed and can read it. Alternative considered: a notification only.
   Rejected, because a notification does not stop two administrators from switching the feed off.
   `egress_max_class` gets a floor of `confidential`, like mail.
4. **The person in a user-context source is `sub` by default (RT-11).** `preferred_username` and
   an unverified `email` can be changed by the person in some IdPs; `email` now reaches a source
   only with `email_verified: true`. Existing sources saved without `user_claim` switch to `sub`;
   the operator guide says how to keep user names where the IdP fixes them.
5. **Context assertions are never bearer tokens (RT-05).** Downstream STS tokens keep header
   `typ: JWT`; verifiers refuse any other `typ` and any token with a `ty_tok` claim, and the
   gateway refuses to mint an assertion for an audience that belongs to a gateway-STS connector.
   Alternative considered: a separate signing key for assertions. Deferred: it changes the JWKS
   layout for every connector; the `typ` rule closes the hole with no operator change.
6. **The view's person context is re-read (RT-06).** Besides the stricter statement guard
   (quoted names, `set_config`, `dblink`, `pg_sleep`, `pg_*` outside a small allowlist, `U&`
   escapes), the PostgreSQL driver reads `papaia_studio.user` and `papaia_studio.groups` again
   after a user-context query in the same transaction and refuses the result if a view changed
   them. The guard is a filter; the re-read is the proof.
7. **Exports carry their label (RT-02).** An export stores the app, the label of what was
   exported and the frame. Mail refuses an attachment from another app and joins the export's
   label into the frame label before every mail check. Gateway migration 5 adds the columns;
   exports created before it count as the highest class and can no longer be mailed.
8. **Kiosk sign-in state (UI-01, RT-13).** The device cookie stays `SameSite=Strict`; its value
   travels in the sealed login state across the IdP redirect and is verified again with the
   control plane at the callback. Alternative considered: `SameSite=Lax`. Rejected: it would send
   the device secret on every top-level navigation from other sites. Changing a device ends its
   running sessions through the revocation feed (reason `changed`) so new limits apply at once.
9. **Revocation lock order (RT-07).** Every path takes the tenant trail lock before the global
   revocation lock, as ADR-0052 did for the tenant counters.

### Consequences

- Good, because one administrator can no longer launder a class through a view or a tool pin,
  switch codetermination off, or let a reload mail an export it could not read.
- Bad, because adding a view or a tool now needs a second person or a data owner; one-person
  organisations use the seed directory.
- Bad, because operators who relied on `preferred_username` in row-level-security policies must
  set it explicitly.
- Neutral, because exports made before the upgrade lose the mail path; they expire within hours.

### Confirmation

Control-plane tests `test_catalog_new_entries_four_eyes.py`, `test_works_council_feed.py`,
`test_profile.py` (works-council consent), `test_scim_active_strict.py`,
`test_tenant_state_lock_order.py`, `test_kiosk_devices.py`, `test_my_data.py`; gateway tests
`test_egress_mail.py`, `test_release02_rpc.py`, `test_sql_guard.py`, `test_release02_postgres.py`,
`test_kiosk.py`, `test_runtime.py`, `test_release02_views_rpc.py`; core tests for the floors and
import names; context-verifier vectors; demo-connector `test_verifier.py`.

## More information

`docs/security/review-2026-11.md` (third round), `docs/connectors/conformance.md` check 4b,
`docs/connectors/context-assertion.md`, `docs/connectors/data-views-identity.md`,
`docs/operations/deprovisioning.md`.
