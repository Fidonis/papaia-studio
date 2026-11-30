---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §7; ADR-0003, ADR-0010, ADR-0012, ADR-0014; threat model A31
---

# Browser exfiltration defences: platform prelude, full header set and a bound bridge

## Context and problem statement

Spec principle 2 says apps cannot perform network requests at all; the only way out of an app
frame is the `postMessage` bridge to the shell. The sandbox and the CSP of spec §3 close most
channels, but not all of them:

- **WebRTC** gathers ICE candidates and sends STUN/TURN packets to any server named in
  `iceServers`. No CSP directive governs this in any shipping engine.
- **Fresh realms.** A same-origin `about:blank` iframe (created by script or by static markup)
  hands app code a new copy of every constructor. CSP `frame-src 'none'` stops the frame's
  *navigation*, not the realm.
- **Frame self-navigation.** App code can set `location` to an attacker URL or to an app-host URL
  with data in the path or query. The shell's `frame-src` must name exactly the app-host origin,
  and the app-host must neither serve nor log such requests.
- **Popups, downloads, top navigation** (closed by ADR-0010 and the sandbox flags).
- **Bridge confusion.** A bridge that accepts any hello from the frame lets a document the app
  navigated to (another bundle) obtain a channel under the original app's identity.

We need one decision that makes "no channel except the bridge" hold in Chromium, Firefox and
WebKit, and that is proven by tests rather than argued.

## Decision drivers

- No data leaves an app frame except through the bridge; every attempt is visible to operators.
- Defence in depth: the static check pipeline warns authors early, the browser enforces, the
  platform notices.
- No change for honest apps beyond what ADR-0010 already requires.
- Measurable: a cross-browser suite with real listeners must show zero hits.

## Considered options

1. CSP and sandbox only; document WebRTC and realms as residual risks
2. CSP, sandbox and full isolation headers, plus a **platform prelude** that the app-host inserts
   as the first script of every app document, plus a bridge bound to the prelude's handshake
3. Serve apps from a service-worker-controlled origin that rewrites all code

## Decision outcome

Chosen option: **2**. Option 1 leaves a working channel (WebRTC) open. Option 3 is not
possible with an opaque-origin sandbox (no service workers) and adds a large rewriting component.

### What the platform does

**App-host response headers** (every bundle file):

- CSP `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'
  data: blob:; font-src 'self' data:; media-src 'self' data: blob:; connect-src 'none';
  form-action 'none'; frame-src 'none'; child-src 'none'; worker-src 'none'; object-src 'none';
  manifest-src 'none'; base-uri 'none'; require-trusted-types-for 'script'; trusted-types 'none';
  frame-ancestors <shell>`, and for HTML documents additionally `sandbox allow-scripts
  allow-forms allow-modals`. Tenant templates cannot loosen the directives in `FORCED_NONE`.
- `Permissions-Policy` denying 48 features (camera, microphone, clipboard, display capture,
  payment, attribution reporting, deferred fetch, topics and more).
- `Cross-Origin-Embedder-Policy: require-corp`, `Cross-Origin-Opener-Policy: same-origin`,
  `Cross-Origin-Resource-Policy: cross-origin`,
  `X-DNS-Prefetch-Control: off`, `X-Permitted-Cross-Domain-Policies: none`,
  `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, and
  `Access-Control-Allow-Origin: *` (ADR-0014).
- HTML documents are refused (404) when requested with a query string, when not loaded as an
  iframe (`Sec-Fetch-Dest`), or when they contain frame-like markup. The app-host logs no paths
  and no queries; the edge proxy drops the request URI from the user-content access log.

**Platform prelude** (`papaia_studio_core/checks/prelude.js`, served at
`/_ty/prelude-<sha256[:24]>.js` with immutable caching, inserted directly after the doctype):

- pins non-writable, non-configurable throwing stubs over `fetch`, `XMLHttpRequest`, WebSocket,
  EventSource, WebTransport, all `RTC*` constructors, workers, `BroadcastChannel`,
  `PresentationRequest`, `PaymentRequest`, `Notification`, `open` and `print`; stubs
  `navigator.sendBeacon`, `share`, `registerProtocolHandler` and hides `serviceWorker`,
  `mediaDevices` and `clipboard`;
- refuses frame-like elements on every DOM insertion path and HTML sink (scanning markup with an
  inert template parse) and hides `contentWindow`/`contentDocument`;
- captures the built-ins it relies on before app code runs, so app code cannot tamper with the
  checks;
- reports every refusal, every CSP violation (directive only, never the URL) and the unload of
  the document (`navigation`) to the shell, with the frame nonce and only to the shell origin;
- performs the bridge handshake itself (see below) and hands the channel to the SDK through
  `papaiaStudioPlatform.takeConnection()`.

**Trusted Types** (`require-trusted-types-for 'script'; trusted-types 'none'`) make every HTML
sink (`innerHTML`, `insertAdjacentHTML`, `DOMParser`, `document.write`) throw in engines that
support them; the prelude covers the others. Templates use DOM APIs only.

**Shell and bridge:**

- iframe `sandbox="allow-scripts allow-forms allow-modals"`, an explicit `'none'` for every
  powerful feature in `allow` (stricter than an empty attribute), `referrerpolicy="no-referrer"`,
  and `name="ty:<nonce>"` with a fresh 24-byte nonce per frame document.
- Shell CSP: `frame-src` and `child-src` name exactly the app-host origin.
- The bridge accepts a hello only when it carries the frame nonce and, for released bundles,
  `bundle` equal to `<tenant>/<digest>` of the framed bundle. Mismatching hellos are reported and
  do not consume the single handshake. App code navigating the frame to another bundle cannot get
  a channel under the original identity.
- Request ids are never reused (replay window 4096), requests are rate limited per frame (token
  bucket, 20/s, burst 60), on top of the existing size and concurrency limits.
- Prelude reports are accepted only from the frame, with the nonce, for the closed vocabulary
  `BLOCKED_APIS`, at most 64 per frame.
- Self-navigation is noticed from the prelude's `navigation` report (accepted even when the
  unloading document no longer names a source, if it carries the nonce) or from a second document
  load after the handshake; the bridge reports `frame_navigation` once and closes the channel for
  good. Engines that cancel a navigation forbidden by the shell's `frame-src` without unloading
  the app (Firefox, WebKit) raise a CSP violation in the shell instead; the runner reports it as
  `frame_navigation` too, and the frame keeps showing the app.

**Why `allow-forms` and `allow-modals` stay.** Without `allow-forms`, browsers do not fire
`submit` events, which breaks every form-based app; `form-action 'none'` stops every actual
submission, and the suite tests it. `allow-modals` keeps `confirm()` for destructive actions
(templates use it); the frame bar attributes dialogs to the app. `print()` is disabled by the
prelude.

**Check pipeline.** Network APIs, `window.open`, realm access (`contentWindow`, `frames[...]`,
`new Worker`, `document.write`, `setHTMLUnsafe`, frame elements), computed global access, frame
navigation (`location` assignment other than the fragment, `top.location`, `httpEquiv`) and
embedded frames in HTML are `block` findings; obfuscation patterns and `print()` are `warn`.

### Consequences

- Good, because every known channel is closed by at least two layers, and the suite proves it
  with real listeners in three engines.
- Good, because operators see attempts as security events (`blocked_api`, `frame_navigation`,
  `handshake_mismatch`, `link_blocked`, `request_rate`, `replayed_id`) without payload.
- Bad, because the app-host now depends on `papaia-studio-core` (prelude and its vocabulary) and
  modifies HTML documents (ETag computed over the served bytes).
- Bad, because COEP `require-corp` means apps cannot embed cross-origin resources even if a
  tenant template allowed them, unless those send CORP; this is intended.
- Neutral, because channels that need the user (copying shown text, photographing the screen,
  the `ui.copy` method, browser extensions in the shell) remain residual risks, documented in
  [data-exfiltration.md](../security/data-exfiltration.md).

### Confirmation

- `tests/e2e/exfil/`: malicious fixture apps served by the real app-host against attacker HTTP,
  TCP and UDP listeners on Chromium, Firefox and WebKit; every test asserts zero hits and a
  security event.
- `packages/core/tests/test_exfil_fixtures.py`: the check pipeline blocks every hostile fixture.
- Unit tests: `services/app-host/tests`, `packages/core/tests/test_checks_runtime.py`,
  `packages/sdk/test/exfil.test.ts`, console `bridgeWiring.test.tsx`, gateway
  `test_shell_endpoints.py`.

## More information

- [Data exfiltration channels](../security/data-exfiltration.md): channel, control, test,
  residual risk.
- ADR-0010 (external links through `ui.openLink`), now implemented.
- Deferred: delivering the tenant link policy with the launch answer (`AppLaunch.link_policy`) is
  a control-plane change; until it ships, the console refuses every external link. Treating links
  as an information-flow sink with labels (ADR-0020) is a follow-up.
