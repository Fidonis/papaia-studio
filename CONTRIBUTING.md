# Contributing to papaia Studio

Thank you for helping to improve papaia Studio. This document describes how changes get from an idea
to `main`.

## Before you start

- **Questions and ideas** go to [GitHub Discussions](https://github.com/Fidonis/papaia-studio/discussions).
- **Bugs, features and documentation gaps** go to [issues](https://github.com/Fidonis/papaia-studio/issues/new/choose),
  using the issue forms (`[Bug]:`, `[Feature]:`, `[Docs]:`).
- **Security problems** never go to public issues: see [SECURITY.md](SECURITY.md).
- **Architectural changes** (anything that changes the [specification](docs/architecture/spec.md),
  the security model, a public protocol or a dependency of the stack) need an
  [architecture decision record](docs/adr/) first. Copy `docs/adr/0000-template.md`, take the next
  free number and open the ADR as its own pull request or together with the change.

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Development setup

Requirements: Python ≥ 3.12, [uv](https://docs.astral.sh/uv/), Node.js ≥ 22, Docker with Compose v2,
GNU Make. Optional locally (always run in CI): `shellcheck`, `hadolint`, `pre-commit`, `syft`.

```sh
make bootstrap   # uv sync --all-packages, npm ci, pre-commit install
```

| Target | Purpose |
|---|---|
| `make help` | List all targets |
| `make lint` | Repository checks (below), ruff, mypy (strict), eslint, tsc, yamllint, shellcheck, hadolint |
| `make check-words` | Denied terms with the word list of the papaia contract package (part of `lint`) |
| `make check-glossary` | Glossary word check (W1-W5) of the contract package over the console texts, the TSX text nodes, the gateway's messages, the mail templates and `docs/guides`; the console catalogues are exported to `i18n/export/{de,en}.json` first (`make i18n-export`, checked for staleness). Any finding fails; there is no list of known findings (part of `lint`) |
| `make check-licenses` | Licenses of every locked Python and npm dependency against the shared policy; exceptions in `license-exceptions.toml` (ADR-0075) |
| `make check-static` | Static suite of the contract package over the server code: no generated code run, no query text built from data; exceptions in `static-exceptions.toml` |
| `make check-skips` | Every skipped test is registered with kind and reason in `tests/skip-register.toml` |
| `make test` | `test-py` (pytest with coverage per package), `test-ts` (vitest), `test-deploy`, `test-templates`, `test-repo` (CI definition and repository checks) and `test-i18n` (console text export) |
| `make test-pairing` | Pairing tests against a running environment (below); not part of `make test` |
| `make e2e` | Playwright suite against a running stack |
| `make build-images` | Build all component images |
| `make sbom` | CycloneDX SBOMs for the source tree and built images |
| `make compose-up` / `make compose-down` | Start / stop the standalone stack |

Run `make lint test` before pushing. CI runs the same targets.

The repository checks and the services use the papaia contract package (kit). Its release wheel
lies under `vendor/papaia-kit/<version>/`, pinned with its SHA-256 in `kit.lock` and `uv.lock`;
its npm package `@papaia/kit` (the console's class names and helpers, and the browser tools of the
design check) lies under `vendor/papaia-kit/js/`, pinned in `vendor/papaia-kit/js/kit-js.lock` and
`package-lock.json`. To move to a new kit release, copy the wheel, the npm package and the locks of
that release unchanged, point `pyproject.toml` (`papaia-kit==<version>` in the root and every
member, `[tool.uv.sources]`) and `apps/console/package.json` at the new files, run `uv lock`,
`npm install`, `make kit-specimen` and `npm run messages:sync -w @papaia-studio/console`, name the
new version in `apps/console/index.html`, `apps/console/public/offline.html` and `sw.js`,
`deploy/compose/docker-compose.yml` and `THIRD_PARTY_LICENSES.md`, and remove the old files;
`tests/repo/test_kit_lock.py`, `test_kit_pages.py` and `test_kit_version_references.py` check that
all of them agree. A released database migration never follows the kit (ADR-0084).

The console serves the kit's stylesheet, fonts, symbols and scripts under `/_kit/<version>/`
(copied from the wheel by `apps/console/scripts/kit-assets.mjs` before every build) and the
kit's specimen page under `/_kit/specimen`. Every page carries `<meta name="papaia-kit">`.
`make design` runs the kit's design check (`pk-conform --design`) over the pages of
`ui/pages.yaml` in both themes, as the CI job `design` does; findings that only the shell
adoption or the page rebuild remove are listed with their ticket in `ui/design-known.yaml`.

### Test levels

The pull request run holds only tests that pass on a fresh checkout with the CI tools (Docker
for throwaway databases included). Tests that need a live environment are **pairing tests**:

- Python: marked `@pytest.mark.pairing`. `make test` and CI deselect them (`-m "not pairing"`);
  `make test-pairing` runs them and they fail when their environment is missing. Today: the
  MS SQL data views (`make mssql-test-up`, see `docs/connectors/data-views-mssql.md`).
- Playwright: the full-stack, rights-proof, Entra and mail suites run against their overlays
  (`make rights-proof-test`, `make entra-test`, `make mail-test`) and nightly, never in the
  pull request run.

A test never skips because an environment variable is missing; `make check-skips` fails on such a
skip. Every other skip is listed in `tests/skip-register.toml`, pending work with an open issue.

## Branches

Branch from `main` (or from the milestone branch `releases/<x.y.z>` the change targets) and use a
prefix that matches the change:

| Prefix | Use for |
|---|---|
| `feat/<short>` | new user-facing functionality |
| `fix/<short>` | bug fixes |
| `docs/<short>` | documentation only |
| `chore/<short>` | maintenance, dependency bumps |
| `ci/<short>` | CI/CD configuration |
| `refactor/<short>` | code changes without behaviour change |
| `test/<short>` | adding or fixing tests |

Never push directly to `main` or `releases/*`, and never force-push shared branches.

## Commits and pull requests

- **Conventional Commits** for the pull request title, which becomes the squash commit:
  `<type>(<optional scope>)[!]: <subject>`. Types: `feat`, `fix`, `docs`, `refactor`, `perf`,
  `style`, `test`, `ci`, `build`, `chore`, `revert`. Subjects are lowercase, imperative, without a
  trailing period. `!` marks a breaking change. CI checks the title.
  Examples: `feat(gateway): mint audience-bound tokens per connector call`,
  `fix(console): keep the frame bar above app overlays`.
- **Squash-merge.** Commit messages on feature branches may be informal; the PR title counts. One
  exception: a pull request into `releases/<x.y.z>` that changes an image input and carries the pins of the
  add-on is merged with a merge commit, because a squash changes every image digest
  ([release.md](docs/operations/release.md#pin-check-on-release-branches)).
  Milestone branches are integrated into `main` with a merge commit at release time.
- **Fill in the pull request template**: summary, linked issues (`Closes #123`), type of change,
  test plan, checklist.
- **One topic per pull request.** Small pull requests are reviewed faster.
- **Tests and docs ship with the change.** New behaviour needs tests; changed behaviour needs
  updated docs and a `CHANGELOG.md` entry under *Unreleased*.
- Cross-repository references use `<owner>/<repo>#<number>`.

## Developer Certificate of Origin (DCO)

Every commit must be signed off to certify the [Developer Certificate of Origin 1.1](https://developercertificate.org/):

```sh
git commit -s -m "feat(core): add capability diff for store schema"
```

This adds `Signed-off-by: Your Name <you@example.com>` to the commit message. The name and address
must match the commit author. Pull requests with unsigned commits cannot be merged; the `DCO` CI
job checks every commit of a pull request.

## Code standards

- **Python**: typed throughout (`mypy --strict`), `ruff` lint and format, `pytest` with coverage
  (≥ 85 % lines for `core`, `gateway` and `control-plane`). Docstrings explain *why*, not *what*.
- **TypeScript**: `strict` compiler settings, `eslint` with type-aware rules, `vitest`.
- **Shell**: `set -euo pipefail`, `shellcheck` clean.
- **YAML**: `yamllint --strict` clean, two-space indentation.
- **Dockerfiles**: `hadolint` clean, non-root user, minimal base image.
- **No placeholders that pretend to work.** Deliberately missing functionality raises an explicit
  error (for example `NotImplementedError`) with a clear message.
- **Vendor-neutral wording.** Refer to language models as "LLM" and to compatible backends as
  "chat completions compatible".
- **No secrets** in the repository, including tests and fixtures. Demo and fixture data is synthetic.

## Reviews

Code owners are requested automatically (see `.github/CODEOWNERS`). A pull request needs one
approving review from a maintainer and a green CI. Reviewers check correctness, security impact,
tests, documentation and consistency with the specification and ADRs.

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE), the license of this project.

**File headers.** Source files carry no per-file license header; the root `LICENSE` applies to the
whole tree and ships, together with `THIRD_PARTY_LICENSES.md`, in every container image
(`/usr/share/doc/papaia-studio/`). The one exception is code that is copied *out of* the repository
into other people's projects, such as the SDK files vendored into app templates: those start with
`SPDX-License-Identifier: MIT` and `SPDX-FileCopyrightText: Fidonis GmbH and contributors`
so that they keep their provenance. Vendored third-party files keep their own header and license
file, and `THIRD_PARTY_LICENSES.md` names them; `make check-project-license` enforces both.
