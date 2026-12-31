---
status: accepted
date: 2026-12-31
decision-makers: papaia Studio maintainers
consulted: ADR-0060, ADR-0093, spec S-13
informed: app owners, data protection officers
---

# The share and submit dialogs say how many people an audience reaches

## Context and problem statement

A usability review found that people choosing an audience ("my team", a directory group, the whole
company) could not tell whom that means: no number, no names. The platform knows the figure
already: the risk assessment stores `audience_size` from the principal cache, which holds the groups
and platform roles each account last signed in with, plus the SCIM team members. The open question
was who may see the names, which are personal data.

## Decision drivers

- One source for the figure, the same as the review's audience size, so both say the same.
- Names only to people who could learn them anyway; nothing new for the curious.
- A plain answer when names are withheld, so nobody thinks the list is empty.

## Considered options

1. Count and names for every owner of the app.
2. Count for every owner; names only for members of the group itself and for the platform roles
   that list accounts already (`platform_admin`, `helpdesk`, `qualification_admin`, the readers of
   `GET /admin/users`).
3. Count only, never names.

## Decision outcome

Chosen option 2, as `GET /apps/{app_id}/audience-estimate?kind=&principal=&names=` for the owners
of the app (others get `404`, as for every share route).

- The count comes from the principal cache: active accounts holding the group (by id or path) or,
  for the team, SCIM members of the team. It is an estimate: people who never signed in are not
  counted, which the dialog says.
- Names are given only under the rule above, at most 50, personal accounts only, sorted by name.
  Everybody else gets `names_state: not_allowed` and the sentence who sees names.
- The whole organisation is counted and never listed (`too_many`). A single named person needs no
  estimate.
- Only platform roles decide; app roles, table rights or the share itself never widen who sees
  names. The route reads only and needs no step-up.

### Consequences

- Good: owners see "reaches about N people" while they choose, in both dialogs.
- Good: no name reaches a person who could not see it in the directory or the account list.
- Neutral: the figure lags behind the identity provider until people sign in or SCIM syncs.
