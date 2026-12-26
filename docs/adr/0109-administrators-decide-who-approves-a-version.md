---
status: accepted
date: 2026-12-26
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia Flow maintainers (same rules for workflows)
informed: administrators and reviewers through the guides and docs/governance/review-matrix.md
---

# Administrators decide who approves a version

## Context and problem statement

Who approves a version followed from the preset alone: a fixed list of roles per tier, the same for every
organisation of a size. An organisation could not say "nobody has to approve team apps", "Ms Maier or
her stand-in", "somebody of the group Quality" or "whatever writes into the merchandise system also needs
its owner", without writing a preset of its own as YAML.

## Decision drivers

- Two rows in plain words, no expression language, no exceptions that make a rule looser.
- Personal, confidential and specially protected data never go live without any approval.
- The author reads before submitting who decides, or that nobody has to, and that is what happens.
- Provable later: who had to approve a version under which rule.
- Installations that configure nothing notice nothing.

## Considered options

1. **An own configuration document next to the preset** (this decision).
2. **More fields in the preset.** Rejected: choosing a size profile replaces the preset and would erase
   them, and an older image refuses a preset with a field it does not know, so a rollback would stop it.
3. **An approval process in papaia Flow.** Rejected: Studio must decide without the workflow module.

## Decision outcome

Option 1: the document `approval-rules/default`, stored, versioned, compared and recorded like every
other configuration document. The rules and the one function that applies them are
`papaia_studio_core.approvals`; the full contract is in
[approval-rules.md](../architecture/approval-rules.md).

- **Rows.** T (for a team): no approval, live first with a check within N days, or before use. H
  (personal or confidential data, sending, writing into other systems): live first or before use. G never
  needs an approval and K always needs the preset's approvers (data owner and data protection at least),
  before use. A tier without a row follows the preset, as before.
- **Entries.** A row has one or two entries; an entry lists people, groups of the directory by id, and
  approver roles. Any one of them decides it, so a stand-in is a second name. Two entries are two decisions.
- **Additional rules** ("uses connection X", "reads data source X", "sends to target X", "belongs to team
  X") add an entry on T, H and K. They never remove or weaken one, and their order changes nothing.
- **Fixed additions.** A row for H replaces the automatic information-security approval for outgoing
  targets, because an administrator already enabled the target. The works council's approval stays on top.
- **From outside.** Uploaded files count as from outside until a review approved a version that contains
  them, also through a private version, an older commit, a restored state, or a copy of the app and its copies. What counts
  is the content: "an approved version came later" is not "the approved version contains it". With those, and for service accounts, "no
  approval" does not apply and the preset's approvers decide.
- **Frozen.** Requirement, names and the version of the rules are stored with the version and with its
  review. A running version stays as decided, and changed rules count from its next version. Entries are named by a key of at most 32
  characters: the role for an entry of one role, else a digest of the alternatives, so no column is widened
  and earlier reviews, clients and the works council's feed keep working.
- **Not live yet.** A version that was accepted but does not run is no decided case. At the last approval, a promotion, a
  delayed promotion, a rollback and a restore today's rules are asked again: if they want more than the version has, a
  review opens and the running version stays. A version that never met its requirement owes its review whenever it runs
  again, with its old deadline, and one a review rejected never runs again. All ways share one function.
- **After a rejection** every version others can open is reviewed before use until one is approved, also when the rule says
  "live first" or "no approval"; the preview says so. Going back to a version that ran before the rejected one and
  owes nothing is no new version and takes effect at once.
- **A late approval** does not replace a version that went live since its review was opened. The version stays approved,
  and an owner of the app puts it live.
- **Checked at the decision.** Membership counts when somebody decides, not when the review was opened.
  Groups match by directory id only. After a change of groups reported by the identity provider, a decision
  through a group needs a new sign-in, and a delegation given through it ends; roles count as groups here, because they come from them. A delegation ends too when its giver no
  longer belongs, and nobody can delegate to an author. People named by name or group need no reviewer qualification (Q4), like
  information security and data protection: naming them is the administrators' decision.
- **Two people.** While the platform's four eyes are on, the author decides nothing and two entries need two
  people. While they are off, one person may decide every entry in T and H; K always needs two people. This
  replaces the exception for `approver_not_distinct` in ADR-0106 for T and H, with or without a document.
- **Shares.** A share waits for the next review of the app. Where nobody has to approve, it takes effect at once,
  under the rule for the wider audience: the whole organisation, more people than the preset's threshold, or a group
  nobody of which was seen, is H. The version's own tier never decides that. A shared app is at least T, also when its
  manifest says "private", and a share opens only the version whose review counted it.
- **No dead end.** An entry nobody can decide waits; the settings page warns and administrators get a
  task. They change the rule and reassign the review to it, with a reason. Reassigning drops the approvals
  given so far and never decides: where the rule asks for nobody, the preset's approvers are asked.
- **Changing the rules** needs the platform administrator and, while four eyes are on, a second one. From the
  command line, which has no step-up sign-in, a change is always proposed and confirmed in the console.
- **The page "Approvals"** edits the two rows and the additional rules in plain words, without tier letters. Rows nobody
  has set follow the profile and are not part of the document. Two templates only fill the form, and a summary in
  sentences comes before saving.
- **Labels.** "Keine Freigabe nötig" (`no_approval_needed`) and "Selbst freigegeben" (`self_approved`) are
  states of their own, never "Geprüft".

A version without approval keeps the author's ceiling: it reaches nothing the author may not reach, and it offers
no queries to assistants, because `reviewed` stays false.

### Consequences

- Good, because one page answers who approves what, and preview and request cannot disagree.
- Good, because an unapproved version is visible as such everywhere.
- Bad, because an administrator can switch off the approval of team apps. Harmless and critical tiers, uploads and
  the works council are out of reach, and the change is recorded.
- Bad, because "nobody of this group" is only known from sign-ins: a group whose members never opened Studio
  is shown as empty.
- Neutral, because the names of everybody who could have approved a version are personal data in more places. They
  are part of access and erasure requests as the list `approver_names`: an erasure replaces them by the pseudonym of
  the trail and leaves the entry, which then nobody of that name meets. The journal line names the principal record,
  never the account, and is applied again after a restore. Decisions stay, as before.

### Confirmation

`packages/core/tests/test_approvals.py`, `services/control-plane/tests/test_approval_rules.py`,
`services/control-plane/tests/test_approval_gate.py` (every way to a running version and to a share in force),
`apps/console/test/approval.test.tsx`.
