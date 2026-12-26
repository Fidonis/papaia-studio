---
status: accepted
date: 2026-12-26
decision-makers: platform product owner, papaia Studio maintainers
consulted: reviewers of the small profile
informed: operators through docs/governance/review-matrix.md and the changelog
---

# A version that went live before its review stays owed one

## Context and problem statement

With `post_review` a version goes live first and is reviewed within N days. Three gaps let such a
version escape its review: the next version made the open review pointless, because the job that acts
on overdue reviews looked only at the version the review names; the capability diff compared with the
live version even if nobody had approved it, so the unapproved change vanished from the next review; and
a live team version without any review was shown as "reviewed".

## Considered options

1. **The open review passes to every successor, and the diff starts from the last version that met its
   requirement** (this decision).
2. **Block new versions while a review is open.** Rejected: a small organisation could not repair its
   app while a colleague is on holiday.
3. **Restart the period with every version.** Rejected: publishing every other week would avoid the review for good.

## Decision outcome

Option 1, in `services/approval_debt.py`:

- A version **met its requirement** when a review approved it, or when it needed none: tier G, or
  no change against a version that met it. Everything else did not.
- The **diff** compares with the live version if it met its requirement, else with the last one before it
  that did. Preview, import and request use the same base. The warning about data that a table change
  hides still compares with the running version, because that is where the data is.
- When a version goes live, the open review of the version it replaces is closed as `superseded`. The new
  version's own review takes the earlier deadline; a version without one gets a review with the same
  approvers. A review that approved the new version before it went live covers the old change too. The
  trail says `review.passed_on`.
- **Overdue** acts on the version that runs now. Once the period passed with `revert_private`, the next
  shared version is reviewed before it goes live.
- After a **rollback** to a version that met its requirement nothing is owed.
- The **status** of a live app has two new values: `no_approval_needed` (nobody had to approve this shared
  version, and nobody did) and `rejected`. `reviewed` now means a person approved it. The catalog's pill
  names the risk, no longer who reviewed.

Two more defects on the same path: `peer` was missing in the request schema and the console, so no colleague
could decide, and the page "Reviews" refused people without a review role; a preset tier with an empty list
of approvers opened a review nobody could decide and now uses the approvers of the specification.

### Consequences

- Good, because an unapproved change stays visible in every review until somebody decides.
- Bad, because a harmless version after an unapproved one is reviewed as well.
- Neutral, because versions of earlier images left their open reviews behind: the overdue job and the
  status follow the chain of versions, so no data migration is needed.

### Confirmation

`services/control-plane/tests/test_approval_debt.py`, `packages/core/tests/test_presets.py`.
