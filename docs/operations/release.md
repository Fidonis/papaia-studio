# Releases and images

How a papaia Studio release is cut, which images it ships and how an operator
checks them. The rules are enforced by `scripts/ci/release_check.py`
(`make check-release`, part of `make lint` and of every pull request) and by
the workflow `Images` (`.github/workflows/images.yml`).

## One version

- The project version is the `version` of `packages/core/pyproject.toml`
  (`X.Y.Z`). Every Python member, every npm workspace, `uv.lock`,
  `package-lock.json`, the add-on manifest (`deploy/papaia-addon/papaia-app.yaml`
  and its Studio components), the Helm chart (`version`, `appVersion`), the
  Compose defaults (also those of the overlays) and the README status name the same version; the check
  fails on any drift.
- The release tag is `vX.Y.Z` and names that version.

## Images

| Image | Dockerfile |
|---|---|
| `ghcr.io/fidonis/papaia-studio-gateway` | `services/gateway/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-control-plane` | `services/control-plane/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-app-host` | `services/app-host/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-console` | `apps/console/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-builder-mcp` | `packages/builder-mcp/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-demo-connector` | `services/demo-connector/Dockerfile` |
| `ghcr.io/fidonis/papaia-studio-postgres` | `services/postgres/Dockerfile` |

Every image:

- is built for `linux/amd64` and `linux/arm64` on release branches and on
  release, with the pin check;
- has its base images pinned by tag and digest;
- runs as user `10001:10001`, never root (the add-on runs the control plane as the account of
  the core's configuration directory, ADR-0087); PostgreSQL runs as `70:70`. The Compose files add a read-only root
  file system, `cap_drop: [ALL]` and `no-new-privileges` for every service
  (`deploy/tests/test_compose_hardening.py`);
- carries the labels `org.opencontainers.image.version` (project version),
  `org.opencontainers.image.revision` (commit; in the reproducible build the
  last commit that changed an image input) and
  `de.fidonis.papaia-kit.version` (version of the papaia contract package in
  `kit.lock`). The build refuses to run without `VERSION` and `KIT_VERSION`.

Read the labels of an image:

```bash
docker image inspect ghcr.io/fidonis/papaia-studio-gateway:<version> \
  --format '{{ json .Config.Labels }}'
```

### Images in the add-on bundle

`deploy/papaia-addon/docker-compose.yml` names every image, the seven Studio
images included, by version **and** digest (`name:version@sha256:…`); the
Studio images carry the project version. `latest`, `dev`, a branch name or a
missing digest fail the check, and all entries of one image (the control
plane runs four services, the gateway two) name the same digest.
`.env.example` names the same pins and the manifest's `components` the same
versions. `scripts/release_images.py check` (`make check-images`, part of
`make lint` and of the job "Repository checks") holds every compose file of
the add-on to this. The digests of the Studio images of a release stand in its
release notes.

### Reproducible build, pin and verify

`scripts/release_images.py` builds the seven images so that the same tree gives
the same digests, and writes and checks the pins:

| Target | Effect |
|---|---|
| `make image-build` | builds each image for `linux/amd64` and `linux/arm64` into `dist/images/<component>.oci.tar` (one OCI archive with both platforms) and prints `name:version@digest`; nothing is pushed or loaded |
| `make image-pin` | writes the digests of the last `image-build` (or those given in `IMAGE_DIGESTS`) into the compose file and `.env.example`, then runs the check |
| `make image-verify-pin` | builds again and fails when a digest differs from the pin (`make image-build IMAGE_BUILD_FLAGS=--verify-pin` does the same) |
| `make image-summary` | Markdown of the last `image-build`: each built reference, whether it equals the pin, the manifest digest of each platform and the `make image-pin` call for this build |
| `make image-layouts` | unpacks the archives of the last `image-build` into one OCI layout per image and platform (`dist/images/<component>.<arch>`, for the scanner) and prints reference, platform and layout |
| `make build-images` | unchanged: the quick single-platform `docker build` for development, not for pins |

What makes the build reproducible:

- BuildKit `docker.io/moby/buildkit:v0.27.1` pinned by digest, in a
  `docker-container` builder (`IMAGE_BUILDER`, default `papaia-studio-images`,
  created on first use; an existing builder of another BuildKit is refused);
- every base image pinned by digest (`make check-release`), every dependency
  from the lock files;
- `SOURCE_DATE_EPOCH` = commit time of the last commit that changed an image
  input (`INPUTS` in the script: what the Dockerfiles copy, the Python
  workspace and the ignore files); the build stages declare it, so the installers in them see
  that time; layer times are rewritten to it;
- no file that records the time of the build: the Python images drop uv's
  `uv_cache.json` (installer state of the local packages) and its `RECORD`
  line and the logs of `apt`, `dpkg` and `update-alternatives`, the console
  and PostgreSQL images drop `/var/log/apk.log`;
- Python bytecode compiled by one process in a fixed order (`compileall -j 1`,
  fixed hash seed): the parallel workers of uv now and then write another,
  equally valid file for the same source, and with it another digest;
- the revision label names that same commit, so writing the pins (which
  changes no input) does not change the images it pins;
- the build context is a clean export of the inputs at that commit
  (`git archive`, modes 0644/0755), never the working tree: files git
  ignores (the SDK copies under `templates/*/vendor/`, the generated
  `templates/block-app/app.screens.js`, local builds) and every path that is
  not an input cannot reach an image, so one commit gives the same context
  before and after `make lint` and on a fresh CI checkout;
- no provenance or SBOM attestation inside the index (the SBOM is attached
  by the signing step of the release job, which pushes this same index); the
  build refuses uncommitted inputs.

Pin and check:

```bash
make image-build                 # prints the seven references
make image-pin                   # compose file and .env.example
make image-verify-pin            # rebuild, compare with the pins
uv run --locked python scripts/release_images.py built   # references of the last build
```

`IMAGE_BUILD_FLAGS=--no-cache` builds without the builder's cache.

**Emulation.** A local linux/amd64 build on an arm64 workstation runs under
emulation and does not give the digest of the CI runner (the arm64 half
does); the release digest is the one of the CI build. Pins for a release are
therefore taken from the CI build of the commit and checked there with
`image-verify-pin`; a pin from a workstation is only a provisional one.
The console (JavaScript and CSS) is the exception: its stage runs on the
building machine (`--platform=$BUILDPLATFORM`) for both platforms, because its
output is the same everywhere and node is not reliable under emulation.

### The PostgreSQL image

`papaia-studio-postgres` is the official PostgreSQL 16 image on Alpine without its helper `gosu`
(ADR-0101). It runs as `70:70` and refuses to start as root. Its tag is the Studio version; the
PostgreSQL version stands in the base image named in the Dockerfile and in `postgres --version`.

Before the base moves to another digest, compare it with the digest pinned until then:

1. `postgres --version`: the same major version. A new major version needs `pg_upgrade` or a dump
   and restore, never only a new image.
2. `apk list --installed`: the same versions of `musl`, `icu-libs` and `icu-data-full`. They sort
   text, and an index built with another order gives wrong answers without a message.
   `deploy/tests/test_postgres_image.py` holds the versions and fails when one moves.
3. If one of them moves, open a data directory of the old image with the new one: compare
   `collversion` with `pg_collation_actual_version(oid)` in `pg_collation` and run
   `pg_amcheck --heapallindexed --parent-check` over text indexes. PostgreSQL records no version
   for the C library on Alpine, so a clean ICU comparison alone proves nothing for the default
   collation. When the order moved, the release needs `REINDEX DATABASE` in its upgrade notes.
4. Drop the upgraded packages from the Dockerfile that the new base already carries.

### Pin check on release branches

The workflow "Images" runs on every push to a `releases/` branch and on
every pull request into one (job "Images with the pin check (both
platforms)"): `make image-build IMAGE_BUILD_FLAGS=--verify-pin` builds the seven
images for both platforms on the CI runner and fails when a digest differs
from the pin of the add-on; both platforms of every image are scanned with the
same gate as below (`make image-layouts`, report artifact
`image-scan-release-branch`). Nothing is pushed and the job holds no secret.
The step summary of the run, written also after a failed pin check, lists the
seven built references, their state against the pin and the manifest digest of
each platform, and ends with the `make image-pin` call for exactly this
build. Pull requests into other branches keep the single-platform build.

A pull request runs the workflow when it changes an image input
(`release_images.INPUTS`: the build context, the lock files, the ignore files,
`LICENSE`, `THIRD_PARTY_LICENSES.md`, `vendor/`), the build definition
(`scripts/release_images.py`, `Makefile`), the add-on (`deploy/papaia-addon/`,
where the pins are) or the scan setup; the path filter of `images.yml` lists
them and a repository test keeps it complete. A change of any input moves the
revision and time of the images and so their digests; a pull request that
touches none of these paths cannot change a digest or a pin and runs no pin
check. The push run on the release branch after every merge checks the pins
again, whatever the merge changed.

The console and gateway images bundle the console with rolldown and
lightningcss, whose code for each platform comes from an optional dependency
(`@rolldown/binding-linux-x64-musl` on Alpine for amd64). npm skips an optional
dependency it cannot fetch or unpack without failing, so the image step checks
right after `npm ci` that the binding of its platform is installed
(`apps/console/scripts/native-bindings.mjs`), installs once more when it is
not, and fails with the missing package named when it is still missing. The
lockfile must carry a binding of every native package for both platforms and
the C library of the Node base image; `tests/repo/test_native_bindings.py`
holds it to that and every image `npm ci` to keeping optional dependencies.

Pin a release branch:

1. Push the branch (or the pull request into the release branch); the run
   fails the pin check while the pins are stale.
2. Take the call from the step summary of that run and write it, for example
   `make image-pin IMAGE_DIGESTS="console=sha256:... gateway=sha256:..."`
   with all seven digests. Never pin a digest of a local build: on an arm64
   workstation the amd64 half is built under emulation.
3. Commit the pins (they change no image input, so the images stay the same)
   and push again; the run must now pass the pin check.
4. **Merge a pull request that changes an image input with a merge commit, not
   with a squash.** Revision label and build time come from the last commit
   that changed an input; a squash writes a new one, and with it every digest
   changes. The pin commit is the last change before the merge, and the push
   run on the release branch after the merge must pass with the same digests.
   When a squash happened anyway, that run fails and prints the new call:
   write those pins in a second pull request. A pin changes no input, so this
   one may be squashed.

On release, the job of each image builds again with the pin check, pushes
that same build by digest (`scripts/release_images.py push`, no tag yet),
compares the pushed digest with the pin and only then writes the tag
`name:version`; the registry must serve that digest for the tag. Scan,
signature, SBOM attestation and the release notes name this digest. A digest
other than the pin fails the job before anything is tagged or signed.

Such a failed release push can leave an untagged, digest-only index in the
package of that image in GHCR (the push by digest comes before the
comparison). It carries no tag, signature or attestation and nothing refers to
it; delete that version in the GHCR package settings. The pin check before the
GHCR login makes this case unlikely: the release job pushes only after the
same build gave the pinned digest.

## Vulnerability scan

Trivy (the same scanner as the core's `image-scan`) checks every built image
and every pinned third-party image. The scanner always writes the complete
JSON report (every severity, fixed and unfixed); the scan gate
`scripts/ci/image_scan_gate.py` decides from it:

| Finding | Effect |
|---|---|
| CRITICAL or HIGH with an available fix (`FixedVersion` set) | fails the scan, unless a 14-day third-party entry covers it |
| CRITICAL or HIGH without a fix | passes; listed in the report and reviewed monthly |
| MEDIUM, LOW, UNKNOWN | counted, not gated |

The gate prints ids, packages, versions and severities only, never the titles
or descriptions of the report. The release notes justify every remaining HIGH
finding (all without a fix, from `no-fix.txt`) one by one (PLT-36-A4).

**Report.** Every run of the workflow `Images` keeps, per component, the
artifact `image-scan-<component>` for 90 days: the JSON reports (one per
platform) and `no-fix.txt`, one line per finding without a fix (image,
platform, id, package, installed version, severity). The counts per image
and platform (failing, excepted, without fix, medium, low, unknown) stand in
the job's step summary (`$GITHUB_STEP_SUMMARY`). Locally, `make image-scan`
writes the same reports and `dist/scan/no-fix.txt`. The workflow runs on pull
requests, on the first of each month on the default branch, and on demand
(`workflow_dispatch`, for example on the milestone branch). A self test runs on
every pull request (`make check-scan-gate`, job "Repository checks"): a
seeded report with a fixable CRITICAL and HIGH finding must fail the gate, a
seeded report with findings without a fix must pass it.

**Exceptions.** `.trivyignore.yaml` holds the only exceptions, and only for
third-party images. Own images take no exception for a finding with a fix:
the image is rebuilt or re-pinned. A third-party image whose distribution
already ships the fixed package while the upstream image is not rebuilt yet
may get one narrow entry for at most 14 days:

```yaml
vulnerabilities:
  - id: CVE-YYYY-NNNNN
    image: docker.io/library/<name>@sha256:<digest>  # the digest pinned in the add-on bundle
    package: <package>
    reason: Distribution fix available, upstream image not rebuilt yet.
    added: YYYY-MM-DD
    expires: YYYY-MM-DD          # at most 14 days after added
    countersignature: pending    # the security officer's countersignature
```

The gate refuses an entry without a digest, with a term longer than 14 days,
dated in the future, for a digest that is no longer pinned in
`deploy/papaia-addon/docker-compose.yml`, for an own image, or one that covers
a finding without a fix (such findings need no entry; the report lists them).
An expired or refused entry fails the scan. Since ADR-0101 the add-on names no third-party image,
and the file holds no entry. Entries need the security
officer's countersignature before a release, like every other exception: on a
published release the workflow runs the gate with `--release`, which refuses
an entry whose countersignature is still `pending`.

Locally (Docker required):

```bash
make build-images image-scan
```

The dependency scan of the lock files (`Security` workflow, job `trivy`) runs
on every pull request and nightly against the default branch.

### Monthly review

On the first working day of each month a maintainer reads `no-fix.txt` of the
latest run of the workflow `Images` on the milestone or default branch (the
scheduled run of the first, or a run started by hand), and `dist/scan/no-fix.txt`
of `make image-scan` for the third-party images. Where a fix has appeared, the
image is rebuilt or re-pinned (until then the finding fails the scan). The
maintainer then adds one row here:

| Date | Run | Without fix per image | Actions |
|---|---|---|---|
| 2026-12-26 (due 2026-12-01) | [51952803392](https://github.com/Fidonis/papaia-studio/actions/runs/51952803392), `releases/0.3.0` at `68c33bbc`, both platforms | gateway, control plane, app host, builder MCP, demo connector: 2 critical, 87 high each, all in Debian 12 packages of the common base; console and PostgreSQL: 0 | None possible: Debian 12 ships no fixed package. |

What the review of 2026-12-26 found, the same in all five Python based images:

- `zlib1g`, CVE-2023-45853 (critical): the flaw is in MiniZip, which Debian does not build into this package.
- `libsqlite3-0`, CVE-2025-7458 (critical) and 7 high: no service of Studio opens an SQLite database.
- The four `krb5` libraries (68 of the 87 high findings): no service of Studio uses Kerberos.
- `dpkg`, `gzip`, `perl-base`, `ncurses`, `libacl1`, `libsystemd0`, `libudev1` and `glibc` (12 high): packages of the base
  system. The containers never run as root and have a read-only file system and no capability.

State at the last pin (Trivy 0.70.0, 2026-11-21, recorded under the earlier
rule that gated only critical findings; the row of PostgreSQL is of
2026-12-24):

| Image | Critical | High (reason) |
|---|---|---|
| `python:3.12-slim-bookworm` (base of five images) | 0 | 0 |
| `nginxinc/nginx-unprivileged:1.30.6-alpine` (base of the console) | 0 after the pinned package updates in the Dockerfile (nginx 1.30.7, brotli, musl, zlib); unused modules and curl removed | 0 |
| `papaia-studio-postgres` (from `postgres:16.16-alpine`) | 0 | 0 after `gosu` is removed and busybox and `krb5-libs` are upgraded (ADR-0101); the base alone: 33 fixable findings, 30 of them in `gosu`, on both platforms |
| `alpine/socat:1.8.1.3` | 0 | 0 |

Since 2026-11-27 the pinned `python:3.12-slim-bookworm` digest has one fixable
HIGH finding, CVE-2025-6020 in the four pam packages (1.5.2-6+deb12u2, fixed
in 1.5.2-6+deb12u3), and no digest of the tag carries the fix yet. The runtime
stage of the five Python based images upgrades exactly these packages to the
fixed version (one apt step, package lists removed); the step goes away with
the next base re-pin that includes the fix. `tests/repo/test_base_image_pin.py`
fails while the vulnerable digest is pinned without that step.

## Signature and SBOM

On release the workflow signs the digest of every image with the release key
(cosign 2.4.1, `cosign sign --key`, no upload to the public transparency log)
into `ghcr.io/fidonis/papaia-signatures`, the repository the core reads
signatures from. A CycloneDX SBOM (syft) is attached as a signed attestation
and as a release asset. The provenance of the build (SLSA, one predicate per
platform from the buildx record of the push, `BUILDX_METADATA_PROVENANCE=max`)
is attached as a signed attestation of type `slsaprovenance`; it stays outside
the index, so the pushed digest is the pinned one. The predicate is SLSA
v0.2 (top-level `buildType`, `builder`, `invocation`, key
`buildx.build.provenance/<platform>` of the record); checked with buildx 0.31.1
and BuildKit v0.27.1. The buildx client on the runner is not pinned: should a
later buildx write another predicate format or key, the push stops after the
push by digest and before tag, signature or attestation (see above for the
untagged index it leaves). The workflow then verifies
signature and both attestations with `cosign verify` and
`cosign verify-attestation`, and the signature a second time without cosign
with `scripts/ci/verify_signature.py`.

Check an image as an operator (`cosign.pub` is the release public key named in
the suite bill of materials):

```bash
export COSIGN_REPOSITORY=ghcr.io/fidonis/papaia-signatures
cosign verify --key cosign.pub --insecure-ignore-tlog=true \
  ghcr.io/fidonis/papaia-studio-gateway@sha256:<digest>
cosign verify-attestation --key cosign.pub --insecure-ignore-tlog=true --type cyclonedx \
  ghcr.io/fidonis/papaia-studio-gateway@sha256:<digest>
cosign verify-attestation --key cosign.pub --insecure-ignore-tlog=true --type slsaprovenance \
  ghcr.io/fidonis/papaia-studio-gateway@sha256:<digest>
```

Without cosign, on a downloaded signature:

```bash
uv run --locked python scripts/ci/verify_signature.py --key cosign.pub \
  --digest sha256:<digest> --reference ghcr.io/fidonis/papaia-studio-gateway \
  --download signatures.jsonl
```

Repository setup before the first release (owner of the GitHub organisation): secrets
`COSIGN_PRIVATE_KEY` and `COSIGN_PASSWORD`; write access of this repository's
workflow token to the packages `papaia-studio-*` and `papaia-signatures`.

The package `papaia-studio-postgres` is new with 0.3.0. Before that release the owner checks that
the workflow may create packages in the organisation, or, where the package already exists, gives
this repository write access under "Manage Actions access" of the package. GHCR creates a package
as private: right after the first push the owner sets it to public in the package settings (the
organisation must allow public packages). Until then an add-on without registry credentials cannot
pull its database, and the upgrade stops there.

## Cutting a release

Before the cut, on the milestone branch:

1. **Review due?** The monthly review above has a row for the current month.
2. **Changelog.** Move the entries of `## [Unreleased]` in `CHANGELOG.md` into
   `## [X.Y.Z] - YYYY-MM-DD`; leave `## [Unreleased]` empty. Do the same in
   `deploy/papaia-addon/CHANGELOG.md`.
3. **Decisions.** Set every ADR whose feature ships to the status that matches the
   code (`accepted`, `rejected`, `deprecated` or `superseded by ADR-NNNN`):
   `grep -il "status.*proposed" docs/adr/*.md` lists the open ones. The check of step 7
   covers only ADR-0070 to ADR-0074. For 0.3.0 this is done.
4. **Supported versions.** Update the table in `SECURITY.md` and the status in
   `README.md`.
5. **Version.** If it changes, change it in every place listed above; `make
   check-release` lists what is missing.
6. **Pins.** The pins of the add-on come from a CI build, never from a
   workstation: the latest run "Images with the pin check" of this branch is
   green ("Pin a release branch" above). A pin commit names the run it was
   taken from.
7. **Check the cut:** `uv run --locked python scripts/ci/release_check.py --tag vX.Y.Z`.

The release:

8. **Repository setup** (once, see above): the signing secrets, and write access of the
   workflow to **every** package, `papaia-studio-postgres` included, which is new with
   0.3.0.
9. Merge the milestone branch into `main` (`--no-ff`) and publish the release
   `vX.Y.Z` from `main`. The workflow repeats the check of step 7 before it
   builds anything.
10. **Visibility.** Set every new package to public right after the first push, for 0.3.0
    `papaia-studio-postgres`. Check it without a login: `docker logout ghcr.io && docker
    pull ghcr.io/fidonis/papaia-studio-postgres:X.Y.Z`. While it is private, an add-on without
    registry credentials cannot pull its database and every upgrade stops there.
