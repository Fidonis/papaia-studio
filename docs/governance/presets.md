# Governance presets

A preset is a versioned, named bundle of governance settings (GOV-03). It lets organisations of
very different sizes start with a coherent configuration instead of tuning dozens of parameters.
Presets are YAML (config-as-code), validated by `papaia_studio_core.presets`, applied with
`papaia-studio admin apply`, changed by proposal and approval, and every change is a trail event (GOV-18). The
active preset is visible to everyone.

The built-in presets live in `packages/core/src/papaia_studio_core/presets/`. This page summarises them;
the YAML files are authoritative.

## Floors that no preset can lower

Preset validation rejects any preset that violates these rules, so the enforcement core is the same
everywhere:

- `k_min ≥ 5` (minimum group size for aggregates and usage figures).
- Routing and export rules are monotonic: a more sensitive class never gets more LLM locations or
  laxer export than a less sensitive one.
- `special` and `professional_secret` are never routed to `third_country` backends.
- The forbidden purposes `employee_ranking`, `employee_scoring` and `llm_employee_evaluation` are
  always in the `forbidden` list (GOV-21).
- The test group may not exceed the reach that requires review.
- Critical-tier (K) releases are never post-reviewed.
- `employee_data_views_only: true` keeps employee data on aggregating views (WC-03).
- Critical-tier (K) releases always need both `data_owner` and `dpo` among the approvers.
- At least one `platform_admin` and one `killswitch` holder (`role_minimums`).
- Recertification of K releases is never switched off while K is possible
  (`recertification_months.K` is not `null` when `max_tier` is `K`).
- Platform-identity data views are capped at `confidential` at most (`service_view_max_class`);
  they never carry `special` or `professional_secret`.
- Offline insert queues hold at most `internal` (`offline_max_class`).
- Kiosk idle timeout between 30 and 600 seconds (`kiosk_max_idle_seconds`).
- With works-council features on, the objection period is at least 7 calendar days.
- External mail recipients receive at most `partner_contact` (`mail_external_max_class`).
- The access simulator and the kill switches cannot be hidden in the console (`ui_hidden_areas`).

Kill switch, gateway enforcement, CSP, no tokens in the browser and no content logging are not
preset settings at all.

## Built-in presets

| Preset | For | Default |
|---|---|---|
| `midsize` | Mid-sized organisations without special regulation (profile "mid-sized") | **yes** |
| `small` | Up to about 50 people (profile "small") | |
| `professional` | Professional practices bound by § 203 StGB, up to about 150 people (profile "professional") | |
| `large` | More than 1000 people, NIS2 entities (profile "large") | |
| `association` | Associations and clubs run by volunteers | |
| `codetermined` | Organisations with a works council and framework agreement (profile "mid-sized" with works council) | |
| `strict` | Regulated organisations (NIS2 entities, ISO/IEC 27001 certified) | |
| `public_sector` | Public administrations | |

## Organisation profiles (release 0.2)

Four presets carry a `size_profile` and are chosen in the console as an organisation profile:
`small`, `professional`, `midsize` (or `codetermined` with a works council) and `large`. The
comparison and the reasons are in [size-profiles.md](size-profiles.md). Fields added in 0.2:

| Field | Default | Floor | `small` | `professional` | `midsize` / `codetermined` | `large` |
|---|---|---|---|---|---|---|
| `size_profile` | `null` | – | `small` | `professional` | `midsize` | `large` |
| `max_tier` | `K` | – | `H` | `K` | `K` | `K` |
| `role_minimums` (admin / kill switch) | 2 / 2 | ≥ 1 / ≥ 1 | 1 / 1 | 1 / 2 | 2 / 2 | 2 / 2 |
| `recertification_months` | G/T 12, H/K 6 | K not `null` with `max_tier: K` | all `null` | K 12 | G/T 12, H/K 6 | G/T 12, H/K 6 |
| `required_fields_from_team` | `full` | – | `purpose_owner` | `purpose_owner_deputy_k` | `full` | `full` |
| `qualification.short_share_module` | `false` | – | `true` | `false` | `false` | `false` |
| `post_review.on_overdue` | `notify` | – | `revert_private` | `revert_private` | – | – |
| `ui_hidden_areas` | none | simulator and kill switches never | five areas | five areas | none | none |
| `review_fallback` | 3 working days, notify `platform_admin` | never changes required approver roles | default | default | default | default |
| `service_view_max_class` | `confidential` | ≤ `confidential` | `internal` | `internal` | `confidential` | `confidential` |
| `offline_max_class` | `internal` | ≤ `internal` | `internal` | `internal` | `internal` | `internal` |
| `kiosk_max_idle_seconds` | 300 | 30–600 | 300 | 300 | 300 | 300 |
| `builder_clients_enabled` | `true` | – | `true` | `true` | `true` | `false` |
| `works_council.enabled` | `true` | – | `false` | `false` | `midsize` false, `codetermined` true | `true` |
| `works_council.feed_mode` | `hold_until_deadline` | – | – | – | `hold_until_deadline` | `hold_until_deadline` |
| `mail_external_max_class` | `internal` | ≤ `partner_contact` | `internal` | `internal` | `internal` | `internal` |
| T / H / K approvers | spec defaults | K: `data_owner` + `dpo` | `peer` / `data_owner` / – | `peer` / `data_owner` / `data_owner`, `dpo` | spec defaults (`codetermined` K adds works council) | `team_reviewer` / spec default / `data_owner`, `dpo`, `iso` |

`peer` is a new approver role: any other person whose qualification permits sharing at the
release's reach. Separation of duties applies unchanged. The YAML files remain authoritative.

### What `builder_clients_enabled` covers

The switch decides whether apps may be built from programs outside papaia Studio. The gateway
enforces it for the tenant of the person, in the presets and in every custom preset.

| Path | With `false` |
|---|---|
| Chat clients and other programs that connect to the builder MCP server | Nothing works: no connection, no new or renewed token, and no function with a token that already exists |
| papaia Work, building functions (create, read, change and check drafts, ask for publication, templates and build rules) | Refused |
| papaia Work, reading functions `find_apps`, `list_my_apps`, `list_my_tasks` | Stay: they show the person's own lists and existing apps, no drafts, and build nothing |
| Command line `papaia-studio` | Not covered: a tool of the platform itself, which also applies configuration; it has its own channel and never publishes |
| Build help in the console and drafts that papaia Assist prepares | Not covered: the platform calls the model itself, routed by data class, and a person creates the draft in the console |

A change takes effect with the policy, usually within two seconds, also for tokens in use. Sign-ins are
not deleted: switched on again within their lifetime (12 hours at most), they continue. If the
gateway cannot read the policy, building is refused until it can. People and programs get the
reason in German or English; refusals are recorded as the security event `builder_clients_refused`.

**One switch for all, one per program.** The preset switch stops every program at once and needs a policy
version, so an approval. To stop or limit a single program, use its registration
(Administration → Settings → External programs, [ADR-0099](../adr/0099-registered-chat-clients.md)): switching
off applies at once. The preset switch is asked first: while it is off, no registration opens anything.
papaia Work has no registration; the platform pairing and the preset switch govern it.

### Presets and approval rules

`review_matrix` and `post_review` answer for every tier the administrators' approval rules leave open. The rules are
a document of their own ([ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md)): choosing another
profile or preset never changes them. A tier with an empty list of `approver_roles` uses those of the specification.

## Settings by preset (release 0.1 presets)

| Setting | `midsize` | `small` | `association` | `codetermined` | `strict` | `public_sector` |
|---|---|---|---|---|---|---|
| Visible data classes | all 8 | 6 (no `special`, `professional_secret`) | 4 (`public`, `internal`, `partner_contact`, `personal`) | all 8 | all 8 | all 8 |
| Q1 automatic (no module) | yes | yes | yes | yes | **no** | yes |
| Validity Q2 / Q3 / Q4 (months) | 24 / 24 / 12 | 24 / 24 / 12 | 36 / 24 / 24 | 24 / 24 / 12 | 12 / 12 / 12 (Q1: 24) | 24 / 12 / 12 |
| Grace period (days) | 30 | 30 | 60 | 30 | 14 | 30 |
| Post-review | no | T and H within 14 days | T within 30 days | no | no | no |
| Review overrides | spec defaults | T: team reviewer, 3 days | T 5 / H 10 / K 20 days | K adds works council | H and K add ISO | H and K add ISO |
| `review_sample_rate` | 0.1 | 0.1 | 0.1 | 0.1 | 0.25 | 0.2 |
| LLM `third_country` allowed for | `public` | `public`, `internal` | `public` | `public` | none | none |
| LLM local-only from | `special` | `special` | `special` | `employee` | `employee` | `personal` |
| Export `aggregate_only` from | `employee` | `employee` | `employee` | `employee` | `personal` | `personal` |
| Export denied from | `special` | `special` | `special` | `special` | `confidential` | `confidential` |
| Egress max class | `personal` | `personal` | `personal` | `personal` | `internal` | `internal` |
| Works-council objection period (days) | 14 | 14 | 14 | 21 | 14 | 14 |
| Additional forbidden purposes | — | — | — | performance reporting, access monitoring, behaviour monitoring | access monitoring | performance reporting, access monitoring |

All presets: test group ≤ 5, review required from reach > 25, `k_min` 5, reminders at 30 and 7 days.

## Small organisations

*(Resolves RF-09.)* `small` and `association` reduce visible classes and allow post-review for
lower tiers, so that an organisation without dedicated reviewers is not blocked. Critical releases
always need prior review; an external DPO can act as reviewer. Since 0.2 the `small` and
`professional` profiles add colleague review (`peer`) and turn overdue post-reviews into private
releases; the reviewer-capacity fallback (`review_fallback`, GOV-20) notifies administrators and
lets deputies act after the configured working days.

## Works-council categories

Each preset defines purpose labels in three lists (`allowed`, `case_by_case`, `forbidden`) that
map to the framework agreement's category model (WC-01). Organisations with an agreement copy the
agreed lists into their own preset. See [works-council.md](../compliance/works-council.md).

## Hard-blocked purposes

GOV-21 requires blocking `emotion_inference` and `recruitment_screening` in addition to the three
mandatory labels above (Regulation (EU) 2024/1689 Art. 5(1)(f) and Annex III point 4(a)). Until they
are part of the mandatory set in `papaia_studio_core.presets`, add them to the `forbidden` list of your
preset.

## Custom presets

Copy a built-in YAML file, change `name`, adjust values within the floors, and apply it. Rules for
changes:

- Proposal and approval by a platform administrator, a second one while the platform four-eyes setting
  is on ([four-eyes.md](four-eyes.md)), and a trail event (GOV-18).
- With a framework agreement, changes to logging, retention, categories or k follow the agreed
  works-council procedure; record the agreement version alongside the preset.
- Tightening takes effect immediately; loosening applies to new releases, while existing approvals
  keep their recorded tier until recertification.

## Editing presets in the console

Administration → Policies → Presets → "New preset from …" opens an editor that starts from the
active preset or from a shipped one (contract §6 C6).

- **Form and YAML.** The form is generated from the core's field metadata (`GET /api/v1/presets`,
  field `fields`), so it always matches the preset model. Every field shows its help text; fields
  guarded by a floor show the floor in words, number inputs carry the validator's bounds, and data
  classes above a floor (for example `offline_max_class` above `internal`) cannot be chosen.
  Lists and nested settings are edited in the YAML tab; both tabs edit the same document.
- **Live validation.** Every change is checked by the server (`POST /api/v1/presets:validate`)
  with all floors included. Problems are shown at their field and in a summary; "Propose" stays
  disabled until the preset passes.
- **Preview.** "Preview changes" (`POST /api/v1/presets:diff`) lists every changed field against
  the active preset and marks changes that weaken protection in words, plus a YAML diff. Nothing is
  stored by previewing.
- **Approval.** "Propose" stores a proposal (`POST /api/v1/policies`). It takes effect only when a
  platform administrator approves it, a second one while four eyes are on (with a works council, a works-council member for
  changes to works-council settings). The pending list shows the same diff ("Show changes",
  `GET /api/v1/policies/{id}/diff`).

The editor is a convenience: the validator and the approval are the controls, and the same rules
apply to presets proposed through the API or configuration as code.
