# Four eyes: the platform setting

Studio follows the one four-eyes setting of the platform, `approvals.four_eyes` (`on`/`off`) in the
platform catalogue the core renders (`platform/services.json`, read through
`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`). As part of the platform Studio keeps no setting of its own; no preset and no
size profile switches anything about it. The operator changes the setting in the core, which audits every
change. Without the platform the operator sets it at installation; it is never changed in the console.

## Value in effect

| Situation | Value |
|---|---|
| Security profile `kritis` (Studio's own or the catalogue's) | `on`, cannot be switched off |
| Catalogue readable, profile `standard` | the catalogue's value; without an `approvals` block the default `off` |
| Studio without the papaia platform (mode `standalone`, no catalogue configured), profile `standard` | the operator's `PAPAIA_STUDIO_FOUR_EYES` (Compose), `governance.fourEyes` (chart); default `on` |
| Catalogue configured, but file missing, unreadable, larger than 1 MiB, unknown profile or any value other than exactly `on`/`off` | `on` (fail closed) |

The value is read at every decision (`papaia_studio_core.four_eyes`,
`services/four_eyes.py`), so a change takes effect at the next request.

## What it decides

The setting is the one switch for every approval in Studio ([ADR-0106](../adr/0106-the-four-eyes-setting-decides-every-approval.md)).
It decides the person rule only: whether the person who submitted something (proposed a change,
opened a request, triggered a kill switch, asked for lifting it, set a flag, wrote a version) may
decide it herself.

| | `on` | `off` |
|---|---|---|
| Review of a version (`POST /reviews/{id}:approve`) | Separation of duties unchanged: requester, commit authors, co-authors and committers, authors of the fork origin, linked accounts of any of them and roles delegated by an involved person are refused with `STUDIO-REVIEW-001` (alias of `PK-REVIEW-SELF`, message key `review.self`) | The author who holds the approver role may approve; the trail event `review.approved` carries `selbstfreigabe: true` |
| Several approvals of one version ([ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md)) | Every entry comes from a different person | One person may decide every entry in T and H; K always needs two people |
| Approval rules (`PUT /config/approval-rules/default`) | A second platform administrator approves the change | The change applies at once and is recorded as `config.applied` |
| Configuration change (`POST /config-changes/{id}:approve` and `:reject`: connections and other catalog entries, models including those for images and speech, role mappings, chat clients (adding, switching on, raising the class), clearances, egress targets, weaker tenant settings, branding; tool protection `:approve-change`) | A second person decides; with a data owner, two people give the two approvals | The proposer may decide; with a data owner, one person holding both capacities approves once; `config.approved`, `config.rejected`, `config.approval_recorded` and `connector.tool_change_approved` carry `selbstfreigabe: true` |
| Policy (preset) version (`POST /policies/{id}:approve` and `:reject`) | A second platform administrator, or a works-council member for codetermination settings | The proposer may decide, still only with the role the change needs; `policy.activated` / `policy.rejected` carry `selbstfreigabe: true` |
| Kill switch confirmation (`POST /killswitches/{id}:confirm`) | A different person than the one who triggered it | The person who triggered it may confirm; `kill.confirmed` carries `selbstfreigabe: true` |
| Lifting a kill switch (`POST /killswitches/{id}:lift`, two calls) | The second call comes from a person who neither asked for lifting nor triggered the switch, under none of her accounts (`kill.lift_denied` on refusal) | The same person may make both calls; `kill.lifted` carries `selbstfreigabe: true` |
| Data-subject request (`POST /subjects/requests/{id}:approve` and `:reject`, export and erasure; `:close` for a correction) | A second privacy coordinator | The coordinator who opened the request or asked for erasure may decide; `subject.export_approved`, `subject.erased`, `subject.rectified` and `subject.request_rejected` carry `selbstfreigabe: true` |
| Clearing a forced audit-relevant flag (`POST /apps/{id}:set-audit-relevant`) | A different person than the one who set it | The person who set it may clear it; `app.audit_relevant_changed` carries `selbstfreigabe: true` |

Never affected by the setting:

- the role and qualification checks of every route (no reviewer role, no approval; codetermination
  settings only by the works council), step-up sign-in, deadlines and required reasons;
- functional (non-personal) accounts, which never approve;
- two different people for the approvals of a version in tier K (`approver_not_distinct`);
- the audit trail: every decision is recorded, a self-decision with `selbstfreigabe: true`.

Nobody switches the setting inside Studio: it has no route, field or preset for it. Changes that
protect more need no approval in either position, for example switching a chat client off.

The first activation of a profile by the only administrator (ADR-0055) stays as it is; while the
setting is off, the ordinary proposal and approval by the same person reaches the same result.

The console reads the value from `GET /api/v1/me` (`four_eyes`) to enable the decision buttons on
the caller's own items, and "Meine Aufgaben" lists the caller's own submissions while the setting is
off. The server checks every decision again.

## Setup

`GET /api/v1/admin/setup` (platform administrators) and the console page *Administration › Setup*
show the three setup steps (connect sources, who may build, who reviews), the setting as
"Freigaben: Vier-Augen-Prinzip an|aus" and, while it is on and fewer than two active people hold the
reviewer role, the missing second person.
