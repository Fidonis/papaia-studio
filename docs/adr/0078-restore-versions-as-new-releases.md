---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: reviewers (review of restored versions)
informed: app owners through the versions page, auditors through the governance trail
---

# Restore versions as new releases

## Context and problem statement

`rollback` only moved the current-release pointer back to the directly preceding approved
release. Nothing new was recorded, older versions were out of reach, and a rollback to a version
with more rights than the running one went live without a new decision. Owners need to compare
any two versions, restore any approved version, and take a version out of the platform as files
(STU-09, STU-10). App data must not depend on which version runs.

## Decision drivers

- History is never rewritten: every restore is a new, immutable release on the trail.
- More rights only with a new approval, wherever the change comes from.
- App data belongs to the app; a version change never drops or rewrites rows.
- An exported version can be read in again unchanged.

## Decision outcome

- `POST /api/v1/apps/{app_id}/releases/{release_id}:restore` (owners, recent sign-in, shell only)
  creates release n+1 from the stored bundle of an approved release, verified against its digest,
  with the same manifest and commit and `restored_from_release_id` set. It runs the same checks
  and review decision as a release request, compared with the running release: without new
  rights it goes live at once; with more rights it is `pending_review`, the running release stays
  and the console says "This version needs more rights than the running one. It only runs after
  the review." Trail event `release.restored`. `rollback` stays for standalone operation.
- `GET /api/v1/apps/{app_id}/releases/{release_id}/compare/{other_id}` (owners and compliance
  readers) returns the capability changes of `papaia_studio_core.diff` and the changed files.
- `GET /api/v1/apps/{app_id}/releases/{release_id}/archive` (owners, shell only) returns the
  files of a version as a deterministic ZIP archive that `POST /apps:import` and the draft import
  read unchanged. Trail event `app.exported`. Table rows are not part of the archive.
- App tables stay forward-only (gateway `store.py`). A version that leaves out a column or a
  table or changes a column's type gets the warning `store.data_hidden` per column before the
  release: the data stays stored but is not visible in that version.

## Consequences

- A restored version is a full release: qualification, owners and works-council rules apply
  again, and the reviewer sees the diff against the running release.
- Restoring does not change the draft; the next edit starts from the draft as it is.
- Comparison covers capabilities and files. Screens and blocks are compared as files.
