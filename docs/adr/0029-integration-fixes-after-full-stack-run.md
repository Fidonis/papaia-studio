---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: ADR-0012, ADR-0013, ADR-0017, ADR-0018, ADR-0022, ADR-0025
---

# Integration fixes after the first full-stack run

## Context and problem statement

Every component had green unit and contract tests, but nothing had driven the
whole Compose stack through a browser: sign-in for several roles, building an
app, the four-eyes release, the runner with labelled data, kill switches and
the CLI device login. The first such run (`tests/e2e/full-stack/`,
`tests/smoke/smoke_flows.py`) found defects that no component test could see,
because each one sat between two components or between a component and the
deployment.

## Decision drivers

- A kill switch must be visible as a kill switch to the people who used the
  app, and must never tell a stranger that a hidden app exists.
- The CLI is a first-class client for configuration-as-code, but it may not
  gain a right the console's step-up protects.
- Development data must survive a re-import of the development realm, so test
  runs and demos are repeatable.
- Every fix is pinned by a test at the level where it broke.

## Decision outcome

1. **Killed releases answer `423 killed`.** `GET /internal/v1/releases/resolve`
   resolves a killed app for people who can see it and answers
   `423 {"code": "killed"}`; others still get `404`. The gateway maps this to
   reason code `killed` (`ReleaseKilledError`) and does not cache it, so the
   runner shows the paused state instead of "not found", and the app stops
   within the polling interval (the suite asserts 2 s).
2. **The app host may read the kill-list version.** Its internal credential
   opens `/internal/v1/killswitch/version` in addition to the kill list; the
   counter discloses nothing. Without it the app host never became healthy.
3. **CLI channel allowlist for configuration-as-code.** The device-flow
   channel may call `PUT /connectors/{id}/tools`, `POST /policies`,
   `GET|PUT /config/...` and `GET /config-changes`. Approving configuration
   changes, subject-request exports and erasures and applying a settings
   preset require step-up (a fresh browser session), so they stay out of the
   CLI. The CLI contract test now scans all gateway routers, and its gap lists
   are empty.
4. **Device confirmation page uses `Referrer-Policy: same-origin`.** With
   `no-referrer`, browsers send `Origin: null` on the form post and the CSRF
   check refused every confirmation. `same-origin` keeps the referrer off
   third-party requests and lets the origin check work.
5. **OAuth metadata and builder MCP paths in the proxies.**
   `/.well-known/oauth-authorization-server` is routed to the gateway in
   Compose (Caddy), Helm (ingress) and the papAIa add-on (nginx). The builder
   MCP server is reached only at `/builder/mcp`; the former `/builder/*` prefix
   took the console's `/builder/:appId` route away.
6. **Development realm: stable user ids, data owner at Q4.** Each synthetic
   user has a fixed `id` (UUIDv5 of the username), so a re-import keeps the
   subject and the user's apps. `data-owner` holds Q4 because approving needs
   Q4 (ADR-0017). `deploy/tests/test_dev_realm.py` checks both.
7. **Console image ships `theme-init.js`.** Its absence caused a 404 and a
   flash of the wrong colour scheme.
8. **Accessible names start with the visible label** (WCAG 2.5.3) for the
   quiz buttons on the qualification page; found by the axe run.
9. **Full-stack checks.** `tests/smoke/smoke.sh` runs `smoke_flows.py`
   (device flow, role-gated admin routes, runner and information-flow
   denials). Playwright gains `full-stack-chromium|firefox|webkit` projects
   for the release flow, RBAC and labelled storage, kill switch and CLI login,
   an axe audit of every console route in light and dark, and the
   documentation screenshots. The demo tool pins live in a fixture that a
   demo-connector test keeps identical to the published tools.

### Consequences

- Good: the stack is exercised as a person uses it; a regression in any of the
  seams above fails a named test.
- Good: people who used a killed app see why it stopped; strangers learn
  nothing.
- Bad: the full-stack suite needs a running stack and the development realm's
  login form; the development realm locks an account after ten failed logins,
  so the suite is limited to three workers.

### Still open

- The exfiltration suite (`tests/e2e/exfil/`) runs against the real app host
  with its own minimal shell, not against the Compose stack's console and
  gateway. A Compose-backed variant needs a test-only way to load hostile
  bundles into the app host without the review flow.
- The CLI device-login test runs in Chromium only; the CLI side is the same
  in every engine.
- Firefox's content process crashes when axe runs in several documents of
  one browser context in a row; the a11y suite uses a fresh context per route.
