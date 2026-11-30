---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: spec 6.1 (qualification), ADR-0058 (block apps for everyone), ADR-0060 (sharing a block app)
informed: console and control-plane maintainers
---

# Personal columns in private drafts

## Context and problem statement

Every commit on a draft is authorized as `edit_draft` with the highest data class of the manifest
(spec 6.1). A column marked "personal" raises the store's class to `personal`, which needs Q3. A
team builder (Q2) who followed the on-screen hint and marked a name column as personal therefore
got `403 qualification_required` on every autosave of the simple builder, saw only "Saving failed",
and lost every later edit on reload. Leaving the column unmarked saved and published fine and the
data sheet said "personal data: no". The rule punished honest classification and rewarded
misclassification.

## Decision drivers

- Classifying data correctly must never be the harder path.
- The qualification must still be enforced before anyone else can use the app or before real data
  of other people is touched.
- No widening of access: nothing about sharing, publishing or connected sources may change.

## Considered options

1. Keep the rule; only explain the refusal better in the console.
2. Ignore the class the author declares for the app's **own store** while the draft's reach is
   `private`, up to `personal`; keep every other part of the gate.
3. Drop the class from `edit_draft` altogether.

## Decision outcome

Chosen option 2.

`commit_changes` authorizes `edit_draft` with `draft_edit_class(catalog, manifest)`:

- For any reach beyond `private` (test group, team, department, organisation) it is the full class
  of the manifest, exactly as before.
- For a `private` draft, the classes of the app's own data (store tables, offline copies of them
  and captured media) do not raise the needed level as long as they are at most `personal`; they
  count as `internal` at most. Connected sources (data views, connector tools) always count with
  their catalog class. An own class above `personal` (`employee`, `confidential`, `special`,
  `professional_secret`) keeps the full class, and with it the attribute checks.
- Sharing and publishing are unchanged: a release request is authorized as `request_publish` with
  the full class and the target reach, so a Q2 author can save a private draft with a personal
  column but cannot release it, not even privately, until they hold Q3.

The console states the consequence up front. Below Q3, the "personal" checkbox in a private draft
explains that sharing will need Q3 and links to the qualification page; in a shared draft the box
cannot be ticked (it can still be cleared). A refused save names the reason, links to the
qualification page and offers to take back only the latest step; the rest of the edits stay.

### Consequences

- Good, because honest classification no longer blocks the work, and the data sheet of what is
  finally published says "personal data: yes".
- Good, because the drafting rule changes only for data the author declares for the app itself; a
  private draft still cannot read a personal data view or a confidential tool without the level.
- Neutral, because a private draft is not live: its preview runs on sample data and only a release
  makes the app usable, and releases keep the full check.
- Bad, because a Q2 author can invest time in a draft they cannot publish yet. The checkbox note
  says so before they tick it.

### Confirmation

`services/control-plane/tests/test_private_draft_classification.py` proves through the HTTP API
that a Q2 author saves a private draft with a personal column, cannot release it, and cannot save
the same column at reach test group, team, department or organisation, nor a private draft with an
own class above `personal`, nor one that reads a personal data view. Console tests cover the
refusal message and the checkbox states.
