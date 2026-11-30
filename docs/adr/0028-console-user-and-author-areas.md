---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: ADR-0020, ADR-0021, ADR-0024, ADR-0025, ADR-0026
---

# Console areas for people who use, build and review apps

## Context and problem statement

The console shipped first versions of the catalog, "my apps", the runner frame, the builder, the
review queue and the qualification page. Several functions were missing: managing an app after
creation (versions, sharing, ownership, reports, lifecycle), starting from a template, inline
checks and the capability diff while building, applying the builder assistant's proposals,
confirming device sign-ins for the CLI, a risk view for reviewers and plain-language
explanations of refusals.

Some requested functions have no server route, and some would weaken the platform's main
promise if built naively: no data may leave through an app, and nobody may learn about apps
or data they cannot see.

## Decision

### No information about invisible apps

- The catalog lists only what `GET /apps/catalog` returns for the caller. It offers no
  "request access" for apps the caller cannot see, because listing them would reveal that they
  exist (spec §5.3).
- Access to *data inside an app* is requested from the runner's information panel. The panel
  lists the app's data access per item, including denied items without their labels (the server
  withholds them). The request is a problem report with category `access` to the app's
  accountable person. Rights are still changed only by the responsible function in the source
  system, never by the app.
- The launch failure screen lists all possible reasons together (wrong link, not shared, not
  released, archived) and never says which one applies.

### Sharing, ownership and usage

- Reach lives in the manifest (`spec.visibility`). The console explains the levels and links to
  the builder with `papaia-studio.yaml` open. A change of reach is therefore a commit that the
  platform re-classifies and reviews. The console has no separate share switch that could
  bypass review.
- Ownership is transferred by subject identifier (`PUT /apps/{id}/owners`), because people
  without an admin role have no user directory. The page shows the caller's own identifier so
  that two people can hand over without a directory. The transfer needs the app's short name
  typed into the confirmation dialog.
- Usage is shown per app only: last use, and allowed or denied calls per data sink from
  `GET /apps/{id}/data-flows`. There are no per-person figures (works-council commitment
  WC-08). Flow warnings (`kind:target:code`) are shown as sentences.

### Builder

- **Prompt.** The assistant chat sends the conversation and one `Open file: <path>` hint. The
  gateway builds the prompt, drops client `system` messages and reads the draft itself, so
  file contents never travel from the browser to the model. The former client-side system
  prompt module is removed.
- **Proposals.** A proposal is shown with its changes, check findings, dropped paths and denied
  scopes. It can be applied only through its sealed token (`POST /gw/v1/builder/proposals:apply`),
  and only while the editor has no unsaved changes. A proposal with any denied scope has no
  apply action.
- **Checks while building.** Check results and the capability diff come from the server's
  publish preview, the same pipeline a review request runs. Findings link to file and line.
- **Request review.** This is a four-step flow: checks, what changes, data sheet, send. If the
  preset requires purpose or retention and the manifest lacks them, the answers are written
  into `papaia-studio.yaml`. The write uses a line-preserving edit of the top-level `metadata`
  block, with JSON-quoted scalars so input cannot inject YAML. It is committed by the author,
  and the release pins that new commit. This closes the gap that ADR-0026 left open (answers
  travelling beside the release instead of inside it). If the manifest cannot be edited
  safely, the person is asked to edit it by hand; it is never rewritten blindly.
- **Templates.** The six starter templates from `templates/` are bundled as lazy chunks (one per
  template, loaded only when chosen). The console image therefore copies `templates/` before
  the build. The new app's manifest is adapted with the same metadata editor; a template whose
  manifest cannot be adapted is refused rather than created under the template's slug.

### Reviews

- Both approving and rejecting need a written reason of at least 10 characters. A rejection
  tells the requester what to change. An approval records why purpose, data access and display
  were found acceptable. Both go into the governance trail via the existing `comment` and
  `reason` fields.
- The detail page shows the stored risk assessment (`release.risk`: triggers, SLA,
  works-council route, audience), parsed defensively; unknown fields are skipped, not guessed.
  It also shows a separation-of-duties notice and a step-up note. Enforcement stays on the
  server.
- Queue filters (tier, kind, deadline, search) narrow the loaded pages in the browser and are
  kept in the URL. They can never widen what the server returned.

### CLI sign-in

The console collects the user code, normalises it exactly like the gateway does, and asks the
person to confirm that they started the sign-in themselves. It then hands over with a
top-level navigation to the gateway's script-free confirmation page, which shows client,
channel and code with "Deny" first. The console never approves a code itself, so a page cannot
trick it into approving one in the background. Active sign-ins are listed and can be revoked.

### Explanations

`/help/why` explains every reason code a person can meet, in plain language. `reasonOf()` maps
policy codes, gateway message keys and problem codes, including aliases, to one entry. Lookups
use own properties only, so `__proto__` and similar never resolve to object internals. Unknown
codes fall back to a generic entry. Errors, the runner panel and the kill notice link there.

### Strings

The new strings live in `src/i18n/user.de.ts` and `user.en.ts` (namespaces `browse`, `manage`,
`frameUi`, `studio`, `submit`, `desk`, `learn`, `whyNot`, `device`, `gallery`) and are spread
into the main catalogs. This lets the areas grow without conflicts in the shared catalog files;
the parity test covers them like any other key.

## Consequences

- Good: every user-facing function maps to an existing, enforced server route; there is no
  console-only control that the server would not enforce.
- Good: purpose and retention become part of the reviewed release.
- Neutral: transferring ownership requires knowing the other person's subject identifier.

## Deferred

- **App rating** in the catalog: there is no server route. Ratings would also need a decision
  on whether they count as behaviour data under the works-council agreement.
- **Access requests as a workflow** with status and approver routing: today they are problem
  reports to the app owner. A dedicated route would let them reach the data owner directly.
- **Per-app usage over time** (trends): the server keeps only aggregated counters per sink.
- **Playwright tests** for these screens: the end-to-end harness serves a bridge test shell,
  not the console, so these areas are covered by Vitest and axe tests through the real route
  table instead.
