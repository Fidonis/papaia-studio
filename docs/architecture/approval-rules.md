# Approval rules: document and API contract

Decision: [ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md). Model and function:
`packages/core/src/papaia_studio_core/approvals.py`. Service: `services/approval_rules.py` of the control
plane. The exact schemas are in `services/control-plane/openapi.json`.

## The document

Collection `approval-rules`, only name `default`.

```yaml
tiers:                       # T and H only; a missing tier follows the preset
  T:
    mode: live_first         # T: none | live_first | before_use; H: live_first | before_use
    days: 5                  # live_first only: working days, 1 to 90
    on_overdue: revert_private   # live_first only: revert_private (default) | notify
    entries:                 # none: empty; else one or two
      - alternatives:        # 1 to 20; any one of them decides the entry
          - {kind: person, id: <account id>}
          - {kind: group, id: <directory group id>}
          - {kind: role, id: team_reviewer}  # team_reviewer, data_owner, iso, dpo, peer
additional:                  # up to 100; order has no meaning
  - when: {kind: connection, id: erp}   # connection | data_source | target | team
    entry: {alternatives: [{kind: role, id: data_owner}]}
```

`target` is `<channel>/<target>`, for example `mail/partner`. The server adds `label: {de, en}` to people and
groups; a client may send it back or leave it out. An empty document (`{}`) returns to the preset.

## Reading and writing

| Call | Who | Purpose |
|---|---|---|
| `GET /api/v1/approval-rules` | platform administrator, compliance readers | Everything the settings page shows (below) |
| `GET /api/v1/approval-rules/options` | platform administrator | `roles`, `directory` (`ok`, `absent`, `invalid`), `groups`, `connections`, `data_sources`, `targets`, `teams`, each `{id, label}` |
| `GET /api/v1/admin/users?active=true&q=` | platform administrator | People: `sub` is the `id` of a person |
| `PUT /api/v1/config/approval-rules/default?dry_run=true` | platform administrator | `{spec}` → `diff`, writes nothing |
| `PUT /api/v1/config/approval-rules/default` | platform administrator, recent sign-in | `applied`; with four eyes `202 pending_confirmation` and `change_id` |
| `POST /api/v1/config-changes/{id}:approve`, `:reject` | platform administrator | Decide a waiting change |
| `POST /api/v1/reviews/{id}:reassign` | platform administrator, recent sign-in | `{reason}` → the review with the approvers of the rule in force |

`GET /api/v1/approval-rules` answers:

- `version` (0: no document), `updated_at`, `updated_by_name`, `document`, `four_eyes`, `preset_name`;
- `rows`: one per tier G, T, H, K with `choices` (one choice: the tier is fixed), `configured` (false: the
  preset answers), `mode`, `days`, `on_overdue` and `entries`;
- `additional`: `when`, `known` (the connection, source, target or team exists) and `entry`;
- an entry has `key`, `origin`, `because`, `reachable` (false: nobody can decide it, such versions wait) and
  `alternatives` with `kind`, `id`, `label`, `problem` (`person_inactive`, `person_erased`, `group_missing`,
  `group_empty`: nobody of it has signed in yet, `role_empty` or `null`); `only_one`: a single person can decide it;
- `profile_rows`: what the organisation profile alone says for T and H; a row the document leaves out follows it;
- `pending_change` and `pending_document`: the change that waits to be confirmed, and the document it would put in force;
- `live_below`: running versions without an approval today's rules ask for (`app_id`, `app_name`,
  `app_slug`, `release_number`, `tier`, `needs`). They keep running.

Configuration as code: `kind: ApprovalRules`, `metadata.name: default`, `spec` as above. `papaia-studio admin apply`
proposes the change, `admin export` writes ids without names. A person whose data were erased has an id that starts
with `erased:`; it matches nobody.

Errors: `422 invalid_document` (shape, or something no document can say), `approver_unknown`,
`approver_group_unknown` (with `approver`; a vanished person or group the document already names is kept),
`invalid_name`; `409 approvers_unchanged` when a reassignment would change nothing.

## The one way to a running version

Every way ends in `_go_live` (`services/apps.py`): a request, the last approval, `:promote`, the works council's delayed
promotion, `:rollback` and `:restore`. It asks today's rules as if the same files were requested now:

- **Refused.** A version a review rejected never runs again: `409 release_rejected`; a rollback passes over it. A request
  for exactly the same files is reviewed before use.
- **Enough.** Nothing to review against the last version that met its requirement, or the version's own review has every
  entry today's rules ask for: it runs.
- **Live first.** It runs with an open review. A version that owed one before gets it back with its old deadline; once that
  has passed, it is reviewed before use.
- **Not enough.** The version becomes `pending_review`, a review opens and the running version stays. `:promote` and
  `:rollback` answer `200` with that status.

The overdue job alone goes another way (`turn_private`): only to the private copy, and the shares in force wait again.

A share takes effect only in `free_shares.put_in_force`: with the running version, and when the people who must approve the
wider audience did, or nobody has to. An app that is shared is never harmless, whatever reach its manifest names.

"Uploaded" and "who wrote it" come from `services/provenance.py`: the commits since the approved versions a version builds on,
and every commit that wrote a file no approved version has, also in the apps it was copied from.

`tests/test_approval_gate.py` lists every caller of these functions; a new one fails the test.

## What versions and reviews say

- `GET …/publish-preview`: `approval` with `when` (`none`, `live_first`, `before_use`), `reason` (`harmless`,
  `unchanged`, `rule`, `required`, `import`, `service_account`, `owed`), `entries`, `days`, `distinct_people`,
  `rules_version`. `approvers` keeps the keys of the entries.
- A review and `release.review` have `entries` next to `required_roles`, which holds their keys. `role` in claim,
  approve, reject, request-changes and delegate takes a key; for an entry of one role it is the role's name, as before.
  `alternatives` name `role` or `label` and never an account or group id.
- A decision has `self_approval`. An app's status has `no_approval_needed`, `self_approved` and `rejected`.
- `GET /api/v1/qualifications/me` and the gateway's session have `reviewer`: reviews may wait for the person
  although no review role says so. It opens the page "Reviews" and grants nothing.
- `Release.risk.requirement` keeps the frozen requirement with its ids, for the audit.
