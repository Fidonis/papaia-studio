---
status: accepted
date: 2026-12-31
decision-makers: papaia Studio maintainers
consulted: ADR-0038, ADR-0058, ADR-0089, ADR-0116
informed: authors, reviewers, administrators
---

# Existing apps get the current block runtime through a draft commit their owners start

## Context and problem statement

Every block app vendors the block runtime and the SDK (`vendor/papaia-studio-blocks/`,
`vendor/papaia-studio-sdk/`, plus the vetted Preact, htm and Chart.js). A draft keeps the copy it was
built with, and so does every new version of it. A fix of `packages/blocks` therefore reaches only apps
built after it: in the 0.4.0 live test an app from before the file column fix still showed file columns
as the bare word "file", although the fix had shipped.

`papaia_studio_core/vetted/block-runtime.json` (ADR-0089) lists the SHA-384 of the runtime's code per
version, but the build script overwrote the entry of the current version on every change, so an earlier
build of the same version was no longer recognised at all: the platform could not tell an outdated
vetted copy from code changed by hand.

A second gap made it worse: the builder image copied `templates/*/vendor` from the working tree
(`COPY . .`), where `make suite-demo-up` regenerated it only after `up --build`. The first image after a
change of the runtime shipped the previous one.

## Decision drivers

- A released app runs exactly what was reviewed; nothing changes it behind the reviewers' back.
- The owners decide when their app takes the new runtime, and they see what changes.
- The app's own files (screens, code, manifest) stay as they are.
- Use the existing pipeline: commit, checks, submit, review, release.
- Tell an earlier vetted runtime from code changed by hand; replace only the former.
- Images always carry the runtime of their own commit.

## Considered options

1. Owners bring the current runtime into the draft with one action; it is an ordinary draft commit
   that goes through the checks and the review.
2. The platform replaces the runtime of released apps automatically at the next start.
3. The app host serves the runtime from the platform instead of the bundle (no vendored copy).

## Decision outcome

Chosen option 1. Option 2 would change released code without review and break the guarantee of
ADR-0038 that the release is the reviewed bundle. Option 3 changes the bundle contract of every app,
the display-only statement of ADR-0089 and offline apps; it may follow later, but it does not help the
apps that exist now.

### Recognising the runtime

- `block-runtime.json` keeps the runtime of each version; the newest is the one this release ships.
- `block-runtime-history.json` keeps every build that a later one replaced (filled from the history of
  `block-runtime.json` back to 0.2.0) and the lines of `packages/blocks/CHANGELOG.md` per version.
  `templates/scripts/block_runtime.py` moves a replaced build there; it never leaves that list. The
  template check fails when either file does not match the built runtime or the change list.
- `papaia_studio_core.block_runtime.runtime_state` compares the code files (`*.js` below the two runtime
  folders) of a bundle: `current` (equal to the current build for the folders the app has), `outdated`
  (every file equals a vetted build, but not the current one), `unknown` (some file matches no vetted
  build) or `none` (no runtime). An app with the SDK alone is judged on the SDK alone.
- `shows_only` (ADR-0089) still reads `block-runtime.json` alone: an app with an earlier build loses
  the mark "only shows data" until its owners bring the current runtime in.
- During the development of a version every build carries the same version number, so the app's page
  names the builds instead of the versions when both are equal.

### Bringing the current runtime in

- `GET /apps/{id}/block-runtime` answers owners and reviewers with the state of the draft and of the
  running release, the change lines of every newer version and of the unreleased changes (at most 40),
  and `may_upgrade` (owner, draft outdated).
- `POST /apps/{id}/block-runtime:upgrade` (owners) replaces the runtime folders the draft has with the
  current files, removes files the current runtime no longer has, adds the libraries the runtime uses
  to a block app, and leaves every other file alone. It is one commit on the draft (`via = ui`, the
  message names both builds), the check pipeline runs on the result and the answer carries the report.
  A draft that is not outdated is refused (`block_runtime_current`, `block_runtime_none`,
  `block_runtime_unknown`). Like every draft commit it needs no step-up; it goes live only through the
  normal release path (submit, review route, promote).
- The current files come from a bundle of the built-in catalog whose code equals the current build
  (every bundle there is built with the vendored runtime, ADR-0116); no second copy ships.
- The app's page shows "Bausteine aktualisieren" with the versions and the change lines when the draft
  or the release is outdated. A released app keeps running its reviewed version; the page says so.
- `GET /inventory/block-runtime` lists the apps with an outdated draft or running release for inventory
  readers; the inventory page shows them. The state of a commit is cached by commit.

### Apps from catalogs

- Taking an app over and a catalog upgrade (ADR-0116) put the current runtime into a bundle that carries
  an earlier vetted one, so a catalog built with an older runtime still brings the current one.
- Whether such an app is "adapted" is judged without the runtime folders: the runtime is platform code,
  so an upgraded runtime does not mark the app as adapted. A built-in catalog app keeps its version
  when only the runtime changed; the upgrade above reaches it like every other app.

### Images

- The builder image builds the SDK and the block runtime and vendors them into the templates in a
  stage of its own, from the sources of the same commit. `.dockerignore` keeps generated vendor folders
  and `app.screens.js` of the working tree out of every build context.

### Consequences

- Good, because a fix of the runtime reaches existing apps through the normal review, and owners see
  what it changes.
- Good, because a hand-changed runtime is never overwritten silently.
- Bad, because the history file grows by one entry (about 1.5 KiB) per runtime change; it is package
  data of the core and small against the catalog bundles.
- Bad, because the change lines are written by hand in English; the console shows them as written.
- Neutral, because every outdated app needs its own review; a bulk upgrade for administrators may follow.

### Confirmation

Core tests for the states, the upgrade (own files unchanged, dropped files removed, SDK-only apps), the
history and the change lines; control-plane tests for the routes, an end-to-end upgrade of an outdated
draft whose checks pass, the refusal of a hand-changed runtime, the inventory list and the catalog
import; the step-up classification; console tests with axe for the app's page block and the inventory
list.
