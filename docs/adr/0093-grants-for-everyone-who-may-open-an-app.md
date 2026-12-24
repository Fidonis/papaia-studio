---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: data protection (personal columns, the audience), app authors through the builder
informed: reviewers through the capability diff
---

# Table grants for everyone who may open an app

## Context and problem statement

Tables have grants since [ADR-0076](0076-rights-per-app-table-and-role.md), and a table without
grants belongs to its owners alone. The simple builder derives `spec.store` from the screens and
wrote it without grants, so every save removed them. An app shared from the simple builder opened
for the team, but nobody except its author could save or read an entry. For an app shared with
the whole company there was not even a subject to name: a grant knows the owner and directory
groups, and there is no group "everyone".

How does a shared block app work for the people it is shared with, without widening a right that
nobody chose?

## Decision drivers

- Least privilege stays the default: no grant, no right.
- The author decides per table, in words that say what happens.
- A wider right is part of the version and of its review; released apps never change by themselves.
- An older control plane or gateway must not read a new kind of grant as something wider.

## Considered options

1. Give everyone who may open an app all rights to its tables by default.
2. A technical group "everyone" in the directory.
3. A new grant subject `audience`, and a choice per table when the app is shared.

## Decision outcome

Chosen option: 3, because it is the only one that widens nothing without a choice and needs no
group that administrators would have to keep.

- **Saving keeps grants.** When the simple builder writes the derived tables, a table that still
  exists keeps its grants, matched by name. The grants of a removed table go with it.
- **Subject `audience`.** `who: {kind: audience}` takes neither `id` nor `label`. It means every
  person who may open the app. `table_access` matches it only when the caller passes
  `audience=True`; the argument is `False` unless stated. The gateway passes `True` after the
  policy decision let the person into the app, for a personal account outside a kiosk session.
  Shared devices, service accounts and people the app is not shared with never match.
- **Who may open the app is decided elsewhere** (reach and shares). An app that is shared more widely
  later gives its `audience` grants to more people; that is why widening the reach and adding a
  share are reviewed on their own.
- **The choice.** The audience step of the share dialog asks for each own table the app uses:
  everyone adds entries and sees only their own; everyone sees and edits all entries; everyone
  sees, only I edit; only me. The first is suggested for a table that people only fill in through a form. For
  checklists and lists nothing is selected and the step does not end without an answer. Tables with
  personal data need a separate confirmation before the others may see all entries. The answers
  become grants for the chosen groups (team, department) or for `audience` (company), written in
  the same save as the reach. The owners keep every right in each answer.
- **Rights written by hand** that fit none of the four answers are shown and kept until another
  answer is chosen.
- **Check `store.unreachable`.** A shared block app that uses a table only its owners reach gets a
  warning that leads to the choice. It is not a block: "only me" is a valid answer.
- **Review.** The capability diff reports a grant for `audience` like every other
  (`store_grant`, subject `<table>:audience`), at tier T or the table's class tier when higher.
  Author and reviewer read who gets which right.

### Consequences

- Good: a form shared with the team can be used by the team.
- Good: an older release of Studio refuses a manifest with the unknown kind as invalid instead of
  ignoring or widening the grant.
- Neutral: released apps without grants stay as they are. Their authors see the warning with the
  next version and choose.
- Neutral: the rights of a table are lost when it is renamed, because the name is its identity.
- Bad: people who reach an app through a share made outside the manifest (another group, single
  persons) are not covered by grants for the team; the author names their group in the settings
  or chooses the whole company.

### Confirmation

`packages/core/tests/test_store_grants.py` (matching, refusal, diff),
`packages/core/tests/test_checks_block_app.py` (the check),
`apps/console/test/features/shareRights.test.ts` and `apps/console/test/publishDialog.test.tsx`
(the choice and what it writes), `tests/e2e/full-stack/user-story-team-form.spec.ts` (a team member
saves and reads, an outsider cannot).

## Pros and cons of the options

### Option 1

- Good, because every shared app would work at once.
- Bad, because all released apps would open their tables to everyone without a review.

### Option 2

- Good, because the manifest format would not change.
- Bad, because the group must exist and stay complete in every directory, and it would also hold
  service accounts and shared devices.

### Option 3

- Good, because the right follows the decision who may open the app.
- Bad, because the manifest format and every reader of grants learn a new subject.
