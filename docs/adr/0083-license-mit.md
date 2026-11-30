---
status: accepted
date: 2026-11-23
decision-makers: Fidonis GmbH (maintainers of the papaia modules)
consulted: papaia Studio maintainers
informed: operators and contributors through README, CHANGELOG and THIRD_PARTY_LICENSES.md
---

# License everything under MIT, still without a paid tier

## Context and problem statement

ADR-0004 licensed papaia Studio under Apache-2.0 with a project `NOTICE`. The other papaia modules
are published under MIT, and the maintainers decided that every module uses the same license, so
that operators and procurement review one license for the whole stack and code can move between
modules without a license boundary. Which license does Studio carry, and does anything change for
the "no paid tier" part of ADR-0004?

## Decision drivers

- One license across the papaia modules (platform, add-ons, kit, Studio).
- Acceptance by enterprise legal and procurement departments.
- No lock-in: customers must be able to run, fork and extend everything, including governance features.
- Only Fidonis authors have contributed so far, so the project can relicense its own code.
- Bundled third-party material must keep its license and the notices that license requires.

## Considered options

1. MIT for the whole repository, no paid tier
2. Keep Apache-2.0 (ADR-0004)

## Decision outcome

Chosen option: **1, MIT for everything, with no paid tier and no feature held back.** This
supersedes ADR-0004; its "no paid tier" part is unchanged.

- `LICENSE` holds the MIT text with `Copyright (c) 2026 Fidonis GmbH and contributors`. The
  project `NOTICE` is removed; MIT has none.
- Every `pyproject.toml`, `package.json`, the workspace entries of the npm lock files, the Helm
  chart (`license`, `artifacthub.io/license`), the OpenAPI document and the
  `org.opencontainers.image.licenses` label of every image declare `MIT`.
- Files copied out of the repository keep their SPDX header, now `SPDX-License-Identifier: MIT`.
- Third-party material keeps its own license. `THIRD_PARTY_LICENSES.md` lists every vendored
  component with its license file, reproduces the notices that bundled Apache-2.0 components
  require (the contract package), and points to the dependency license check and the SBOMs for
  everything installed from the lock files. Every image ships it next to `LICENSE` in
  `/usr/share/doc/papaia-studio/`.
- Contributions are accepted under MIT with a DCO sign-off.
- Rights check: every commit in the history up to this decision is authored by a Fidonis author or
  is an automated dependency version update; no third-party contribution needs a relicensing
  consent.

### Consequences

- Good, because one license covers the papaia stack; operators read and approve it once.
- Good, because MIT is on practically every corporate allow-list and is compatible with the
  dependency ecosystem.
- Neutral, because MIT has no explicit patent grant; the project accepts this for one license
  across all modules. Contributions remain signed off under the DCO.
- Neutral, because dependencies under strong copyleft licenses (GPL, AGPL, SSPL) still cannot be
  bundled; the CI dependency review denies them as before.
- Bad, because copies distributed before this change were licensed under Apache-2.0 and keep that
  license.

### Confirmation

`make check-project-license` (`scripts/ci/license_check.py`, also run in the pull request CI) fails
on any project license other than MIT in `LICENSE`, package metadata, lock files, the Helm chart or
image labels, on a project `NOTICE`, on an Apache-2.0 SPDX header in a project file, on Apache-2.0
named as the project license outside the third-party listings and vendored files, and on a
vendored license file that `THIRD_PARTY_LICENSES.md` does not name.

## Pros and cons of the options

### MIT

- Good, because it is short, permissive and the license of the other papaia modules.
- Bad, because it has no explicit patent grant.

### Apache-2.0

- Good, because of the explicit patent grant and patent-retaliation clause.
- Bad, because Studio would be the only module under a different license, with its own `NOTICE`
  obligations for everyone who redistributes it.
