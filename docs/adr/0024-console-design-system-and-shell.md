---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §2, §3, §14; ADR-0003, ADR-0015, ADR-0018
informed: maintainers of the console feature areas
---

# Console design system, application shell and route registration

## Context and problem statement

Release 0.1 shipped the console with a minimal component set: a few buttons,
form fields, a dialog, tabs and badges, styled with system fonts and one
colour scheme per OS preference. The administration and compliance areas that
follow (users and roles, access simulator, data flows, security events,
settings) need dense, consistent screens: tables with sorting, selection and
page tokens, confirmations for kill switches, KPI tiles, timelines for the
governance trail. Several people build these areas in parallel. How do we give
them one coherent, accessible design system and shell without a large UI
dependency, without weakening the shell's Content Security Policy, and without
every new area editing the composition root?

## Decision drivers

- WCAG 2.2 AA everywhere, provable in tests (the spec requires AA; 2.2 adds
  focus appearance, target size and dragging rules).
- The shell CSP stays strict: `default-src 'none'`, `script-src 'self'`,
  `style-src 'self'`, `font-src 'self'`, no inline code, no third-party hosts.
- No telemetry or third-party requests from the console (spec §7).
- Small and auditable supply chain: the console is a security boundary (it
  holds the session and the bridge).
- Parallel work on feature areas must not conflict in one route file.

## Considered options

1. Adopt a component framework (headless or styled) plus an icon package and
   a font CDN.
2. Build a small in-repository design system on semantic CSS tokens, vendor an
   OFL font and a subset of an ISC icon set, and let feature areas register
   routes by convention.

## Decision outcome

Chosen option: **2**.

- **Tokens.** `src/styles/tokens.css` defines scale tokens (type, space,
  radius, elevation, motion, layers) and semantic colour roles for light and
  dark mode, including risk tiers, the eight data classes, avatar pairs and a
  fixed chart series order. Dark mode applies by `prefers-color-scheme` unless
  the user chose a theme (`<html data-theme>`); the two dark blocks must be
  identical, which `test/contrast.test.ts` checks together with AA contrast of
  every text and UI pair. `prefers-contrast: more` and `forced-colors` are
  handled.
- **Theme before first paint.** `/theme-init.js` (a static file, because the
  CSP forbids inline scripts) applies the stored theme before React loads.
- **Fonts and icons are vendored**, not fetched: Inter and JetBrains Mono
  (SIL OFL 1.1, licence files in `src/assets/fonts/`) and 123 Lucide icons
  (ISC, `src/components/icons/LICENSE.lucide`) generated into a data module by
  `scripts/vendor-icons.mjs`.
- **Components** live in `src/components/`, one file per component, keyboard
  patterns from the WAI-ARIA Authoring Practices (menu button, combobox,
  tabs, dialog), native `<dialog>` for modals, drawers, sheets and the command
  palette. Every component has vitest + testing-library tests; axe runs on the
  components and on the whole style guide in light and dark mode.
- **Shell.** Sidebar grouped by task (Apps, Build, Review, Learn,
  Administration, Compliance), filtered by session roles and qualification;
  top bar with tenant, command palette (Ctrl/Cmd+K), language, theme and user
  menu; collapsible sidebar and a modal drawer below 64 rem; focus moves to the
  page heading after navigation and the new title is announced.
- **Route registration by convention.** A module
  `src/features/<area>/routes.tsx` that exports `routes: RouteObject[]` is
  mounted inside the shell (`import.meta.glob` in `App.tsx`). Navigation items
  are declared centrally in `src/layout/navigation.ts`; an item is shown only
  when a route for its path exists (`isAvailable`), so the sidebar never links
  to a page this build does not contain.
- **Style guide.** `/styleguide` renders every component; it exists only in
  development builds (`import.meta.env.DEV`), the production bundle does not
  contain it. Its sample content is fixed English text: it is a developer
  tool, not product UI.

### Consequences

- Good: no new runtime dependency; the CSP is unchanged; fonts and icons are
  reviewable files with their licences.
- Good: new areas get tables, confirmations, KPIs and timelines that already
  meet AA and are tested.
- Good: feature areas add pages without touching `App.tsx`.
- Bad: we maintain components ourselves; the tests and the style guide are the
  safeguard.
- Neutral: the session answer of the gateway has no tenant name yet; the top
  bar shows a tenant only when `GET /gw/v1/session` returns `tenant` (a string
  or `{ display_name }`).
- Neutral: CSS does not set the pointer shape; controls use the platform
  default pointer.

### Confirmation

`test/contrast.test.ts` (token contrast and dark-block parity),
`test/ui/*.test.tsx` (behaviour and axe per component, shell, style guide in
both themes), `test/navigation.test.ts` (role filtering and route
availability), and the console lint (`jsx-a11y` strict).
