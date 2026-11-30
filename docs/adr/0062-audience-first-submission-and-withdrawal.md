---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: ADR-0058 (block apps for everyone), ADR-0060 (sharing a block app), spec 6.3 (release flow), spec 11 (request review)
informed: console and control-plane maintainers
---

# Audience first when submitting, and withdrawing a pending submission

## Context and problem statement

Usability tests with people who build in spreadsheets today showed that "Teilen" never asked who
should use the app. The four-step dialog showed "Reach: only me", the success text said "now
available to everyone entitled" (which meant: the author), and the audience was actually set in
Settings › Visibility or, on the management page, by editing YAML. Button and dialog used
different words ("Teilen", "Veröffentlichung anfragen"). After sending there was no waiting state,
no way to open the result and no way to take a request back except asking a reviewer to reject it.

## Decision drivers

- One place and one word for "let others use my app".
- The audience is part of the reviewed release; it must stay in the manifest, not travel beside it.
- Taking back a request must never widen anything and must stay on record.

## Decision outcome

### Audience first

For block apps the dialog opens with "Wer soll die App nutzen?": cards for *only me*, *my team*,
*my department* and *the whole organisation*, each with its consequence (who can use it, that a
review is needed). The choice is written into `spec.visibility` of the draft's manifest through
`manifestEdit.setReach` (node-level YAML edit, same as purpose and retention), through the block
workspace's own autosave so the workspace never sees a foreign commit. Team and department share
with the app's team group. Test groups stay in the settings (they need a list of people). The
server checks the reach exactly as before; a card the author's level does not allow is shown with
the reason, not hidden.

Button and dialog are both called "Zur Freigabe einreichen" ("Submit for approval"); "Freigabe"
means the reviewer's decision only. The success step names the audience and offers "Open app"
and "Copy link".

### Withdrawing

`POST /api/v1/apps/{id}/releases/{release_id}:withdraw` lets the accountable person or the deputy
withdraw a release that is still `pending_review`:

- the release gets status `withdrawn` (the status existed but was never set) and stays as an
  immutable record;
- its open pre-release review is closed with status `withdrawn` and leaves the queue;
- an app `in_review` returns to `released` (when a live release exists) or `draft`;
- the trail records `release.withdrawn`;
- anything else answers `409 release_not_pending`; non-owners get the usual 403/404.

Bearer channels (CLI, builder clients) cannot reach the route: the channel allowlist is closed and
the core channel test lists it among the forbidden routes. No step-up sign-in is needed, because
withdrawing narrows and never makes anything live.

### Consequences

- Good, because the audience is chosen where people expect it and recorded where it is reviewed.
- Good, because a mistaken submission no longer needs a reviewer's rejection.
- Neutral, because works-council feed items of a withdrawn release are left as they are, like for
  a rejected one.
- Bad, because block apps and code apps now differ slightly in the dialog's first step; code apps
  keep the reach in the settings and the file.

### Confirmation

`services/control-plane/tests/test_release_withdraw.py` (owner and deputy may withdraw; others,
bearer channels and non-pending releases are refused without side effects) and the console tests
of the share dialog and the traffic light.
