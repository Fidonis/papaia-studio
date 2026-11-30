---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: ADR-0015, ADR-0018, ADR-0021, ADR-0023, ADR-0025
---

# Generated console API types, one query policy and coded errors

## Context and problem statement

The console kept hand-written copies of the control plane's response shapes. ADR-0018 listed the
result as an open gap: routes matched, but the shapes did not (`AppSummary` against `AppOut`,
reviews with fields the server never sent), so screens could render wrong data without a
failing test. Caching was decided per screen with ad-hoc query keys, so a write could miss a
screen that showed the same data, and cached answers outlived the session. Errors were shown
from status codes alone, and the gateway's policy denials (some arrive with HTTP 200 and an
error envelope) were not recognised as errors.

Several screens also needed facts the server did not provide. Without them the console either
guessed or showed a control that the server would refuse:

- which app a review is about;
- whether the caller triggered a kill switch or proposed a policy (four eyes);
- the typed changes and findings of a reviewed release;
- the tenant's link policy at launch;
- catalogue cards with owner and department.

## Decision

**Generated types.** `apps/console/scripts/generate-api-types.mjs` renders
`src/api/generated/control-plane.ts` from `services/control-plane/openapi.json` with
openapi-typescript 7.13.0 (pinned exactly, `immutable`, `defaultNonNullable: false`). The file
is committed. Two checks fail on drift: `npm run api:check` in CI and the contract test.
`src/api/types.ts` contains only aliases of the generated schemas plus narrowing helpers
(`asDataClass`, `asRiskTier`, `slaStateOf`, `severityCounts`). Gateway answers, which have no
OpenAPI document, are typed by hand in `src/api/gateway.ts`. `contract.test.ts` checks them
against the gateway route sources.

**Typed calls.** `ControlPlane.call(method, "/api/v1/...", {path, query, body})` checks the
path, its parameters, the body and the response against the generated `paths`. `fillPath`
percent-encodes every value and throws on a missing one. An identifier therefore cannot add
segments or a `:action` suffix. `KNOWN_GAPS` in the contract test is empty, and a coverage test
fails when a public `/api/v1` route has no console caller and is not listed as server-only.

**One query policy.** `src/api/queries.ts` keys every read as `[endpointName, ...args]` and
gives it a stale time. Decision-relevant state (reviews, kill switches, security events,
subject requests) has a stale time of 0. Each write names the reads it can make stale. When the
session ends, sign-out or expiry calls `clearSessionData`, so the next person on a shared device
cannot see the previous person's data from memory. Refusals (4xx) are never retried.

**Coded errors.** `parseProblem` accepts problem+json and the gateway envelope
`{ok:false,error:{...}}`, and an envelope with HTTP 200 becomes an `ApiError`. It applies these
limits:

- Reason codes must match `^[a-z][a-z0-9_.]{0,79}$`, and at most 16 are kept.
- `step_up_url` is kept only if it is a same-origin path.

A `step_up_required` 401 does not end the session.

`describeError` picks the text in this order:

1. step-up;
2. core `message_key`;
3. console `errors.codes.*`;
4. core text for a reason code;
5. status.

Server `detail` text is never shown. The error view adds a step-up button and the decision id
for problem reports.

**Server additions (minimal, tested).**

- `GET /api/v1/apps/catalog`: catalogue cards with filters and its own (name, id) page token.
- `LaunchOut.link_policy`, taken from the tenant settings `link_allow_hosts` (at most 200 host
  patterns) and `link_allow_unlisted` (default false). The shell applies it fail-closed
  (ADR-0025).
- `ReviewOut` gains `app_name`, `app_slug`, `claimed_by_me` and `decisions` (role, outcome and
  time only, never the deciding person).
- `ReviewDiffOut` now has typed `changes`/`findings` plus `blocked` and `counts`.
- `KillSwitchOut.is_own` and `PolicyOut.is_own`. The console disables "confirm"/"approve" for
  the caller's own items; the server still enforces four eyes.

## Consequences

- Good: a server schema change is a reviewable diff of the generated file and fails
  type-checking at every affected call site and test fixture.
- Good: no screen can show cached data of a previous session, and no server text reaches the UI.
- Good: review, kill-switch and policy screens show only the decisions the caller may take.
  Identities of other deciders are not exposed.
- Bad: the generated file is large (about 9,000 lines). It is excluded from lint by its header.
- Neutral: several fields stay `string` because the server types them so (tiers in `AppOut`,
  review status). The console narrows them with helpers and falls back to the raw value for
  labels.

### Deferred

- The publish dialog collects purpose and retention, but `ReleaseCreate` does not accept them:
  they come from the manifest. Either the server takes them or the dialog edits the manifest.
- `GET /apps/facets` lists data-source names to every catalogue reader. Whether that leaks
  connector metadata to people without access needs a decision (filter by `required_groups`).
- The review screen has no data sheet: `ReviewDiffOut` does not carry one yet.
- Binary draft files arrive with `content: null`; the editor shows them as empty.
- The inventory has no "legacy access method" flag (connectors with `legacy_passthrough`); the
  server's inventory rows do not carry it.
