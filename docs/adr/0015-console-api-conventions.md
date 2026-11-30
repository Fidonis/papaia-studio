---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3 (deep links), §8 (control-plane API); ADR-0003
informed: control-plane, gateway, SDK and console maintainers
---

# Console API conventions: page tokens and the initial inner path

## Context and problem statement

The console is the first client of the control-plane API and was written before
an OpenAPI document existed. Two points of the specification needed a concrete
shape:

1. Spec §8 asks for opaque, server-issued pagination. The usual parameter name
   collides with the repository's word list for public files, and the
   specification does not fix a name.
2. Spec §3 defines deep links as `https://<shell>/a/<app-slug>[/<inner-path>]#<inner-state>`.
   The SDK lets an app *update* the inner path (`ui.navigate`) and receive
   history events, but defines no way for an app to learn the inner path it was
   opened with.

## Decision drivers

- Stable, self-explanatory wire names that need no exception list.
- The bundle URL must stay content-addressed and cacheable: one URL per release.
- No new protocol message in the bridge for something the browser already offers.

## Considered options

For pagination: (a) `page_token` in the request and `next_page_token` in the
response, as in widely used public APIs; (b) numeric `offset`/`limit`.

For the initial inner path: (a) put it into the iframe URL fragment;
(b) add an `innerPath` field to the bridge `welcome` message; (c) put it into
the iframe URL path or query.

## Decision outcome

Proposed: pagination option **(a)** and inner path option **(a)**.

- List endpoints accept `page_token` and return `{ "items": [...], "next_page_token": string | null }`.
  Tokens are opaque; `offset` (b) is unstable under concurrent inserts.
- The runner validates the inner path with the SDK's `isInnerPath`, drops `..`
  segments, and appends it as the fragment of the bundle URL
  (`https://<usercontent>/a/<tenant>/<digest>/index.html#/orders/17?tab=2`).
  The fragment is never sent to the app-host, so the bundle stays one cacheable
  URL per release and the inner path never appears in server logs. An app reads
  `location.hash` once at start; afterwards `ui.navigate` and the `navigate`
  event keep shell and app in sync. Option (b) would need a protocol change;
  option (c) breaks content addressing.

### Consequences

- Good: no protocol change; immutable caching of bundles keeps working.
- Neutral: templates and the SDK documentation must show reading `location.hash`
  at start (a helper in the SDK client is a small follow-up).
- Bad: the control plane must use these names; the generated OpenAPI document
  becomes the contract once it exists, and the console's hand-written types in
  `apps/console/src/api/types.ts` are then generated from it.
