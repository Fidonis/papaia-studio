---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: design review (RF-04)
---

# Argument constraints use a closed operator set, not a general policy language

## Context and problem statement

Permissions can restrict tool arguments, for example "document search only with tag
`purchasing`" ([spec §5.2](../architecture/spec.md)). The design review recommended an existing
policy engine (Cedar or OPA/Rego) instead of a home-grown language, and noted that argument
policies require knowing each tool's semantics.

## Decision drivers

- Constraints must be reviewable by non-developers in the capability diff.
- Evaluation must be deterministic, fast and testable in the pure `papaia_studio_core` package.
- Avoid inventing a policy language.
- Tool semantics are only known from pinned schemas.

## Considered options

1. Embed a general policy engine (Cedar, OPA/Rego) for argument constraints
2. A closed set of operators on arguments, validated against the pinned tool schema
3. No argument constraints; rely on connector-side ACLs

## Decision outcome

Chosen option: **2**.

- Operators (`papaia_studio_core.manifest.ArgumentConstraint`): `eq`, `in` (mutually exclusive with
  `eq`), `prefix` for strings (path-traversal and non-normalised values rejected), and `max_rows`,
  which the gateway turns into a result-size obligation. List-valued arguments must be non-empty
  and every element must pass. Keys are argument names or dotted paths into nested objects.
- A missing argument fails `eq`, `in` and `prefix` (an absent filter would mean an unfiltered call)
  and passes a pure `max_rows` constraint, which is then enforced on the result.
- View parameters use `from_claim` or a fixed `value` to bind a parameter to a user claim; this is
  not available to app code.
- This is not a policy language: no expressions, no functions, no cross-argument logic. Anything
  more complex belongs in a data view or in the connector's own authorization.
- Organisation-wide rules (data classes, presets, risk tiers) remain in `papaia_studio_core` code driven
  by YAML presets.

### Consequences

- Good, because reviewers can read constraints in plain language.
- Good, because evaluation is trivial to test exhaustively.
- Bad, because some restrictions cannot be expressed; they must move into views or connectors.
- Neutral, because a general engine can be added later behind the same interface if real demand
  appears.

### Confirmation

Unit tests in `packages/core` for every operator, missing arguments and list values; gateway tests
for deny reason `constraint`. Validating constraint keys against the pinned tool schema is a
check-pipeline rule.

## More information

Requirement IAM-06. Revisit if pilots show recurring needs that views cannot cover.
