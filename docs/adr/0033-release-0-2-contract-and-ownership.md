---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: product owner; workshop simulations with five medium-sized organisations (2026-11); ADR-0019, ADR-0029, ADR-0030
informed: builders of every component, operators of pilot deployments
---

# Release 0.2 is built from one binding contract with fixed ownership

## Context and problem statement

Release 0.2 bundles about forty items (bugs and security findings, the workshop backlog M1–M9,
S1–S12, C1–C9, and the knowledge-map integration). Several builders implement them in parallel
and do not coordinate while they work. Release 0.1 showed where this breaks: claims named
differently on both sides of an interface (`ty_attrs.department` versus `ty_dept`), states
interpreted differently by server and console ("draft" for a live private app), and migrations or
generated files edited by two people at once.

## Decision drivers

- Parallel work without conversations between builders.
- Interfaces (routes, schemas, codes, variables, tables) must match on both sides on the first
  integration.
- Shared files must not be edited concurrently.
- Deferred work must be visible, never described as present.

## Considered options

1. One ADR per item, builders read all of them.
2. One binding contract document plus ADRs for the large decisions, with a path-based ownership
   table, a wave-0 vocabulary owned by the core builder, and reserved migration numbers.
3. Sequential implementation by one builder.

## Decision outcome

Chosen option 2. [docs/architecture/backlog-0.2-contract.md](../architecture/backlog-0.2-contract.md)
is binding for release 0.2. It fixes per item the purpose, owners, routes and schemas, tables,
environment variables, manifest and preset fields, reason codes and message keys, screens and
tests. Ownership is by path (§1 of the contract). The core builder lands the shared vocabulary
first (wave 0); everyone else codes against the names in the contract from the start. Control-plane
migrations 0005–0012 and gateway migration 4 belong to one builder each. Generated artefacts
(OpenAPI document, console API types, console copy of the core messages, manifest JSON schema) are
regenerated at integration, never hand-edited. Deferred parts are listed in the contract's
deferred register and in the roadmap.

### Consequences

- Good, because interfaces are written down once and both sides implement the same text.
- Good, because ownership by path removes concurrent edits of the same file.
- Bad, because consumers of wave-0 names see failing tests until wave 0 is merged.
- Neutral, because the contract can only change through a new ADR naming the changed section.

### Confirmation

The integration step (contract §9.1) regenerates artefacts and runs `make lint test`, the smoke
test and the full-stack suite. A builder's report lists every place where it deviated from the
contract and why.

## More information

ADR-0034 to ADR-0044 record the large decisions the contract refers to.
