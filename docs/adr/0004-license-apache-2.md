---
status: superseded by ADR-0083
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# License everything under Apache 2.0, without a paid tier

## Context and problem statement

papaia Studio targets organisations that want to replace uncontrolled tool sprawl with governed apps on
their own infrastructure. Its value depends on trust: security teams, data protection officers,
works councils and procurement must be able to inspect, run and extend it without vendor lock-in
(spec principle 9). Which license fits, and is any part held back?

## Decision drivers

- Acceptance by enterprise legal and procurement departments.
- Patent protection for users and contributors.
- No lock-in: customers must be able to run, fork and extend everything, including governance features.
- Contributions from other organisations should be easy.
- Compatibility with the dependency stack (Python, TypeScript, MCP, PostgreSQL ecosystem).

## Considered options

1. Apache License 2.0 for the whole repository, no paid tier
2. MIT License
3. AGPL-3.0 (strong network copyleft)
4. Open core: permissive core with proprietary enterprise features (SSO, audit, compliance)
5. Source-available license (for example Business Source License)

## Decision outcome

Chosen option: **1, Apache License 2.0 for everything, with no paid tier and no feature held back.**
The repository carries `LICENSE` and `NOTICE`; every package declares `Apache-2.0`. Contributions are
accepted under the same license with a DCO sign-off.

### Consequences

- Good, because the explicit patent grant and patent-retaliation clause protect users and
  contributors, which enterprise legal departments look for.
- Good, because Apache 2.0 is on practically every corporate allow-list and is compatible with the
  dependency ecosystem.
- Good, because features such as audit, qualification and compliance exports are exactly what
  regulated users need; holding them back would undermine the governance goal.
- Bad, because others may offer papaia Studio commercially without contributing back; the project
  accepts this in exchange for adoption and trust.
- Neutral, because dependencies under strong copyleft licenses (GPL, AGPL, SSPL) cannot be bundled;
  the CI dependency review denies them.

### Confirmation

CI dependency review rejects incompatible licenses; SBOMs list all third-party licenses per release.

## Pros and cons of the options

### MIT

- Good, because it is short and permissive.
- Bad, because it has no explicit patent grant.

### AGPL-3.0

- Good, because modifications offered as a service must be shared.
- Bad, because many enterprises forbid AGPL software outright, which blocks adoption.

### Open core

- Good, because it funds development directly.
- Bad, because the features held back (SSO, audit, compliance) are the ones that make the product
  trustworthy; splitting them creates lock-in and two code bases.

### Source-available

- Good, because it prevents competing hosted offerings.
- Bad, because it is not open source, fails procurement checks that require an OSI license, and
  discourages contributions.
