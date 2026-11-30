---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: product owner; workshop simulations with organisations of 30, 85, 420, 950 and 2000 people; spec §6; docs/governance/presets.md
informed: operators, works councils, data protection officers
---

# Four size profiles ship as presets; floors stay identical in all of them

## Context and problem statement

The governance rules (Q1–Q4, tiers G/T/H/K, recertification, two administrators, two kill-switch
holders) fit organisations of roughly 300–1000 people with their own IT. Below that they choke
adoption; above it, feed, SCIM and HA were missing. In three organisations the choice between
`small`, `codetermined` and `strict` stayed open because nobody wanted to write preset YAML.

## Decision drivers

- Lower effort for small organisations without lowering any protection floor.
- One choice an administrator understands ("how big are we, is there a works council").
- The console shows only what the profile uses; the server still enforces everything.

## Considered options

1. Four shipped profiles (`small` ≤ 50, `professional` ≤ 150 under § 203 StGB, `midsize`
   150–1000 with or without works council, `large` > 1000 / NIS2), each mapping to one preset plus
   UI hints and role minimums.
2. A wizard that writes a custom preset.
3. Keep the six presets and document recommendations.

## Decision outcome

Chosen option 1. New preset fields carry the profile (`size_profile`, `ui_hidden_areas`,
`role_minimums`, `max_tier`, `recertification_months`, `required_fields_from_team`,
`post_review.on_overdue`, `service_view_max_class`, and others listed in the contract). The
approver role `peer` lets any other person qualified to share approve team releases in small
organisations; four eyes stay. Floors are enforced by the preset validator for every preset,
shipped or custom: gateway enforcement and sandbox are not configurable at all; tier K is never
post-reviewed and always needs the data owner and the data protection officer; `k_min ≥ 5`;
forbidden purposes; local-only LLM routing for `special` and `professional_secret`;
`service_view_max_class ≤ confidential`; `offline_max_class ≤ internal`; kiosk idle ≤ 600 s;
at least one administrator and one kill-switch holder.

The workshop proposed that in the `professional` profile the data protection officer reviews K only
for a new source or LLM use. That lowers a floor and is **not** adopted; the profile documents that
an external data protection officer can hold the role. Post-review in `small` and `professional`
reverts an overdue release to private and notifies the escalation contact instead of a silent list.

Open owner decision: whether "user rights only" (service views capped at `internal`) is the
default in `small` and `professional`. The shipped presets follow the workshop recommendation
(`internal`); changing it is a one-line preset change.

### Consequences

- Good, because a 30-person firm gets a working setup with one administrator and peer review.
- Good, because floors are tested once in the validator and cannot drift per profile.
- Bad, because the `small` profile blocks tier K entirely; such apps need another profile.
- Neutral, because hidden admin areas stay reachable by URL; hiding is not a permission.

### Confirmation

One test per floor that tries to violate it in a custom preset; profile mapping tests; a
full-stack test that switching to `small` hides five areas and keeps the access simulator.

## More information

Contract §2.2 and §4 M9.
