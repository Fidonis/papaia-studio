---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Refinements of the domain model made while implementing `papaia_studio_core`

## Context and problem statement

Implementing the policy library ([spec §5–§7](../architecture/spec.md)) exposed places where the
specification is silent, ambiguous or would fail open. Where should the implementation deviate
from or extend the spec, and how is that recorded so that services, CLI and documentation stay
consistent?

## Decision drivers

- Fail closed: an unspecified case must never grant more than a specified one.
- One implementation for all paths (ADR-0005).
- Keep the library pure: no I/O, no clock, no randomness.
- Deviations visible in one place instead of scattered over code comments.

## Considered options

1. Implement the spec literally and leave gaps open until the spec is amended
2. Implement with the refinements below and record them in this ADR; amend the spec afterwards

## Decision outcome

Chosen option: **2**.

### Manifest (`papaia_studio_core.manifest`)

- Additional optional fields: `metadata.purpose_category` (label matched against the preset's
  works-council categories and the hard-blocked purposes), `spec.visibility.users` (explicit
  members, only for `reach: testgroup`), `llm.tool_use` (LLM may call the app's tools; write tools
  then raise the tier to K) and `ParamBinding.value` (fixed view parameter, next to `from_claim`).
- Unknown fields and unknown data-class names in a manifest are **errors**. The lenient
  "unknown → highest class" rule of spec §5.1 applies to catalog entries and claims, which come
  from external systems, not to author input that can be corrected.

### New modules

- `papaia_studio_core.catalog`: a read-only view of the connector, tool, view and model catalog,
  supplied by the control plane. Resources missing from the catalog are treated as the highest
  class. `ToolEntry.input_properties` carries the top-level properties of the pinned input schema
  so that constraint keys can be validated (ADR-0009).
- `papaia_studio_core.decision`: `Decision`, `ReasonCode`, `Obligation`, shared by policy and
  qualification so that every denial has a stable code and message key.

### Evaluation order (spec §5.3)

- Rule 0 `tenant_mismatch` precedes all others: principal, release and kill switches must belong
  to the same tenant.
- `schema_drift` (pinned tool schema changed) is evaluated directly after rule 3 (`unapproved`),
  because a drifted schema invalidates the approval itself.
- Unreviewed releases (drafts, test groups) are evaluated against the author ceiling; the set of
  approved scopes is supplied by the control plane in `ReleaseContext.approved_scopes`.
- Rate limits and schema drift are facts determined by the gateway and passed in `CallRequest`;
  the library only orders them.

### Qualification

- The grace period after expiry grants **maintenance only** (edit and republish existing apps at
  their current reach and scopes), not new shares or scope requests.
- Sharing with a test group is Q1 only when the app touches no data above `public` (demo data);
  otherwise the level for the data class applies.

### Presets

- Preset YAML files live in `papaia_studio_core/presets/` next to the loader.
- `emotion_inference` and `recruitment_screening` are part of the mandatory forbidden purposes
  (Regulation (EU) 2024/1689 Art. 5(1)(f) and Annex III point 4(a)), in addition to the three
  labels of spec §6.2.

### Capability diff and promotion

- Sampling is deterministic: `sha256(release digest)` decides whether a release is sampled, so
  every replica reaches the same result. A sampled release is promoted and queued for
  retrospective review, as described in the review matrix.

### Check pipeline

- The accessibility (axe) check stays in the CLI, which has a browser; the library reports all
  other checks.
- Dependency checks read npm `package-lock.json` (lockfile versions 2 and 3). Other ecosystems are
  out of scope for 0.1.
- `window.open` and similar calls are reported as `js.window_open` (warn) until ADR-0010 is
  decided.
- Constraint keys that do not name an argument of the pinned tool schema block the release
  (`manifest.constraint_unknown_argument`).

### Consequences

- Good, because the gaps are closed in the fail-closed direction and documented once.
- Good, because services can rely on stable reason and check codes.
- Bad, because the spec must be amended to match; until then this ADR takes precedence for the
  listed points.
- Neutral, because all additions to the manifest are optional and backwards compatible with
  manifests written against the spec.

### Confirmation

Unit tests in `packages/core/tests` cover each point (rule order, grace semantics, test-group
level, mandatory purposes, sampling, constraint keys). The JSON Schema drift test keeps
`manifest.v1.json` in line with the model.

## More information

Spec sections 5.1–5.3, 6.1–6.3 and 7; ADR-0005, ADR-0009, ADR-0010.
