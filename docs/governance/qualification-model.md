# Qualification model

Qualification is a permission dimension (spec principle 6): what a person may *build, share and
approve* depends on a verified qualification level, checked server-side on every author action
on every path (console, CLI, builder MCP server). Using released apps never requires
qualification.

The model is designed as **enablement, not sanction**. It stores the minimum needed to prove that
a person was qualified at a point in time (QUA-04), expiry leads to a change freeze rather than
shutdown (QUA-05), and the first steps require no course at all (GOV-02).

## Levels

| Level | May | Typical evidence | Default validity |
|---|---|---|---|
| **Q0 use** | Run released apps, browse catalog, give feedback, sandbox with demo data | None | — |
| **Q1 private builder** | Build private apps; demo data; own uploads (private, expiring, not shareable); read data up to `internal` that the person can already access; LLM per class policy; share drafts with a test group ≤ 5 when no company data is used | Automatic for employees with contextual hints; preset `strict`: 15-minute module | Unlimited |
| **Q2 team builder** | Share with team/department; read `internal` and `partner_contact`; data views of class `internal`; export `internal`; fork templates | 30-minute module plus practice task (first team app passes review), or placement test, or built-in quiz | 24 months |
| **Q3 data builder** | Classes `personal`, `employee` (aggregated views only), `confidential`; write scopes; LLM with data; egress channels; organisation-wide reach. `special` / `professional_secret` only with additional attribute | Advanced modules (60–90 minutes in total, modular); evidence **only** from IdP or LMS | 12–24 months (preset) |
| **Q4 reviewer** | Approve releases up to the reviewer's own class; never own versions, forks or team-role detours | Reviewer module, checklist, nomination by area or data owner | 12 months |

Levels are cumulative. Presets adjust validity, grace period and whether Q1 requires a module
(QUA-01); the console presents them to users in plain language as *Use*, *Build for me*, *Build for my team*,
*Build with data*, *Review*.

## Additional attributes

Independent of the level and also delivered as claims or imports:

- Confidentiality obligation / § 203 StGB (required for `professional_secret`)
- Special categories authorisation (required for `special`)
- Volunteer obligation (association preset: short module plus signed declaration)
- Data owner (per view or source)
- Reviewer roles: DPO reviewer (without real-data access), ISO reviewer
- Works council / staff council reader and blocking right
- Administrative roles (see [security-model.md](../security/security-model.md#7-administrative-roles))

## Evidence sources

| Source | Max level | Notes |
|---|---|---|
| IdP claim (`ty_qual`) or group pattern | Q4 | Preferred; the IdP remains the authority. The level of the last console sign-in is kept for calls of other modules (ADR-0091) |
| LMS via webhook, SCIM or CSV import | Q4 | Import requires `platform_admin`; four eyes for bulk changes |
| Built-in quiz | **Q2** | Stored in a signed platform attribute store. The quiz never writes IdP groups. Capped at Q2 because a quiz is easy to game; higher levels need a human-confirmed record (RT conflict) |
| Placement test | Q2 | Repeatable, attempts not stored (QUA-07, 0.2) |

## Stored data

Per principal and level: `level`, `achieved_at`, `source`, `module_version`, `valid_until`.

Nothing else: no scores, no attempts, no durations, no answers. This keeps qualification data out
of performance evaluation (§ 87(1) no. 6 BetrVG) and is part of the framework agreement template.

## Checks

Server-side, on every action, identical for all paths (QUA-03):

| Action | Required level |
|---|---|
| Create private app, upload own file | Q1 |
| Share with test group ≤ 5 (no company data) | Q1 |
| Request team/department reach | Q2 |
| Request scope on class `internal` view, export `internal` | Q2 |
| Request scope on `personal`, `confidential`, write, egress, LLM with data, org reach | Q3 |
| Request scope on `special` / `professional_secret` | Q3 + attribute |
| Approve review of tier T / H / K | Q4 with class ≥ release class |
| Become owner or deputy of a shared app | Level required by the app's tier |

Denials use plain language, name the missing level, link the module and its duration, keep the
draft, and never name resources the person may not know (QUA-06):

> You can keep working on this draft. To share it with your team you need "Build for my team"
> (30 minutes, online). [Start the module] — your draft stays where it is.

## Expiry and recertification

1. Reminders to the **person** 30 and 7 days before `valid_until` (QUA-05). Managers are not
   informed.
2. After expiry: change and publish freeze for the person's author actions. Apps they own keep
   running.
3. Grace period (default 30 days); pause during documented absence.
4. If an app falls below the required owner qualification, an app-related handover task goes to
   the team **without stating the reason**.
5. Event-driven delta modules after policy changes, new data classes or incidents.
6. Revocation for misconduct only with documented justification and through the IdP.

## Point-in-time evidence

`GET /api/v1/qualifications` with an `at` date answers "who was allowed to do what on date X,
with which qualification" (QUA-10, 0.2). This supports evidence for the literacy obligation in
Art. 4 Regulation (EU) 2024/1689 (see
[regulation-eu-2024-1689.md](../compliance/regulation-eu-2024-1689.md)).

## Co-determination

Training content and the qualification procedure are subject to co-determination on vocational
training (§ 98 BetrVG). The framework agreement template covers: training during working time,
access for all employees, languages, accessibility, no storage of results beyond the level.
See [works-council.md](../compliance/works-council.md).

## Curriculum

Module content and learning goals: [training/curriculum.md](../training/curriculum.md).
