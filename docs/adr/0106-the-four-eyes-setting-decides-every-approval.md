---
status: accepted
date: 2026-12-26
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia core maintainers (platform catalogue, `approvals.four_eyes`)
informed: operators and administrators through docs/governance/four-eyes.md and the guides
---

# The four-eyes setting decides every approval

## Context and problem statement

The platform setting `approvals.four_eyes` (`on`/`off`, default `off`, always `on` in the security
profile `kritis`) decides for every module whether the person who submitted something may approve
it herself. Studio followed it for reviews of a version and for connections only. Every other
approval kept a hard-coded second person: policy versions, the other configuration changes (role
mappings, chat clients, egress targets, weaker tenant settings, branding), kill switch
confirmation and lifting, data-subject exports and erasures, and clearing a forced audit-relevant
flag. With one administrator, which is common in small installations, none of these could ever be
completed, although the operator had switched four eyes off (Fidonis/papaia#808).

## Decision drivers

- One switch the operator understands; no per-approval exceptions to find and flip.
- `kritis` and an unreadable catalogue keep the second person (fail closed).
- Role, step-up, deadline, reason and audit checks do not depend on the setting.
- Every self-decision stays visible afterwards.

## Considered options

1. **The setting decides every approval** (this decision).
2. **Keep exceptions by data class or kind of configuration** (status quo for everything but
   reviews and connections). Rejected: a lone administrator can never finish these steps, and the
   operator has no way to see which approvals ignore the setting.
3. **A separate switch per approval type.** Rejected by the product owner: more settings, and an
   installation with one administrator would have to find and flip each of them.

## Decision outcome

Chosen option 1. Every decision point asks `services/four_eyes.decide_own(settings, own=...,
detail=...)`, which reads the setting at every call (`papaia_studio_core.four_eyes`):

- not the submitter: allowed, no flag;
- the submitter (compared by account and by person, so linked accounts count) while the setting is
  `on`, in `kritis` or with an unreadable catalogue: `403 four_eyes_required`, unchanged;
- the submitter while it is `off`: allowed, and the decision's trail event carries
  `selbstfreigabe: true`.

This covers approvals and rejections of configuration changes and policy versions, kill switch
confirmation and the completing call of a lift (both rules: the person who asked and the person
who triggered), data-subject exports, erasures, corrections and rejections, weaker protection of a
function, and clearing a forced audit-relevant flag; reviews and connections already worked this way.
What release 0.3 added goes through the same point: model aliases with `images: true` or for speech,
registered chat clients (ADR-0099) and targets that enable a workflow (ADR-0092) are configuration
changes; rights on app tables (ADR-0093) and what a page hands over (ADR-0104) are part of a release
and are decided by its review. The setting has no route, field or preset in Studio, so nobody can
switch it off from inside. Lifting a kill switch keeps its two calls;
while the setting is off, the same person may make both. The works-council consent for
codetermination settings (RT-10) is a role check and stays.

What a lone administrator sees follows the same rule: `GET /api/v1/me` returns `four_eyes`, the
console enables the decision buttons on her own items while it is `off`, the review's `my_roles`
include the requester's roles, and "Meine Aufgaben" lists her own submissions, her requests for a
right to build and for an integration included.

Not changed:

- `approver_not_distinct`: when a review needs several roles, different people give them. It
  compares approvers with each other, not an approver with the requester, so it is not the person
  rule this setting decides.
- The first activation of a profile by the only administrator (ADR-0055) stays; while the setting
  is off, the ordinary proposal and approval by the same person reaches the same result.
- No database constraint enforced different persons for an approval, so no migration is needed.

**Without the papaia platform** nobody could switch four eyes off: no catalogue counted as `on`. A standalone
installation therefore has a switch of the operator, `PAPAIA_STUDIO_CP_STANDALONE_FOUR_EYES`, by default `on`. It is
read only in mode `standalone` without a configured catalogue, never under `kritis`, and the console cannot change it.

### Consequences

- Bad, because the platform's default is `off`: an installation that updates and wants the second person
  has to switch the setting on in the core first (`docs/operations/upgrades.md`).
- Good, because one administrator can complete every approval alone once the operator switched
  four eyes off, and every such decision is marked in the trail.
- Good, because `on` and `kritis` behave exactly as before.
- Bad, because with `off` one person can change role mappings, policies or lift a kill switch
  alone. This is the operator's documented choice; `kritis` cannot make it.
- Neutral, because the console only mirrors the setting; the server decides every call again.

### Confirmation

Control-plane tests `test_four_eyes_single_switch.py` (every path under `off`, `on` and `kritis`,
with the flag), `test_platform_four_eyes.py` (reviews, connections, kill switch, setup page) and
the console tests of `liftStep` and the decision buttons.

## More information

`docs/governance/four-eyes.md`, `docs/guides/de/pruefen.md`, ADR-0035, ADR-0055.
