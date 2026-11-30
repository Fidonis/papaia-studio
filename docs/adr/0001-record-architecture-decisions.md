---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Record architecture decisions as MADR files in the repository

## Context and problem statement

papaia Studio is a security-relevant platform that customers, auditors, data protection officers and
works councils will evaluate. Its design rests on a number of decisions (token model, sandbox,
license, stack) whose reasons must stay traceable long after the people who made them have moved
on. The binding [specification](../architecture/spec.md) says *what* the system does; it needs a
companion that says *why*, and a defined way to change it.

## Decision drivers

- Traceability for audits and security reviews.
- Changes to the specification must be deliberate and reviewable.
- Low ceremony: the format must be plain text, reviewed like code.

## Considered options

- Architecture decision records in [MADR](https://adr.github.io/madr/) format under `docs/adr/`
- Decisions documented only in the specification
- Decisions documented in a wiki or in issue discussions

## Decision outcome

Chosen option: **MADR files under `docs/adr/`**, numbered `NNNN-short-title.md`, starting from
`0000-template.md`. An ADR is proposed in a pull request and accepted according to
[GOVERNANCE.md](../../GOVERNANCE.md). The specification changes only through an accepted ADR, and
the ADR is linked from the changed section.

Accepted ADRs are not rewritten. A changed decision gets a new ADR that supersedes the old one, and
the old one's status is set to `superseded by ADR-NNNN`.

### Consequences

- Good, because the reasoning behind every architectural choice is versioned with the code it
  describes and survives tool and team changes.
- Good, because reviewers and auditors find decisions in one place.
- Bad, because writing an ADR costs time; small, reversible decisions therefore do not need one.

### Confirmation

The pull request template asks whether the specification or the security model changes; if so, a
reviewer requires an ADR before approval.

## Pros and cons of the options

### Decisions only in the specification

- Good, because there is a single document.
- Bad, because the specification would grow a history of rejected alternatives and lose clarity.

### Wiki or issue discussions

- Good, because discussion is easy.
- Bad, because the outcome is scattered, not versioned with the code, and lost on platform changes.
