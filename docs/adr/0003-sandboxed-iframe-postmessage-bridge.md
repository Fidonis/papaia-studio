---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Sandboxed iframe on a separate origin with a postMessage bridge

## Context and problem statement

App code is untrusted (spec principle 1). It runs in the user's browser next to the console, which
holds the user's session. How do we run arbitrary HTML/JavaScript bundles so that they cannot read
the session, cannot exfiltrate data over the network, cannot impersonate the platform UI, and still
offer a rich runtime ([spec §3](../architecture/spec.md))?

## Decision drivers

- No network access from app code; all data flows through the gateway where policy is enforced.
- No access to cookies, storage or the console DOM.
- The platform's frame bar (app name, owner, review status, data access) must not be overlayable.
- Works in all current browsers (Chromium, Firefox, WebKit, mobile) without plugins.
- Deep links into apps must work from mail, chat and bookmarks.

## Considered options

1. `<iframe sandbox>` without `allow-same-origin`, bundles served from a separate registrable
   domain with a strict CSP (`connect-src 'none'`), talking to the shell over a `MessageChannel`
2. Server-side rendering of apps inside the platform origin
3. Web Workers or a JavaScript sandbox (for example a realm or interpreter) inside the console origin
4. Separate subdomain per app with normal (non-sandboxed) iframes

## Decision outcome

Chosen option: **1.**

- The iframe uses `sandbox="allow-scripts allow-forms allow-modals allow-popups"` (amended by
  ADR-0010: without `allow-popups`; see also ADR-0025). Omitting
  `allow-same-origin` gives the document an opaque origin: no cookies, no localStorage, no
  IndexedDB, no service workers. Persistent state goes through `studio.store`.
- The app-host serves immutable bundles under a content-addressed path on a separate registrable
  domain with `Content-Security-Policy: default-src 'none'; script-src 'self'; ... connect-src 'none';
  form-action 'none'; frame-ancestors <shell-origin>; worker-src 'none'; base-uri 'none'`, a
  restrictive `Permissions-Policy`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
  Operators may adapt the CSP template, but `connect-src` stays `'none'`.
- Only the shell bridge talks to the gateway. It accepts messages only when
  `event.source === iframe.contentWindow`, switches to a dedicated `MessageChannel` port after a
  handshake, and attaches `app_id` and version from its own state, never from the message.
- Downloads, clipboard and printing go through SDK calls so that they are policy-checked egress.

### Consequences

- Good, because the browser enforces isolation; app code needs no review to be contained.
- Good, because every data access is a gateway RPC and therefore logged and policy-checked.
- Good, because apps remain ordinary static web bundles that any front-end tool can produce.
- Bad, because operators must provide a second registrable domain and TLS certificate.
- Bad, because some browser features (storage, workers, direct fetch) are unavailable to apps by
  design; the SDK must offer replacements.
- Neutral, because sandbox behaviour differs slightly between engines; this is covered by the
  cross-browser end-to-end suite.

### Confirmation

`tests/e2e/sandbox.spec.ts` verifies on Chromium, Firefox, WebKit and a mobile viewport that apps
cannot reach the network, cookies, storage or the parent DOM, and that forged bridge messages are
rejected. App-host tests assert the exact response headers.

## Pros and cons of the options

### Server-side rendering inside the platform origin

- Good, because no second domain is needed.
- Bad, because untrusted code would run on the server or in the platform origin, the largest
  possible blast radius.

### Workers or a JavaScript sandbox in the console origin

- Good, because no iframe is needed.
- Bad, because isolation depends on the correctness of the sandbox implementation rather than on
  the browser's origin model, and DOM rendering for apps becomes complicated.

### Subdomain per app without sandbox

- Good, because apps get a full browser environment.
- Bad, because apps could use the network and storage freely, defeating gateway enforcement, and
  wildcard certificates and cookie scoping become error-prone.
