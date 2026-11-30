---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0033 (release contract), ADR-0037 (size profiles), ADR-0038 (import and fixes), ADR-0040 (works-council feed), ADR-0042 (device features through the shell), release 0.2 contract §3 to §7
informed: control-plane, gateway, deploy and docs-templates builders
---

# Release 0.2 in the console: wire additions the UI relies on, and what it leaves for later

## Context and problem statement

The console was built in parallel with the control plane and the gateway, against the release 0.2
contract instead of a regenerated `openapi.json`. Several screens need fields the contract
describes in prose but does not pin to a response model, and a few console items depend on work
outside the console's paths (SDK bridge, shell headers). This record fixes those fields minimally,
so the server builders can add them, and states which console items are deliberately not part of
this delivery.

## Decision drivers

- No faked features: a screen that has no server behaviour behind it is not shipped.
- Existing answers only gain optional fields; the console reads them defensively until the
  generated types include them (`apps/console/src/api/contract02.ts`).
- The person's own rights stay the only rights an app uses; nothing here widens access.

## Decision outcome

**Fields the console reads (all optional, additive).**

- `AppOut`, `InventoryRowOut`, `LaunchOut`: `audit_relevant: bool`, `audit_relevant_forced: bool`
  (S11; the inventory column and the info-drawer line read them).
- `ReleaseOut` and the my-apps rows: `works_council: {status, objection_deadline} | null` with the
  feed statuses of M8. The author sees the state, never who objected.
- Works-council feed items carry `objections: [{id, reason, raised_at, withdrawn_at, is_own?}]`
  without names of members.
- `DataAccessItem` (launch): `identity: "person" | "platform"`; `DataSheetOut`:
  `platform_identity_sources: [str]` (S5).
- Catalog list entries (connectors, views, data sources, egress targets): `state:
  "pending_creation"` while a creation waits for the second person (B-4EYES).
- `GET /api/v1/me`: `ui_profile: {size_profile, hidden_areas, works_council_features}` (M9). Missing
  means nothing is hidden; `works_council_features` defaults to true.
- `GET /gw/v1/session`: `kiosk: {device_name, idle_seconds, max_session_minutes} | null` (S9).

**Creation detection (B-4EYES).** A change whose canonical YAML diff is a single hunk starting at
`@@ -0,0` is a creation; the confirmation dialog lists the `url`, `base_url`, `endpoint`, `host`,
`token_endpoint` and `*_ref` lines it adds. This is display only; the server decides.

**Size-profile hiding (M9).** Hiding removes menu entries only. A hidden page stays reachable by
URL and says so ("hidden in this profile"); the access simulator and kill switches are never
hidden. Without a works council the works-council menu entry is hidden as well.

**Kiosk pages without a session (S9).** `/kiosk` and `/kiosk/enrol` render above the router when
nobody is signed in (`SessionGate.publicView`), so a shared terminal shows a large "Sign in"
button instead of the generic sign-in screen, and enrolment works before any person signs in.

**Release status (B-BADGE).** The badge shows the 0.2 release status with the version in one
label; 0.1 values map as `draft → private`, `team → testgroup`; unknown values read as
`preview`, never as reviewed.

**Deferred, not faked.**

- C5 write actions: design-only in the contract.
- S6 photo capture and C2 offline queue and shell service worker: they need new `BridgeHost` hooks
  in `packages/sdk` (media capture, offline queue) and shell header changes owned by deploy
  (`worker-src 'self'`, `Permissions-Policy camera=(self)` on the shell only; frames keep
  `allow=""`). The console keeps `worker-src 'none'` and `camera=()` until both exist.
- C6 preset editor (form and YAML with diff): needs the field metadata of the core (`GET /presets`
  `fields`) to avoid a second, drifting copy of the preset schema in the console.
- M7 data-source form, S4 document classes, S12 outbound targets, S1 context-assertion facts: the
  generic configuration dialog (`ConfigApplyDialog`) already applies these collections with dry
  run and four eyes; dedicated forms follow once the server models are generated.

### Consequences

- Good: every shipped screen talks to a declared route; the contract test lists routes the server
  does not serve yet instead of failing silently.
- Bad: until `openapi.json` and the console types are regenerated, the new fields are read through
  hand-written readers. Integration removes `contract02.ts` types that the generator then covers.

## Amendment 2026-11-16: S6, C2 and C6 delivered

The three console items this record deferred are delivered; the deferral above no longer applies.

- **S6 and C2.** The SDK bridge has the `capturePhoto` hook and passes `queued` inserts through;
  the shell headers are `worker-src 'self'` and `Permissions-Policy camera=(self)` on the console
  origin only, while the app iframe and the app-host keep every device feature denied. `LaunchOut`
  gained `media_class` and `offline_tables`, and the session answer gained `person_tag`. The
  choices are recorded in [ADR-0057](0057-photo-capture-and-offline-queue-in-the-shell.md).
- **C6.** The preset editor no longer is deferred.
  - Field metadata reaches the console as `fields` on `GET /api/v1/presets`. It comes from the
    core `field_metadata()`, extended additively by `minimum`, `maximum` and `ceiling`.
  - `builtin_documents` comes with it, so an editor can start from any shipped preset.
  - To avoid a YAML parser in the browser, `POST /presets:validate` returns the parsed `document`,
    also below a floor. The console writes YAML with its existing writer and always validates,
    previews and proposes exactly the text shown.
  - A new shell-only route, `POST /presets:diff`, previews an unsaved document against the active
    preset. It uses the same `weakens` rules as `GET /policies/{id}/diff`.
  - Lists and nested maps are edited in the YAML tab.
  - Floors stay enforced by the validator and the four-eyes approval; the editor's bounds and
    disabled options are display aids only.
