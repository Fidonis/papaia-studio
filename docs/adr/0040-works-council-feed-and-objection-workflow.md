---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: works councils of the workshop simulations; docs/compliance/works-council.md; spec §6.2
informed: works councils, HR, app authors
---

# Works-council information feed with objection period, deemed consent and blocking

## Context and problem statement

Spec §6.2 promises category-based co-determination: `allowed` (information feed with objection
period and deemed consent), `case_by_case` (active approval) and `forbidden`. Release 0.1 only
listed apps with a computed deadline; nothing happened at the deadline and an objection could not
be raised in the product. The three organisations with a works council named this a blocker.

## Decision drivers

- An objection must have an effect the works council can rely on.
- No new approval path for `case_by_case`; reuse reviews.
- No personal data about individual employees in the feed.
- Works for organisations that want "live during the period" and for those that hold.

## Considered options

1. Feed items per release with a state machine (`open`, `objected`, `awaiting_decision`,
   `deemed_consented`, `agreed`), a deadline job, holds on promotion or freezes of live apps, and
   resolution only by the works council (withdrawal or recorded agreement).
2. Notifications only, with objections handled outside the product.

## Decision outcome

Chosen option 1. The preset chooses `hold_until_deadline` (default) or `live_during_period`.
Objections freeze or hold the app until withdrawn or until an agreement reference is recorded.
After the deadline without objection the item becomes `deemed_consented` and held releases
continue. Minor releases that do not touch employee or personal classes, reach or purpose carry
the earlier consent over. Notifications go to the works-council role in the console and optionally
by mail, without the objecting member's name in the notice to app owners.

### Consequences

- Good, because the framework agreement can rely on a technical effect of objections.
- Bad, because `hold_until_deadline` delays releases in the `allowed` categories by the period.
- Neutral, because `case_by_case` keeps using the review flow with the `works_council` role.

### Confirmation

Control-plane tests with a frozen clock for every transition; a full-stack test with the dev
works-council user.

### Amendment (console review, UI-08 to UI-11 and UI-16)

- Switching the works council off in the profile does not settle open items: items that are
  `open`, `objected` or `awaiting_decision` keep their period and keep holding or freezing their
  releases until the works council decides, as before. The console therefore keeps the feed in the
  menu of works-council members while such items exist. `GET /me` reports their number as
  `ui_profile.works_council_pending`; the entry disappears only when it is zero. Settling the items
  automatically on switch-off was rejected: it would let two administrators (now the works council
  itself, ADR-0053 item 3) end a running objection through a settings change.
- The feed answer carries what a member needs to judge an app without technical identifiers: the
  stated purpose of processing (`purpose`), each source resolved to a data view with its stated
  purpose or a connected system (`sources`), and the publication mode (`feed_mode`), so the console
  says whether the version is held or may already be live. "Audience" is labelled as the users of
  the app, not as the people whose data is evaluated; the k-minimum is shown separately.
- The console offers "Withdraw my objection" for one's own objection and a separate form for a
  withdrawal by the whole body with the reference of the works-council resolution (ADR-0053 item
  2).

## More information

Contract §4 M8.
