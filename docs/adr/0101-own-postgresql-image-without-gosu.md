---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0005 (PostgreSQL as the state store), ADR-0073 (internal TLS)
informed: operators through the change logs, the security officer (scan exceptions)
---

# Ship an own PostgreSQL image without gosu

## Context and problem statement

Compose, the add-on and the backup job of the chart used the official image
`postgres:16.16-alpine`. Every current official tag carries about 30 fixable HIGH and CRITICAL
findings in the Go helper `gosu`, and the Alpine ones a few more in busybox. The image scan
accepts a fixable finding in a third-party image for 14 days at most; the 26 exceptions end on
2026-12-29, and the official image is not rebuilt with a newer `gosu`. The program is not needed:
Studio starts PostgreSQL as user 70 everywhere, and `gosu` only changes from root to that user.

## Decision drivers

- No fixable HIGH or CRITICAL finding in a shipped image, without an exception.
- Existing databases keep their data directory and their indexes.
- Entrypoint, variables and `/docker-entrypoint-initdb.d` stay as operators know them.

## Considered options

1. An own thin image from the official Alpine image.
2. The official Debian image, or an image of another vendor.
3. Keep the official image and renew the exceptions.

## Decision outcome

Chosen option 1: `papaia-studio-postgres`, built from `services/postgres/Dockerfile`.

- The base is the official `postgres:16.x-alpine` by digest. `gosu` and its link `su-exec` are
  removed, and exactly the packages with a fix are upgraded to pinned versions. PostgreSQL, musl
  and ICU are the files of the official image.
- The image runs as `70:70`. The entrypoint of the official image is unchanged and still calls
  `gosu` when it starts as root; a script in its place refuses and names the setting to change.
- It is the seventh component image: same version, labels, reproducible build, pin check, scan,
  SBOM and signature as the others (`docs/operations/release.md`).
- `POSTGRES_IMAGE` (Compose), `PAPAIA_STUDIO_POSTGRES_IMAGE` (add-on) and `backup.image` (chart)
  still name another image. In Compose the build is the one-shot service `postgres-image`: Compose
  tags a build with the image name of its service and refuses a name with a digest, so a build at
  the service `postgres` would break the override.

### Consequences

- Good, because the scan passes on both platforms with no exception, and a fix no longer waits
  for a rebuild of the official image.
- Good, because the sort order does not change: no reindex and no dump and restore. Checked with
  data directories of both official digests that 0.2.0 pinned (Alpine 3.24 and 3.25).
- Bad, because the maintainers now follow PostgreSQL and Alpine releases themselves; Dependabot
  proposes the digests, the monthly review and the pull request scan name new findings.
- Bad, because a start as root, which the official image allows, is refused. The deployments of
  this repository never did that.
- Neutral, because the bytes of `gosu` remain in a lower layer of the image, where no container
  can reach them.

### Confirmation

`deploy/tests/test_postgres_image.py` builds the image and checks the user, the refusal as root,
a hardened first start with the init script, the override variables and the versions of musl and
ICU. `tests/repo/test_release_images.py` keeps the seven images in one list, and the workflow
"Images" scans both platforms.

## Pros and cons of the options

### Option 2: Debian or another vendor

- Good, because some of them carry fewer findings.
- Bad, because another C library sorts text differently. Indexes on text of an existing database
  are then wrong without any message until they are rebuilt.

### Option 3: renew the exceptions

- Bad, because the rule allows no renewal without a countersignature, and the number of findings
  grows with every Go release.

## More information

A move to another base digest, minor or major version follows `docs/operations/release.md`,
section "The PostgreSQL image".
