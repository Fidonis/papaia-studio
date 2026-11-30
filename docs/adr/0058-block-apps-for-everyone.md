---
status: accepted
date: 2026-11-17
decision-makers: papaia Studio maintainers
consulted: ADR-0003 (sandboxed iframe bridge), ADR-0008 (builder data ceiling), ADR-0021 (builder chat), ADR-0038 (vetted libraries), docs/architecture/builder-for-everyone.md
informed: console, SDK, gateway, control-plane and core maintainers
---

# Block apps: a declarative layer so that everyone can build apps

## Context and problem statement

Building an app today means editing files: HTML, JavaScript and the YAML manifest. That is fine
for developers and hopeless for the people who build their tools in Excel today. The concept in
`docs/architecture/builder-for-everyone.md` asks for a layer where an app is *assembled* from
ready-made blocks, either by hand (drag and drop, dropdowns) or by the assistant, and where free
code always stays possible.

## Decision

1. **A block app is described by one file, `app.screens.json`.** Its format is the JSON Schema
   `packages/core/src/papaia_studio_core/schema/screens.v1.json`. It names data sources, the
   app's own tables and screens made of blocks. It contains no code.
2. **A vetted block runtime renders it** inside the existing sandbox. The runtime is an ordinary
   ES module (`@papaia-studio/blocks`, built on Preact and htm from the vetted libraries) that is
   vendored into the bundle like the SDK. It talks to data only through the SDK, so the gateway
   enforces everything exactly as for hand-written apps. A block app is still a static bundle:
   `index.html` + the runtime + `app.screens.json` + `papaia-studio.yaml`.
3. **The manifest is derived, not written.** A deterministic function turns the screens file into
   the manifest's `spec.permissions`, `spec.store` and `spec.offline`. Metadata (name, team,
   purpose, reach) stays editable in the settings form. The builder writes both files in the
   same commit; the server's check pipeline stays authoritative. Because permissions follow from
   the blocks, a block app requests exactly what it uses.
4. **Three levels on one app.** Blocks (drag and drop, inspector with dropdowns), the assistant
   (writes `app.screens.json` through constrained output), and code. A `custom` block references
   a hand-written module in the bundle; "convert to code" (eject) is a later, one-way step.
5. **Blocks of v1:** `heading`, `text`, `kpi`, `chart`, `table` (with inline edit on app tables),
   `form` (insert into an app table), `checklist` (items done per day or shift, stored in an app
   table), `custom`. Layout: a 12-column grid, each block has a width of `full`, `half`, `third`
   or `quarter`; blocks stack on narrow screens. A screen can be in `floor` mode (large touch
   targets for the shop floor).
6. **Writes in v1 go only to the app's own tables** (`store`). Write-back to connector tools
   follows with admin-curated write actions and a shell confirmation (concept, phase 3).
7. A fast review lane for block-only apps is **not** part of this record; it needs its own
   decision together with the framework agreement.

## Consequences

- Non-developers never see YAML or code unless they ask for it.
- The same block runtime can later be pinned by hash, which is the precondition for a lighter
  review of block-only apps.
- The format is versioned (`"version": 1`); the runtime refuses unknown versions with a clear
  message, and the builder migrates files forward.
- Templates gain block versions; hand-written templates stay.
