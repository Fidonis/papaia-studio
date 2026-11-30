---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Refinements made while implementing the control plane

## Context and problem statement

Implementing `services/control-plane` ([spec §6–§8](../architecture/spec.md)) required decisions
that the specification leaves open. They include:

- how commit authors appear in git;
- who may approve which review;
- what "frozen" means for a running app;
- how policy changes reach the gateway;
- how the app-host learns about store tables;
- how audit events survive a refused request.

Where should these decisions be recorded, so that the gateway, the app-host, the console and the
CLI can rely on them?

## Decision drivers

- Fail closed. A refused action must still leave evidence in the trail.
- Data minimisation. Identities appear only where a person has to be contacted. History stores
  pseudonyms.
- One contract per consumer. The control plane implements the internal contracts of
  [ADR-0012](0012-app-host-kill-list-and-revalidation.md) and
  [ADR-0016](0016-gateway-implementation-refinements.md) exactly. It does not offer a variant
  of its own.
- Horizontal scaling without extra infrastructure. PostgreSQL is the only coordination point.

## Considered options

1. Leave the open points to each consumer and reconcile them later.
2. Decide them in the control plane, test them against the consumers' models, and record them here.

## Decision outcome

Chosen option: **2**.

### Storage and history

- **Git authors are pseudonyms.**
  - Commits in the per-app repositories carry the actor's trail pseudonym, as
    `papaia-studio-user-<prefix> <pseudonym@<tenant>.papaia-studio.invalid>`, instead of a name or
    e-mail. A repository can
    therefore be handed to a reviewer or an auditor without disclosing identities. The trail
    pseudonym mapping re-identifies an author under the break-glass procedure.
  - The commit `source` (`ui`, `cli`, `builder`) is stored in the commit index for the provenance
    label.
- **History is append-only in the database itself.**
  - Triggers refuse `UPDATE`, `DELETE` and `TRUNCATE` on `trail_events`, and `DELETE` and
    `TRUNCATE` on `deletion_journal`. Only the journal's `reapplied_at` stamp can change.
  - This holds even against the application's own database role. A compromised service fails
    loudly instead of rewriting history quietly.
- **Audit events survive rollback.**
  - Some refusals must themselves be recorded, for example a separation-of-duties denial or a
    release blocked by policy. For these, the error object carries the events.
  - The request transaction is rolled back. The events are then written in a fresh transaction
    before the error response is sent.
- **Migrations are forward-only.**
  - Downgrades and offline SQL generation raise `NotImplementedError`. A schema rollback would
    have to discard trail rows, and that is never allowed.
  - Recovery means a database restore together with the git and bundle volumes.

### Reviews and qualifications

- **Approver eligibility per role.** The specification names the review roles but not their
  qualification.
  - `team_reviewer` and `data_owner` approvals need Q4 evidence that is valid for the app's data
    class.
  - `dpo`, `iso` and `works_council` approve by role alone, because their mandate is legal, not
    technical.
  - A `team_reviewer` is a holder of that role or a Q4 member of the app's team. Any role can be
    delegated for a single review.
  - Separation of duties is checked on approval and rejection. The approver must be neither the
    requester nor an author of a commit in the reviewed range (for a fork's first release, the
    origin's commits count too). People are matched by identity key across accounts.
- **Evidence from the IdP.**
  - The principal claim `ty_qual` is accepted as a string (`"Q3"`) or as a list of
    `{level, source}`.
  - Only the sources `idp_claim` and `idp_group` count as IdP evidence. Quiz results are stored
    and signed by the control plane and are capped at Q2.
- **Frozen apps keep running.** Spec §6.1 freezes changes and publishing when a handover misses
  its deadline.
  - A frozen app's current release still resolves for its users.
  - Commits, new drafts, release requests, promotions and rollbacks are refused with
    `409 app_not_changeable` until the handover is complete.

### Internal contracts

- **`policy_version` follows the trail.**
  - Every trail event that changes what the gateway enforces increments the tenant's
    `policy_version` in the same transaction. These events cover policy activation, connectors,
    tool pins, drift, data sources, views, LLM aliases, promotions, rollbacks, ownership changes,
    freezes, archiving, deactivated principals and kill switches.
  - `GET /internal/v1/killswitch/version` reports the sums over all tenants, so the gateway's
    one-second poll also carries policy changes.
  - The policy bundle reports the tenant's own counter as `version`.
- **Release resolution.**
  - `release` in `GET /internal/v1/releases/resolve` is the release UUID that the shell started
    with. Only the app's current release resolves, and `release_id` echoes it.
  - Owners always resolve their own app. Other users resolve it only when visibility and the
    review state allow.
  - The `status` field maps the release as follows: a reviewed release is `reviewed`; a private or
    test-group release is `draft`; any other release is `team`.
- **The kill list for the app-host** (`GET /internal/v1/killswitch/releases`) expands app,
  release and owner switches to bundle digests. Tenant switches stay tenant entries. The `version`
  is the same kill-switch version that the gateway polls.
- **Extensions for the app-host:**
  - `GET /internal/v1/tenants/{tenant}/apps/{app_id}/store-schema` returns the store tables of the
    current release with their effective classes.
  - `POST /internal/v1/tenants/{tenant}/usage` accepts daily call counts per app. These counts
    feed inactivity detection; the control plane never receives per-user usage.
- **App store layout.**
  - Subject search and erasure operate on the gateway's store, as described in
    `papaia_studio_gateway.store`. Each app has a schema named `app_` plus the UUID, with `-` written
    as `_`, and a primary key `id`.
  - The control plane never creates these tables. It only reads and deletes rows in them, and
    records each deletion in the journal so that it is re-applied after a backup restore.

### Identity lifecycle

- **SCIM mapping.**
  - `active=false` and `DELETE /Users/{id}` both start the leaver process.
  - A change of group (team) membership starts the mover process. The enterprise `department`
    is stored for the inventory but does not trigger it by itself.
  - The principal's subject is taken from the SCIM `externalId` (the IdP object id the gateway
    puts into `sub`), falling back to `userName`. SCIM records and principal assertions therefore
    refer to the same person.

### Consequences

- Good: the gateway and the app-host consume the control plane unchanged.
  `tests/test_consumer_contracts.py` validates the responses against their closed models.
- Good: a refused action, a re-identification and an erasure each leave evidence that the
  database itself protects.
- Neutral: the public API for the CLI ([ADR-0013](0013-cli-and-builder-client-contract.md)) is
  draft-centric. It uses draft ids, `/drafts/{id}/bundle`, `/drafts/{id}/commits` and admin
  collections under `/{collection}/{name}`. The control plane currently exposes the same
  operations app-centric: `/apps/{id}/commits`, `/apps/{id}/commits/{sha}/files`, and typed
  catalog endpoints. A thin adapter router on the same services closes the gap. Until then, the
  CLI works only against the console-facing endpoints.
- Bad: budgets and egress targets are part of the policy bundle but are not managed yet. The
  control plane sends `{}` and `[]`, which the gateway enforces as "no extra budget, no egress".
