# Four eyes: the platform setting

Studio follows the one four-eyes setting of the platform, `approvals.four_eyes` (`on`/`off`) in the
platform catalogue the core renders (`platform/services.json`, read through
`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`). Studio keeps no setting of its own; no preset and no size
profile switches anything about it. The operator changes the setting in the core, which audits every
change.

## Value in effect

| Situation | Value |
|---|---|
| Security profile `kritis` (Studio's own or the catalogue's) | `on`, cannot be switched off |
| Catalogue readable, profile `standard` | the catalogue's value; without an `approvals` block the default `off` |
| No catalogue configured, file missing, unreadable, larger than 1 MiB, unknown profile or any value other than exactly `on`/`off` | `on` (fail closed) |

The value is read at every decision (`papaia_studio_core.four_eyes`,
`services/four_eyes.py`), so a change takes effect at the next request.

## What it decides

The setting decides the person rule only: whether the person who submitted a change may approve it.

| | `on` | `off` |
|---|---|---|
| Review of a version (`POST /reviews/{id}:approve`) | Separation of duties unchanged: requester, commit authors, co-authors and committers, authors of the fork origin, linked accounts of any of them and roles delegated by an involved person are refused with `STUDIO-REVIEW-001` (alias of `PK-REVIEW-SELF`, message key `review.self`) | The author who holds the approver role may approve; the trail event `review.approved` carries `selbstfreigabe: true` |
| Connection approval (`POST /config-changes/{id}:approve` for `connectors`, tool protection `:approve-change`) | A second person approves | The proposer may approve; with a data owner, one person holding both capacities approves once; `config.approved`, `config.approval_recorded` and `connector.tool_change_approved` carry `selbstfreigabe: true` |

Never affected by the setting:

- the role and qualification checks of every route (no reviewer role, no approval);
- functional (non-personal) accounts, which never approve;
- distinct people for several required roles of one review (`approver_not_distinct`);
- every other configuration change (role mappings, presets, branding), which keeps its second person;
- registered chat clients (ADR-0099): adding, switching on and raising the class need a second person;
  switching off, lowering and renaming apply at once;
- lifting a kill switch: one person requests it, a different person completes it; neither the
  requester nor the person who triggered the switch completes it, under any of their accounts
  (`four_eyes_required`, trail event `kill.lift_denied`).

## Setup

`GET /api/v1/admin/setup` (platform administrators) and the console page *Administration › Setup*
show the three setup steps (connect sources, who may build, who reviews), the setting as
"Freigaben: Vier-Augen-Prinzip an|aus" and, while it is on and fewer than two active people hold the
reviewer role, the missing second person.
