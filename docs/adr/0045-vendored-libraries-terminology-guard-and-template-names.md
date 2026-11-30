---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0038 (vetted libraries); release 0.2 contract §5 S3, §5 S6, §6 C3
informed: template authors, reviewers, product owner
---

# Vendored libraries stay byte for byte and count as third-party code; template names of release 0.2

## Context and problem statement

The release 0.2 contract (§5 S3) asks for five vetted libraries vendored byte for byte under
`templates/vendor-libs/<name>@<version>/`: Chart.js, uPlot, Preact, htm and Pico CSS. Each file is
pinned by SHA-384, so it cannot be edited. Three of the five libraries contain words that the
project's own text avoids under its vendor-neutral wording rule, in an unrelated, ordinary sense:
the CSS property for the pointer shape (Chart.js, uPlot, Pico CSS, also an option name in uPlot's
API) and two-letter identifiers in minified code (Chart.js).

A second, smaller question: the backlog task text named the new templates `form-with-pdf` and
`datev-csv-dashboard`, the binding contract names them `form-capture` (S6) and `datev-deadlines`
(C3).

## Decision drivers

- Vetted files must be the exact upstream bytes; their hashes are the trust anchor of the
  `dependency.vetted_library` check (ADR-0038).
- The wording rule applies to project-authored text. Third-party code the project does not
  control is already treated as such where it appears (lockfiles, `node_modules`).
- Exceptions must be narrow and visible.

## Considered options

1. Treat directories named like a pinned version (`<name>@<major>.<minor>.<patch>`) as
   third-party code.
2. Vendor only libraries without such words (Preact and htm), defer every chart library.
3. Do not commit the files; download them at build time.
4. Patch the libraries (rename identifiers, drop the CSS property).

## Decision outcome

Chosen option 1. Directories whose name matches `*@[0-9]*.[0-9]*.[0-9]*` hold vendored
third-party releases only; project-authored files in `templates/vendor-libs/` (README, sandbox
probe) follow the wording rule. Option 2 leaves authors without charts, which is the main reason
people reach for external libraries. Option 3 makes the core test "every listed file exists with
that hash" depend on a network step. Option 4 breaks the hash pinning and makes updates
error-prone.

Template names follow the contract: `form-capture` and `datev-deadlines`. The contract is binding
(ADR-0033) and other builders (console template spec, core tests) code against these names. The
task wording is kept as a description in the template READMEs. The additional template
`shift-checklist` (a kiosk-friendly checklist) is not named in the contract and is added without
conflict.

### Consequences

- Good, because all five vetted libraries ship unchanged.
- Good, because the third-party scope is limited to pinned releases.
- Bad, because a project-authored file placed in such a directory would be taken for third-party
  code. Mitigation: `templates/vendor-libs/README.md` states that these directories hold only
  upstream files plus their licence, and the core test compares every listed file's hash.
- Neutral: the product owner may still choose option 2 (remove uPlot, Chart.js and Pico CSS);
  nothing else depends on them.

### Confirmation

The core test compares the hash of every listed file; the vetted-library sandbox suite
(`tests/e2e/vetted-libs.spec.ts`) loads each library from those directories.

## More information

Contract §5 S3 (vetted libraries), §5 S6 (`form-capture`), §6 C3 (`datev-deadlines`);
ADR-0038.
