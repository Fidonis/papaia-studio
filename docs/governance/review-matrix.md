# Review matrix

Review depth follows risk, computed by `papaia_studio_core.risk.classify` from **data class × reach ×
capabilities** (spec §6.2, GOV-01). The goal is that harmless tools never wait for anyone and that
human attention goes to changes that move data.

## Risk tiers (preset `midsize`)

| Tier | Triggered by (any) | Approval | Target SLA |
|---|---|---|---|
| **G** green | Private; or template without new scopes; class ≤ `internal` | None — automatically inventoried | Instant |
| **T** team | Team or department reach; class ≤ `partner_contact` | Supervisor or champion (Q4) | 2 working days |
| **H** high | `personal` or `confidential`; write scopes; egress; LLM with data; organisation-wide reach; reach > 25; view beyond author's rights | Data owner (+ ISO for egress) | 5 working days |
| **K** critical | `employee`, `special`, `professional_secret`; write-capable LLM tools; report-relevant | Data owner + DPO (+ ISO); works council per framework agreement category | 10 working days |

The highest triggered tier wins. Hard-blocked purposes (GOV-21) are not a tier: they cannot be
approved by anyone.

Presets for small organisations (`small`, `association`) keep the same classification but allow
post-review for lower tiers and hide sensitive classes from the interface (resolves RF-09); see
[presets.md](presets.md). Approvers and SLAs per tier can be overridden by preset. Whether the
author may approve her own version is not a preset rule: it follows the platform four-eyes
setting, see [four-eyes.md](four-eyes.md).

## Rules of the organisation

Administrators can replace the preset's answer for T and H and add people for a connection, a data source, a
target or a team ([ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md),
[approval-rules.md](../architecture/approval-rules.md)):

| Tier | Row | Choices |
|---|---|---|
| G | Only for me, harmless | fixed: no approval |
| T | For a team | no approval, live first with a check within N working days, before use |
| H | Personal or confidential data, sending, writing into other systems | live first, before use |
| K | Specially protected | fixed: the preset's people (data owner and data protection at least), before use, two people |

- An entry lists people, groups (by directory id) and roles; any one decides it. Two entries are two decisions.
- Additional rules only add. The works council's approval cannot be configured away. A row for H replaces the
  automatic information-security approval for targets.
- Uploaded files and service accounts always need an approval.
- Rules count from the next version. Requirement, names and rule version are frozen with each version.
- An entry nobody can decide waits and gives administrators a task; they reassign the review with a reason.

Without a document everything on this page about presets applies unchanged.

## Who reviews what

| Reviewer | Reviews | Must have |
|---|---|---|
| Supervisor / champion | Team usefulness, plausibility, UI honesty, purpose | Q4, class ≥ release class |
| Data owner | Use of their views and connectors, reach beyond author rights, export volume | Data-owner attribute for that view/source |
| DPO | `employee`, `special`, `professional_secret`; data sheet, legal basis, retention, DPIA trigger | DPO reviewer attribute (no real-data access needed) |
| ISO | Egress targets, writes to critical systems, LLM tools | ISO reviewer attribute |
| Works council | Per agreement category: information feed (allowed) or active approval (case-by-case) | Works-council role |

## What triggers a human review

Every change creates a new immutable version and runs the check pipeline. Only a **non-empty
capability diff** (`papaia_studio_core.diff.capability_diff`) requires a human review at the computed
tier (GOV-04). The diff compares with the **last version that met its requirement**, not with the live
one: a change nobody approved stays in every review until somebody decides
([ADR-0108](../adr/0108-a-version-live-before-its-review-stays-owed-one.md)):

- permissions, constraints, scopes, views
- LLM system prompts
- dependencies (lockfile)
- store schema, and **form fields that write to the store** (resolves RF-05)
- visibility / reach
- egress targets

An empty capability diff auto-promotes, subject to sampling: preset `review_sample_rate`, default
0.1; 1.0 for report-relevant apps. Sampled releases go into the queue after promotion.

## Separation of duties

Enforced by subject id (GOV-05):

- approver ≠ any commit author in the diff range since the last approved release,
- approver ≠ release requester,
- forks inherit no approvals; team membership does not change the rule.

Owner = creator is allowed. Preset `small` permits **post-review** within N days for T and H
(never for K); post-reviewed releases are flagged in reports. The open review passes to every later
version with its deadline; an overdue one acts on the version that runs then.

## Review procedure

1. The shell opens the review with: capability diff, plain-language summary (0.2), check report
   (traffic light), data sheet, expectation-test results, accessibility findings.
2. Preview runs against the demo connector and fixtures (GOV-09). Real data only read-only under
   the author ceiling; write tools are blocked; never with the reviewer's rights.
3. Decision: approve (covers the release's scope set and digest), reject with reason (required,
   shown to the author in plain language), or delegate.
4. Every decision is a trail event.

## Queue and SLA

- Queue shows age, tier, SLA status; authors see a "parcel tracking" status (GOV-07).
- Delegation and deputies per reviewer; escalation to the area lead after SLA breach.
- Reviewer capacity per area is a metric (GOV-20, 0.2). If no qualified reviewer is available for a
  T release within the SLA, presets may switch it to post-review; H and K never.
- Champions must not be pressured: the SLA escalates to the organisation, not to the individual
  (A17).

## Reviewer checklist

| Area | Questions |
|---|---|
| Purpose | Is the purpose specific and legitimate? Is it a hard-blocked purpose? |
| Data | Is every scope necessary? Can a view or aggregate replace row data? Is the class right? |
| Reach | Does the audience need it? Is reach > author rights justified (data owner)? |
| UI honesty | Does the app ask for data it does not need (IBAN, passwords)? Does it imitate other systems? |
| LLM | Is the system prompt appropriate? Is data marked untrusted? Is the transparency notice visible? |
| Calculation | Do expectation tables cover normal and edge cases? Are they readable by the business owner? |
| Retention | Is `retention_days` set and proportionate? |
| Criticality | Is criticality set (from T) and is an emergency contact named for `high`? |
| Accessibility | Did the axe check pass? |
