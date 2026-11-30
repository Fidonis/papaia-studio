---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: ADR-0020, ADR-0023, ADR-0024, ADR-0025, ADR-0026
---

# Administration console: one page per task, capabilities mirrored from the server

## Context and problem statement

The administration area was one page with six tabs (connectors, views, policy, kill switch,
LLM models, quotas). It had no overview, no way to see who can reach which data, no data-flow
view and no security center. Its role checks used names the server does not know
(`policy_admin`, `inventory_manager`), so some people saw tabs that only answered 403 while
others could not see pages they were allowed to use. The kill switch sent an empty target for
the tenant level, which the server rejects.

The main question administrators ask is "can data leave through an app, and who can reach
what?". The console has to answer it from the same evaluation the gateway enforces, not from a
second implementation in the browser.

## Decision drivers

- Answers about access must come from the enforcing code (`papaia_studio_core.policy.evaluate` in
  the control plane, the gateway's own `simulate`), never from a re-implementation.
- The console must not show actions the server refuses, and must not hide actions it allows.
- Incident actions (kill switch, freeze) must be fast but deliberate.
- Every screen works with keyboard and screen reader, in German and English, at phone width.

## Decision

1. **One route per task** under `/admin/*`, mounted through the feature-route convention
   (ADR-0020) and loaded lazily: overview, users and roles, access simulator, data flows,
   security center, kill switches, data catalog, policies, settings. `/admin?tab=<old>` keeps
   working and forwards to the new page (incident runbooks link to it). `/inventory/:appId`
   is the app detail that all of these pages link to.
2. **Capabilities instead of role lists.** `features/admin/permissions.ts` names what a page
   needs (`adminRead`, `simulateAccess`, `killWrite`, …) and lists the roles the server
   accepts for it. A test reads `packages/core/.../roles.py` and the control-plane guards
   (`_READERS`, `_SIMULATORS`) so a renamed or added role fails CI. The navigation uses the
   same capabilities.
3. **Access answers from the enforcing code.** The simulator uses
   `POST /admin/access-simulations` for a person (recorded in the trail) and the gateway's
   `POST /gw/v1/admin/simulate` for a set of groups and roles, scope by scope. A person's reach
   across all apps comes from `GET /admin/users/{sub}`, which evaluates every app with the
   same function. The group reach table is labelled as an estimate (visibility and group
   requirements only) and links to the simulator for the exact chain.
4. **Flows are judged by the server.** The data-flow view takes `status` (`ok`,
   `blocked_by_policy`, `violation`) from the server; the console only adds a "risky" mark for
   personal data and above that may reach an LLM, an export or an egress channel. Colour is
   never the only carrier: the diagram is hidden from assistive technology and the matrix and
   list carry the same information as text.
5. **Deliberate incident actions.** A kill switch needs an impact preview, a reason and the
   typed target (or the tenant id) in a confirmation dialog. The tenant level targets
   `me().tenant`. For app and release switches the page can check propagation through the
   gateway (`reason_codes` contains `killed`); other levels state the documented two-second
   propagation.
6. **Exports are safe to open.** CSV cells that start with `=`, `+`, `-`, `@`, tab or CR are
   prefixed with an apostrophe; files carry a BOM for UTF-8. The configuration export writes
   every control-plane collection as a YAML stream in the `papaia-studio/v1` format with all
   strings quoted.
7. **Texts live with the feature.** `adminArea.*` and `inventoryArea.*` are separate catalog
   files mounted into the shared catalogs with one property each, so the area grows without
   conflicts in the shared files.

## Consequences

- Good: an administrator sees in one place what can leave through which app, why a person
  may or may not use a scope, and can stop it in a few steps.
- Good: role drift between console and server is caught by tests.
- Neutral: the existing connector, view, policy, LLM and quota panels are reused inside the
  new pages unchanged (they still use their own queries and `window.confirm`/`prompt` for
  pinning and lifting). Moving them onto `useRead`/`useWrite`, `DataTable` and dialogs is
  follow-up work.

## Deferred (recorded, not stubbed)

- **Branding** (logo, colours): `TenantSettings` has no fields for it. Since decided in
  ADR-0059 as a resource of its own, with its own tab in the settings.
- **App trail in the app detail**: `GET /trail` has no app filter; filtering pages in the
  browser would be incomplete. Needs a server filter.
- **Inventory list rewrite and bulk actions** (filters by owner, tier, class, state, last
  used; bulk freeze, archive, recertify) and the app detail sections for owners, usage and
  problem reports: the existing inventory page stays in place.
- **Compliance screens** (audit timeline with chain verification, works-council view, subject
  requests with typed confirmation for erasure, records-of-processing report): the existing
  pages stay; their role checks in the navigation now use the server's roles.
- **Policy class matrix and review matrix as tables, preset diff preview**: the preset panel is
  reused as is.
- **Server batch for group reach**: an exact "which apps can members of group X reach"
  answer needs a server endpoint; the console shows an estimate.
- **CLI kinds**: the configuration export emits `TenantSettings`, `Clearance`,
  `EgressTarget` and `QualificationCourse`, which `papaia-studio config apply` does not accept yet.
- **Console `ROLES` constant** (`api/types.ts`) still uses names the server does not know
  (`reviewer`, `policy_admin`, `inventory_manager`); the reviews navigation item depends on it.
  The admin area no longer uses it.
