---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: ADR-0017 (approver roles), ADR-0026 (review queue display context), ADR-0060 (reviewers read the release under review), spec 6.2 to 6.5
informed: console and control-plane maintainers, works council and data-protection contacts of pilot organisations
---

# Governance workspace for reviewers and approvers

## Context and problem statement

A usability review of the governance screens with a reviewer, a data owner and two platform
administrators found that the governance model works, but people do not get to their work:

* The "Prüfungen" menu entry was unlocked by a legacy role name (`reviewer`) that the server does
  not know. Data owners, DPOs, ISOs and works-council members had open reviews but no menu entry.
* The decision card offered every open approver role of a review, also roles the person does not
  hold; "Prüfung übernehmen" silently claimed under the first one and the decision failed later.
* The queue listed several apps called "Checklist" with nothing to tell them apart. The review page
  did not say who asked for the review, for which purpose, with which data and for whom. The only
  answers were approve and reject, and earlier decisions showed the role but not the person.
* Kill-switch confirmations named their target by a bare id; a second person confirmed in one click
  without seeing what they confirm.
* The code changes under review answered "not found" for the reviewer, because the commit-diff
  route only served owners and compliance readers.

The fixes need a few more facts from the control plane. Each one shows people's names to other
people, so the limits have to be explicit.

## Decision drivers

* People see exactly the work their roles let them do, and the console offers only actions the
  server will accept.
* Data minimisation: show display names where a person must know whom to talk to, never subject
  ids, and nothing to people outside the review.
* No widening of access beyond the review itself; every widening has negative tests.
* A reviewer can ask for changes without the stigma and the side effects of a rejection, but cannot
  use that to close a review of a live release without a verdict.

## Considered options

* Compute everything in the browser from the roles in the session (status quo, extended).
* Let the control plane say, per review, which roles the caller may act under, and add a summary of
  the reviewed release to the review answer.
* A separate "review dossier" endpoint per review.

## Decision outcome

Chosen option: the control plane enriches the existing review answer, because only the server knows
delegations, team membership and the qualification rules, and one answer keeps the queue and the
detail consistent.

### Review answer (`ReviewOut`)

* `release_number`, `team` (the release's team, ADR-0060), `data_class`, `purpose` and `reach`
  from the reviewed release's manifest.
* `requested_by_name`: the requester's display name. People without a display name are shown as
  "unknown"; the subject id is never sent.
* `decisions[].decided_by_name`: the display name of whoever decided under a role. The next
  approver needs to know whom to ask; everyone who can read the review is part of the same
  four-eyes process. Before this decision the console deliberately showed the role only (ADR-0026);
  that is superseded here.
* `my_roles`: the required roles of an open review that the caller may act under right now,
  computed with the same eligibility check as claim and approve (role holder, Q4 member of the
  release's team, delegate, peer). The requester never gets a role. Commit authorship is still only
  checked on the decision itself, because it needs the repository. The console treats a missing
  `my_roles` as "none" (fail closed).

### Requesting changes

`POST /reviews/{id}:request-changes` with a role and a comment (3 to 2000 characters):

* Same eligibility and separation of duties as a rejection; no step-up, like reject.
* Only for reviews before release (`kind = pre`). Post-release and sample reviews concern a live
  release and still need approve or reject (409 `review_not_returnable`), so nobody can end them
  without a verdict.
* The review closes as `returned`, the decision is recorded as `changes` with the comment, the
  release gets the status `returned` and does not go live, the app leaves "in review" like after a
  rejection. A new version gets a new review.
* Trail event `review.changes_requested` (role, delegated flag; the comment stays in the decision
  row, not in the trail). The requester is notified with the comment.

### Code changes for the reviewer

`GET apps/{id}/commits/{sha}/diff` also answers a caller for whom
`reviews.may_read_release_under_review` holds for a release of that app whose commit is `sha`. That
is the rule of ADR-0060: claimed, delegated, or eligible for a required role of an open review of
exactly that release. Other commits and drafts, people who are only in the queue, holders of roles
the review does not need, and everyone after the decision keep the 404 of an unknown app.

### Kill switches

`KillSwitchOut` carries `target_name` (app name; app name for a release switch, with
`target_release_number`; display name for an owner switch), and `target_app_id`. Readers of kill
switches already see the target id; the name is the same information in a form people can check.
The console links the app record only for roles that can open it (`appsReadAll`), offers confirm and
lift only to holders of `killswitch`, confirms in a dialog that repeats level, target, reason and
start, and marks a confirmation past 48 hours as "Frist abgelaufen".

### Navigation

"Prüfungen" is unlocked by the capability `reviewsRead` (all approver roles and the compliance
readers, mirroring `queue_query`) and by qualification Q4 (team champions); the legacy `reviewer`
role still works for realms that map it.

### Consequences

* Good, because data owners, DPOs, ISOs and works-council members find their queue, are offered
  only their own roles, and see who asked and why.
* Good, because "Änderungen anfordern" gives authors a constructive answer without freezing or
  rejecting anything, and is recorded like every other decision.
* Bad, because computing `my_roles` runs the eligibility check per review and role; a queue page of
  50 reviews costs a few hundred small queries. Acceptable at current volumes; revisit with a
  batched eligibility query if queues grow.
* Neutral, because the preview of a release before approval is not offered: running unreleased code
  with real data rights is a separate decision. The review page links the live app for post-release
  and sample reviews and points to the code changes otherwise.

### Confirmation

* `services/control-plane/tests/test_review_workspace.py`: summary fields, no subject ids in the
  queue, `my_roles` empty for the requester, compliance readers and holders of unneeded roles;
  decider names; request changes (validation, separation of duties, state changes, trail, 409 for
  sample reviews and closed reviews); code diff for the reviewer and the negatives (draft commit,
  outsider, holder of an unneeded role, after the decision).
* `test_killswitch.py::test_switches_name_their_target`.
* Console tests: navigation per approver role, role picker, kill-switch dialog and gating, queue
  columns and bulk claim, review summary and request-changes dialog.

## More information

The task inbox that gathers reviews, kill-switch confirmations and other four-eyes work in one place
is recorded in ADR-0066.

## Amendment 2026-12-25: the whole change, and reasons that can be read

* The code diff of a review compares with **the last version a review approved**, not with the parent commit
  (`GET /api/v1/reviews/{id}/code-diff`). The submit dialog saves the audience as a commit of its own, so the
  parent hid everything before it. Versions that went live without a review do not count as a base, because
  nobody looked at them. Without an approved version every file is shown. Who may read it does not change.
* Separation of duties counts commit authors over the same range: since the last version a review approved.
* The reason of a decision is part of the review for everyone who may read the review. The people responsible
  for the app read the reason of a rejection and of requested changes with the version (`review` of
  a release), by role and without a name; a comment on an approval stays with the review. The trail
  still holds no text.
