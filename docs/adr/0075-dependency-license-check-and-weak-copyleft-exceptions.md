---
status: accepted
date: 2026-11-21
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia-kit maintainers (shared license policy)
informed: operators through THIRD_PARTY_LICENSES.md and the release SBOMs
---

# Dependency license check and weak-copyleft exceptions

## Context and problem statement

Every pull request must check the licenses of all locked dependencies against the shared license
policy of the papaia contract package (`papaia-kit licenses check`, policy
`license-policy.toml`). The policy allows permissive licenses, fonts (OFL-1.1) and CC-BY-4.0 data
in the runtime scope. Weak copyleft (MPL-2.0, LGPL) passes in the runtime scope only with an entry
in the repository's `license-exceptions.toml` that names a reason, this ADR, an expiry date and
the approval.

Four runtime dependencies of papaia Studio carry weak copyleft:

- `certifi` (MPL-2.0): the CA bundle used by `httpx` and `requests`.
- `psycopg`, `psycopg-binary`, `psycopg-pool` (LGPL-3.0-only): the PostgreSQL driver of the
  gateway and the control plane.

Some packages need a checked license because their metadata is ambiguous or because a platform
marker keeps them out of the Linux and macOS environments the check runs in.

## Decision drivers

- No dependency reaches an image without a license decision on record.
- Weak copyleft only unmodified, as a separate file loaded at runtime, with an expiry date.
- A license is never guessed: an ambiguous or missing license is checked at its source.

## Considered options

1. Replace the weak-copyleft packages.
2. Keep them unmodified, with an exception per package and version.

## Decision outcome

Chosen option 2.

- `certifi` stays: there is no maintained permissive equivalent that the HTTP clients use, the
  bundle is used unmodified, and MPL-2.0 is file-level copyleft.
- `psycopg` stays: it is the reference PostgreSQL driver for Python (asyncio, pooling, binary
  protocol), installed unmodified from the package index and imported as a separate module, which
  the LGPL allows. `psycopg-binary` ships the same code with the C extension; `psycopg-pool` is
  the pool of the same project.
- Each exception names the exact version; an update needs a new entry, so every version change is
  reviewed. Entries expire on 2027-06-30 and are confirmed again before that.
- Packages with ambiguous metadata get a `[[verified]]` entry with the license checked in the
  distribution or on the package index: `dulwich` (Apache-2.0 OR GPL-2.0-or-later, used under
  Apache-2.0), `pillow` (MIT-CMU; the bundled FreeType is used under its own permissive license),
  `reportlab` (BSD-3-Clause). Packages installed only on other platforms (`colorama`, `jeepney`,
  `secretstorage`, `pywin32`, `pywin32-ctypes`, `tzdata`, `httpx2-jsfetch`) are recorded with the
  license from the package index.

### Consequences

- Good, because `make check-licenses` and the CI job fail on any new dependency whose license
  the policy does not allow, and on any version change of an excepted package.
- Good, because the reasons are on record next to the code that needs them.
- Bad, because every update of `certifi` or `psycopg` needs a reviewed entry.

## More information

- `license-exceptions.toml` holds the entries; `make check-licenses` runs the check.
- The base images of the published images are not covered by this check; they are checked
  together with the image build.
