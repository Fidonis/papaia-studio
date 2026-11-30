---
status: accepted
date: 2026-11-16
decision-makers: papaia Studio maintainers
consulted: internal security review 2026-11 (third round, UI-06 and UI-07); ADR-0035, ADR-0037, ADR-0053
informed: operators, platform administrators, works councils
---

# The only administrator may activate a one-administrator profile once

## Context and problem statement

ADR-0037 ships the `small` and `professional` profiles for organisations with one platform
administrator; their presets ask for exactly one (`role_minimums.platform_admin: 1`). Choosing a
profile in the console proposes its preset, and a policy change needs a second platform
administrator (`policies.approve`, four eyes). The default preset of a new installation is
`midsize`. A 30-person firm with one administrator therefore could not leave `midsize` through the
console at all; the only way in was `PAPAIA_STUDIO_PRESET` at installation, and neither the console
nor the profile guide said so (review finding UI-07). The same review found that the console's
profile hints contradicted the shipped presets (UI-06).

## Decision drivers

- No four-eyes floor may be lowered: no single person may change a rule set that is already in
  force, and two administrators alone may not switch codetermination off (ADR-0053, item 3).
- An organisation that the profile is designed for must be able to start with it.
- The operator, who controls the host, is the trust root (ADR-0035).
- Whatever one person does alone must be visible to everyone who comes later.

## Considered options

1. **Install-time preset only, documented.** Keep four eyes for every console change and document
   `PAPAIA_STUDIO_PRESET` as the way in for small and professional.
2. **A first-activation exception in the console, in addition to option 1.** While no preset
   version was ever activated and exactly one active platform administrator is known, that person
   may activate a preset that itself asks for one administrator, once, recorded in the trail.
3. **A "tightening-only" exception.** Let one administrator activate any preset that is stricter
   than the active one. Rejected: `small` is not stricter than `midsize` in every field (post-review,
   hidden areas, peer approvers), so it would not solve the problem, and "stricter" over all preset
   fields is hard to define and test.
4. **Skip four eyes whenever only one administrator exists.** Rejected: it would let one person
   change a rule set already in force at any time.

## Decision outcome

Chosen option 2, together with option 1 as the recommended path.

`PUT /api/v1/admin/profile` accepts `activate_now: true`. The control plane activates the mapped
preset at once only when all of the following hold, checked under the tenant's policy lock;
otherwise it answers `409 profile_bootstrap_not_allowed` and stores nothing:

- no preset version of the tenant was ever `active` or `superseded` (first activation only);
- exactly one active principal holds `platform_admin` (principals come from the IdP; the console
  cannot deactivate one);
- the target preset asks for at most one platform administrator (today `small` and
  `professional`);
- the target differs from the active preset and does not change any `works_council` setting while
  the active preset has a works council (the RT-10 rule of ADR-0053 stays untouched).

The policy version is stored with the same person as proposer and decider and the decision reason
`bootstrap: first activation by the only platform administrator`. The trail records the distinct
event `profile.bootstrap_activated` (hash-chained like every event, and a policy event, so cached
bundles refresh), and the platform administrators and the works council are notified
(`policy.bootstrap_activated`). Every later change, including a second first-time attempt, goes
through four eyes again. The step-up rule for `PUT admin/profile` applies unchanged.

`GET /api/v1/admin/profile` also returns `options`: every choice with the data of its preset
(role minimums, highest tier, post-review, hidden areas, works-council features) and whether the
caller may activate it alone. The console builds its hints and the "Required roles" preview from
these fields instead of hand-written texts (UI-06), and explains the situation to a lone
administrator.

### Consequences

- Good, because a one-administrator organisation can start in the profile made for it, without a
  reinstall and without lowering any floor of a rule set in force.
- Good, because the exception is narrow and leaves a trace that every later administrator and the
  works council see.
- Bad, because during the first activation the platform counts only administrators who have
  signed in once; a second administrator who never signed in does not prevent it. The
  notification and the trail event make this visible afterwards, and the choice is limited to the
  two presets designed for one administrator.
- Neutral, because the install-time preset remains the documented main way in.

### Confirmation

Control-plane tests in `test_profile.py`: options derived from the presets; first activation by
the only administrator with trail event and notifications; refused for a preset that needs two
administrators, with a second administrator, after any earlier activation, and when it would
change the settings of an active works council. Console tests in `test/admin/release02.test.tsx`;
full-stack test `tests/e2e/full-stack/ui-profile.spec.ts`.

## More information

`docs/governance/size-profiles.md` ("With one administrator"), `docs/operations/installation.md`,
`docs/operations/configuration.md`, contract §4 M9.
