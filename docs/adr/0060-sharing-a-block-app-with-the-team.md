---
status: accepted
date: 2026-11-18
decision-makers: papaia Studio maintainers
consulted: ADR-0042 (kiosk terminals), ADR-0058 (block apps for everyone), spec 6.4 (owners), SR-03 (step-up for owner changes)
informed: console, control-plane and gateway maintainers
---

# Sharing a block app with the team

## Context and problem statement

ADR-0058 lets people without programming knowledge build block apps. Sharing such an app with the
team failed for them at the last step:

* A shared app needs a deputy (spec 6.4). The only way to name one was a text field for the
  identity provider's account id on the app's management page. Nobody knows a colleague's account
  id, and the share dialog answered every refusal with "not authorised" and a link to the
  qualification page, also when the qualification was fine and only the deputy was missing.
* The app's team was fixed when the app was created. Choosing another team in the settings
  changed the manifest, but reviews still went to the old team.
* The settings tab listed every check finding, including informational ones such as "changed since
  the last version", several times each. Team options showed technical groups (qualification and
  role groups) by their internal names, purpose categories by their keys.
* The "Changes" step listed scope strings (`store:defects`, `media:photo`).

A people picker is the obvious fix for the deputy, but a picker is also a staff directory: anyone
who can call it learns who works where. It must not become one.

## Decision

### Deputy picker

`GET /api/v1/apps/{id}/deputy-candidates?q=` lists people, `PUT /api/v1/apps/{id}/deputy` sets one.
The console shows the picker inline in the share dialog's last step when the deputy is missing,
and on the app's management page instead of the account id field.

1. **Who may ask.** Only the app's accountable person, not the deputy and not a reader; everyone
   else gets the 404 of an app they cannot see. Only for an app that is shared or about to be (the
   draft's or the live reach is not `private`; otherwise `422 deputy_not_needed`). Only while the
   caller is a member of the team the draft's manifest names (`403 team_membership_required`).
2. **Who is listed.** Active personal accounts of exactly that team (group claim or SCIM team
   membership). Never the requester, never another account of the same person (`person_id`),
   never accounts without a display name (the author could not tell who they are). Only people
   who pass the same qualification rule the owner change applies: publishing the app at its live
   reach and data class. The identity provider's qualification claims are not stored for other
   people, so a stricter rule based on the draft would hide everyone without stored evidence; the
   release request still checks the author's own level against the draft.
3. **What is returned.** The display name and an opaque handle, nothing else: no account id,
   e-mail, user name, department, group or qualification. The handle is
   `HMAC-SHA256(key, "handle" ‖ purpose ‖ tenant ‖ app ‖ requester ‖ sub)`, truncated to 128 bits.
   It is meaningless outside this app and this requester. The server resolves a handle by
   recomputing it for the eligible members (constant-time comparison), so a forged handle or one
   from another app or requester answers `422 deputy_unknown` and changes nothing.
4. **How much.** At most 20 names per answer with a `truncated` flag; the author types part of a
   name to narrow a larger team. The search is a plain case-insensitive substring match on the
   display name; `%`, `_` and `*` are literal characters. Each caller has 30 lookups a minute
   (`429 rate_limited` with `Retry-After`).
5. **Channels.** Both routes are refused for bearer tokens (CLI and other token clients) by the closed
   channel allowlist and for kiosk sessions by the gateway's closed kiosk allowlist. Setting the
   deputy is an owner change and needs a fresh sign-in (step-up), like `PUT owners` (SR-03).
6. **Audit.** The change goes through the existing owner change: qualification re-check and an
   `owner.changed` trail event with pseudonymised people and `via: team_picker`.

### The app's team follows the manifest

* A release request for a team other than the app's current one requires membership of the new
  team, for any reach.
* Reviews use the team of the release's manifest, so reviewers of the new team approve.
* The app record's team changes when the release is promoted, or at once while nothing is live
  yet, with an `app.updated` trail event (`field: team`, before, after).
* The capability diff reports a team change as a visibility change; the share dialog says
  "With this version the app moves to the team X".
* While a review is open, its reviewers (claimed, delegated, or eligible for one of its required
  roles by the same check as approve) may read that release's detail
  (`GET apps/{id}/releases/{release_id}`), even when the app's live release belongs to the old
  team. Nothing else opens up: not other releases, the app record, drafts or history, and not for
  people who are merely in the review queue. Everyone else gets the 404 of an unknown app.

### Plain language

* The publish preview carries an `owners` status (accountable or deputy missing, emergency
  contact missing, whether the caller may choose the deputy) and an optional `team_change`. The
  first step of the share dialog lists what is still needed; nothing is found out only at the end.
* Each refusal code maps to its own sentence and next step: deputy → picker right there; team →
  settings; qualification → qualification page (with the level when known); accountable person and
  emergency contact → app management. The same text appears in the checks panel and the settings.
* The settings tab shows only warnings and blocking findings, each message once with a count.
  Informational findings stay in the share dialog's technical details.
* Team options leave out qualification groups (`PAPAIA_STUDIO_CP_QUALIFICATION_GROUP_PATTERN`,
  default `papaia-studio-q[0-4]`) and groups named in role mappings, and show display names.
  Purpose categories are translated.
* For block apps the share dialog states checks and changes as sentences, using the table names
  the author gave; the technical lists stay behind a "Technical details" disclosure.

## Consequences

* Authors choose a deputy by name without leaving the share dialog; the account id field is gone
  from the console (the API keeps `PUT owners` for administrators and the CLI).
* Display names of the author's own team are visible to the accountable person of a shared app,
  20 at a time. That is the smallest set the task needs; it is no wider than what a team calendar
  shows.
* People appear only after they have signed in once (the principal cache is filled at sign-in or
  by SCIM). The empty state says so.
* The rate limit is kept per control-plane process. With several replicas a caller gets the limit
  once per replica; the result cap and the eligibility rules still apply.
* Two people with the same display name in one team cannot be told apart in the picker. The
  author can ask the chosen person to confirm; the trail records who was chosen.

## Amendment 2026-12-30: handing an app over by name

A usability review showed that the accountable person could hand an app over only by typing the
colleague's account id, and that the management page showed owners as account ids.

- `GET /api/v1/apps/{app_id}/owners` also answers `accountable_name` and `deputy_name`, the display
  names of people the caller may already see as owners.
- `GET /api/v1/apps/{app_id}/accountable-candidates` lists the same people as the deputy picker,
  under the same rules (accountable person only, members of the manifest's team, the owner rule,
  20 names, rate limit), also for a private app; `current` marks the deputy. Its handles carry a
  purpose of their own (`app-accountable`), so a deputy handle never hands an app over and the other
  way round.
- `PUT /api/v1/apps/{app_id}/accountable` with such a handle makes that person accountable through
  `set_owners` (`via: team_picker` on the trail); the deputy stays unless the new accountable person
  was the deputy. A handle that is not on the requester's list answers `422 owner_unknown`.
- The console offers the account id field only behind "Mit Kennung übergeben".
