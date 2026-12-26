# Choosing an organisation profile

The full rule set of papaia Studio fits organisations of a few hundred people with their own IT
department. A ten-person practice drowns in it; a group with several thousand employees misses the
works-council feed, SCIM and high availability. Release 0.2 ships **four organisation profiles**
(contract §4 M9, [ADR-0037](../adr/0037-size-profiles-as-shipped-presets.md)). Each profile selects
a built-in preset; the floors that protect data are the same in all of them.

## The four profiles

| Profile | For | Preset | In one sentence |
|---|---|---|---|
| **Small** | Up to about 50 people, no dedicated IT or data protection staff | `small` | A colleague checks team apps after they go live; critical apps are not possible. |
| **Professional practice** | Up to about 150 people bound by professional secrecy (§ 203 StGB: law, tax, auditing, medical practices) | `professional` | Like small for team apps, but critical apps are possible with data owner **and** data protection officer. |
| **Mid-sized** | 150 to 1000 people with their own IT | `midsize`, or `codetermined` when a works council exists | The full rule set as specified; with a works council, its feed and objection period. |
| **Large** | More than 1000 people, often NIS2 entities | `large` | Full rule set, information security in K reviews and egress, works council on, builder chat clients off. |

`strict`, `public_sector` and `association` remain available as presets without a profile.

## What differs

| Setting | Small | Professional | Mid-sized | Large |
|---|---|---|---|---|
| Visible data classes | `public` … `confidential` | all eight | all eight | all eight |
| Highest review tier | H (K is blocked: `risk.tier_blocked`) | K | K | K |
| Team apps (T) approved by | any qualified colleague (`peer`) | `peer` | team reviewer | team reviewer |
| H approved by | data owner | data owner | as specified | as specified, information security for egress |
| K approved by | – | data owner **and** DPO | data owner and DPO (codetermined: plus works council) | data owner, DPO, information security |
| Review after going live (post-review) | T and H within 14 days; overdue → app becomes private | same | off | off |
| Short sharing module for Q2 | yes | no | no | no |
| Minimum role holders (admin / kill switch) | 1 / 1 | 1 / 2 | 2 / 2 | 2 / 2 |
| Recertification | none (yearly inventory reminder) | K every 12 months | G/T 12, H/K 6 months | G/T 12, H/K 6 months |
| Fields a team must fill in | purpose and owner | purpose, owner, deputy for K | full | full |
| Hidden admin areas | data flows, quotas, security events, LLM models, policies | same | none | none |
| Works-council features | off | off | on with `codetermined` | on |
| Builder chat clients (LibreChat) | on | on (ceiling `internal`) | on | off |
| Highest class of platform-identity data views | `internal` | `internal` | `confidential` | `confidential` |
| Review sampling | 10 % | 10 % | 10 % | 20 % |

**Hidden areas are only hidden.** The navigation leaves them out to keep the console simple; the
server still enforces everything, and the pages stay reachable by URL with a note "hidden in this
profile". The access simulator and the kill switches can never be hidden.

## Always on, whatever the profile

- Kill switches, gateway enforcement, the content security policy, no tokens in the browser, no
  content logging.
- `k_min ≥ 5` for aggregates and usage figures.
- K releases are never reviewed only after going live, and always need the data owner **and** the
  data protection officer.
- `special` and `professional_secret` reach local LLMs only.
- Employee data only through aggregating views; the forbidden purposes (ranking, scoring, LLM
  evaluation of employees, emotion inference, recruitment screening) stay forbidden.
- Platform-identity data views never carry `special` or `professional_secret`; offline queues
  never hold more than `internal`; external mail recipients never receive more than
  `partner_contact`.

The full list is in [presets.md](presets.md).

### Why the professional profile keeps the data protection officer for K

A workshop proposal was to involve the data protection officer only for a new data source or LLM.
That would lower a floor for exactly the organisations whose data is most sensitive, so it was not
adopted. Small practices can appoint an **external** data protection officer to hold the role; the
review then runs by e-mail notification and a link, without an account for daily work.

## Choosing and changing the profile

1. Administration → Settings → **Organisation profile**. Pick a card, set "Works council present"
   if there is one.
2. The choice proposes the mapped preset as a policy change. A platform administrator
   approves it with a fresh sign-in, a second one while four eyes are on. A profile with weaker settings counts as
   weakening protection.
3. The overview tile "Required roles" shows whether enough people hold the roles the profile needs.

The hints under each card come from the preset itself (role minimums, highest tier, post-review,
hidden areas), and the "Required roles" tile previews the selected card before anything is
proposed.

Programmatic: `GET /api/v1/admin/profile` (with `options`: every choice and its preset data, and
`bootstrap_available`), `PUT /api/v1/admin/profile` with
`{size_profile, works_council_present, activate_now?}` (answers `202` with the pending policy, or
`200` when nothing changes or `activate_now` applied).

### With one administrator

A small organisation often has exactly one platform administrator. In the papaia platform with
`approvals.four_eyes: off` nothing special is needed: she proposes a profile and approves it herself,
and the trail marks it `selbstfreigabe` ([four-eyes.md](four-eyes.md)). While four eyes are on (always
stand-alone and in `kritis`), a policy change needs a second administrator. There are two ways in,
both without lowering a floor:

1. **At installation (recommended).** Set `PAPAIA_STUDIO_PRESET=small` or `professional` in the
   environment file (Helm: `governance.preset`). The operator, who controls the host, is the trust
   root, as for the catalog seed directory (ADR-0035).
2. **First activation in the console.** While no preset version has ever been activated and
   exactly one active platform administrator is known to the platform, that person can activate
   `small` or `professional` once, with "Activate now as the only administrator"
   (`activate_now: true`). Only presets that themselves ask for one administrator qualify; while a
   works council is active, a choice that changes its settings still needs the works council
   (ADR-0053). The activation is written to the trail as `profile.bootstrap_activated`, the
   policy version shows the same person as proposer and decider, and the platform administrators
   and the works council are notified. Every later change goes through the ordinary approval
   ([ADR-0055](../adr/0055-first-profile-activation-by-the-only-administrator.md)).

While four eyes are on, anything else, for example `midsize` with one administrator, waits for a second
administrator.

### Moving between profiles

- **Small → professional or mid-sized**: tightening; new release reviews follow the new rules at
  once. Existing approvals keep their tier until recertification.
- **To a profile without post-review**: releases still in post-review keep their deadline.
- **Away from small**: K becomes possible; nothing else needs to be done.
- **To small**: K apps are not unpublished, but no new K release can be approved. Check the
  inventory for K apps first.

## Post-review in practice (small and professional)

Team apps go live right away and a colleague reviews them within 14 days. When the deadline passes
without a review, the platform makes the release **private** for everyone but its owners, notifies
the owners and the escalation contact (Administration → Settings → "Escalation contact"), and
writes `release.post_review_reverted` to the trail. A new version does not end the review: the open
review passes on with its deadline. Once the deadline has passed, the next shared version is reviewed
before it goes live.
