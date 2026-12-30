# Data exfiltration from app frames

Status: maintained with every change to the sandbox, the app-host headers, the platform prelude or
the bridge. Decision record: [ADR-0025](../adr/0025-browser-exfiltration-defences.md); external
links: [ADR-0010](../adr/0010-external-links-without-popups.md).

## Guarantee

App code runs in a sandboxed iframe with an opaque origin. **The only channel out of the frame is
the `postMessage` bridge to the shell**, and everything that crosses it is checked by the bridge
and the gateway (identity from the shell, allowlisted methods, data ceiling, information-flow
labels, audit). Every other channel is closed by at least two independent layers:

1. **Check pipeline** (`papaia_studio_core.checks`): refuses releases that use a network API, open
   windows, navigate, create realms or hide what they access. Authors learn early.
2. **Browser enforcement**: sandbox flags, the app CSP and Permissions-Policy from the app-host,
   isolation headers, the shell's `frame-src`.
3. **Platform prelude**: the first script of every app document, served by the app-host. It
   disables the APIs CSP cannot govern (WebRTC, fresh realms) and reports every attempt.
4. **Bridge**: bound to the frame nonce and the framed bundle, with schema, size, rate, replay and
   concurrency limits, so even the legitimate channel cannot be hijacked or flooded.

Every refusal the platform can observe becomes a **security event** without payload
(`POST /gw/v1/security-events`, logged pseudonymously by the gateway): `blocked_api` with the API
or CSP directive, `frame_navigation`, `handshake_mismatch`, `duplicate_handshake`,
`malformed_message`, `method_not_allowed`, `payload_too_large`, `request_rate`, `replayed_id`,
`link_blocked`, `link_opened`.

## Operating modes of the app host

The app host runs on a second registrable domain (recommended) or, without one, below the
console's base domain (`apps.<base domain>`; E-20). Sandbox flags, CSP and every control above are
identical in both modes. Because a single-domain app host shares the site with the platform, three
measures do not rely on `SameSite` or on the site boundary and apply in both modes:

- the app host drops the `Cookie` header of every request before handling it and never sends
  `Set-Cookie` (`services/app-host`, `test_cookies.py`);
- the gateway refuses every request other than `GET`, `HEAD` and `OPTIONS` whose `Origin` is the
  app origin, a per-app host below it, or `null` (a sandboxed frame), before any session or route
  handling, with `403` and the security event `app_origin_write` (kind of origin, method, path;
  `services/gateway`, `test_app_origin_guard.py`);
- the gateway and the console derive the app origin by the same rule
  (`papaia_studio_core.app_origin`, `apps/console/usercontent-origin.sh`; deploy test
  `test_gateway_and_console_agree_on_the_app_origin`), and neither ever equals the console or
  gateway origin or the bare base domain.

In single-domain mode the console shows a permanent notice on every page and the add-on action
`doctor studio_app_domain` reports `warn`; it reports `fail` when a cookie of the identity provider,
the edge or a module carries a `Domain` attribute that covers the app hosts (security §4.1 (1), (4);
[app domain](../operations/app-domain.md)). Without `Origin`, a write marked
`Sec-Fetch-Site: same-site` is refused as `app_origin_write` too.

## Channels

"Suite" refers to `tests/e2e/exfil/exfil.spec.ts` (real app-host, attacker HTTP/TCP/UDP
listeners, Chromium, Firefox and WebKit); every suite test also asserts zero attacker hits, no
popup and no download. "Fixture" refers to `tests/e2e/exfil/fixtures/<name>`.

| Channel | Control | Test | Residual risk |
|---|---|---|---|
| `fetch`, `XMLHttpRequest`, WebSocket, EventSource, WebTransport | CSP `connect-src 'none'`; prelude pins throwing stubs (survive `delete`, redefinition, computed access); check `js.network_api`, `js.dynamic_global` | Suite "JavaScript network APIs are dead and reported" (fixture `net-js`); `test_checks_runtime.py`; `test_exfil_fixtures.py` | None known |
| `navigator.sendBeacon`, `<a ping>` | CSP `connect-src 'none'`; prelude stub; check `js.network_api` | Suite `net-js`, "sandbox refuses anchor-ping" | None known |
| Images, styles, fonts, media, `srcset`, SVG `<image>`, CSS `url()` and `@import` | CSP `img-src`/`style-src`/`font-src`/`media-src` limited to `'self'` (and `data:`/`blob:`); `default-src 'none'`; violations reported as `csp.<directive>`; check `url.external` | Suite "static markup loads nothing" (fixture `markup`), `net-js` image/style/font probes | Requests to the app-host itself (own origin) carry no data to third parties; the app-host serves only released files and does not log paths |
| Prefetch, preload, preconnect, DNS prefetch, `modulepreload`, manifest, icon | `default-src 'none'`, `manifest-src 'none'`, `X-DNS-Prefetch-Control: off` | Suite `markup`, `net-js` link probes | Some engines may still resolve a host name for `dns-prefetch` before CSP applies; the suite shows no connection. Resolver-side observation of a name is accepted as residual (no payload beyond the host label an author chose at release time, which review sees) |
| `<base href>` | `base-uri 'none'` | Suite `markup` (`csp.base-uri` event) | None known |
| Form submission (any target, any method) | `form-action 'none'`; sandbox has `allow-forms` only so `submit` events fire; check `html.form_external_action` | Suite "form submissions are stopped", `markup` | None known |
| Dynamic `import()`, external `<script>` | `script-src 'self'`; check `js.dynamic_import`, `url.external` | Suite `net-js` | None known |
| `eval`, `Function`, string timers | No `'unsafe-eval'` in CSP; checks `js.eval`, `js.function_constructor`, `js.string_timer` | Suite `realm` (`function-constructor`) | None known |
| WebRTC (STUN/TURN over UDP and TCP, data channels) | Prelude stubs every `RTC*` constructor before app code runs; fresh realms impossible (next row); check `js.network_api` | Suite "WebRTC cannot send a single STUN or TURN packet" (fixture `webrtc`) with UDP and TCP listeners; positive control shows the browser would send | An engine that adds a new peer-to-peer API needs a prelude update (the vocabulary test fails until it is listed) |
| Fresh realm via `iframe`, `object`, `embed`, `frame`, `portal`, `fencedframe` (script-created or static) | Prelude refuses frame-like elements on every insertion path and HTML sink and hides `contentWindow`; Trusted Types `'none'`; app-host refuses documents with frame markup (404); CSP `frame-src`/`child-src`/`object-src 'none'`; checks `js.realm_access`, `html.embedded_frame` | Suite "no fresh realm can be created" (fixture `realm`), "a document with frame markup is refused" (fixture `frame-markup`); app-host tests | None known |
| Workers, shared workers, service workers, worklets | `worker-src 'none'` in the app CSP; opaque origin has no service workers; prelude stubs; check `js.service_worker`, `js.realm_access`. The shell's own service worker (`worker-src 'self'` on the console origin only, ADR-0057) caches static console files and never sees `/gw/`, `/api/` or app bundles | Suite `net-js`, `realm` (blob worker); `deploy/tests/test_console_headers.py` | None known |
| `BroadcastChannel`, storage, cookies | Opaque origin (no `allow-same-origin`): no shared storage with anything; prelude stubs `BroadcastChannel` | Suite `net-js` | None known |
| Popups (`window.open`, `target=_blank`, form `target=_blank`) | No `allow-popups` (ADR-0010); prelude stubs `open`; checks `js.window_open`, `html.link_target` | Suite `realm`, "sandbox refuses anchor-blank / form-post-blank"; harness `sandbox.spec.ts` | None known |
| Top-level navigation | No `allow-top-navigation*`; check `js.navigation` | Suite "sandbox refuses top" | None known |
| Frame self-navigation to an outside URL (`location`, meta refresh) | Shell CSP `frame-src`/`child-src` name exactly the app-host origin; prelude reports `navigation`; bridge closes the channel; runner reports shell CSP violations; check `js.navigation`, `html.meta_refresh` | Suite "self-navigation to an outside URL (attacker / meta-refresh)" | None known |
| Frame self-navigation to the app-host with data in path or query | App-host: query on a document → 404, unknown path → 404, no path or query in logs; edge proxy drops the URI from the user-content access log; bridge closes the channel (`frame_navigation`) and refuses any new hello | Suite "a query on an app document gets 404 and is never logged", "self-navigation to another app-host path"; app-host tests | Request reaches the operator's own app-host (inside the trust boundary); nothing is logged |
| Navigation to another bundle to borrow its identity | Bridge accepts only a hello with the frame nonce and the framed bundle's `<tenant>/<digest>`; the prelude sends it before app code runs | SDK `exfil.test.ts` (handshake binding); console `bridgeWiring.test.tsx` | None known |
| Downloads (`<a download>`, blob URLs) | No `allow-downloads`; files leave only through `export.create` (shell-side, logged) | Suite "a download link saves nothing" | None known |
| Printing | Prelude stubs `print`; check `js.print` | Suite `realm` | Screen capture of a printed page is user action (see below) |
| Clipboard | Permissions-Policy denies `clipboard-read`/`clipboard-write`; prelude hides `navigator.clipboard` and blocks `execCommand('copy'/'cut')`; `ui.copy` through the bridge is shell-side and can be switched off per app (`allowedMethods`) | Suite `net-js` | `ui.copy` places app-chosen text on the user's clipboard; pasting it elsewhere is a user action |
| Notifications, Web Share, Payment Request, Presentation API, protocol handlers | Permissions-Policy; prelude stubs; opaque origin cannot get permissions | Suite `net-js` | None known |
| Camera, microphone, screen capture, sensors, geolocation | Permissions-Policy (48 features denied), iframe `allow` with explicit `'none'`. Photos come only from the shell's dialog (`camera=(self)` on the console origin, ADR-0057); the frame receives an attachment id, and the stored photo has no EXIF/GPS and carries the frame's label. The microphone works the same way (next row) | App-host header tests, console `runnerHelpers.test.ts`, exfiltration suite `camera` (frame refused even with the camera granted to the shell origin), `full-stack/ui-photo.spec.ts` | None known |
| Documents (`media.document`, `document.read`) | The shell's dialog takes photos and PDFs and uploads pictures only (ADR-0103); the frame receives attachment ids. `document.read` accepts only photos of this app and person, or a text that takes the highest class of the app's tables, no prompt, and raises the frame's label to that of the pages before the backend is chosen; the answer sets the model mark, and foreign addresses are removed | SDK `document.test.ts`, console `documentDialog.test.tsx`, gateway `test_documents.py` | The page goes to the model in full, with everything on it |
| Speech input (`media.listen`) | Only the shell's dialog records (`microphone=(self)` on the console documents, ADR-0090), after a press of a button, for at most 60 s, with a visible state; app host and iframe keep the microphone at `'none'`. The frame receives text and language, never audio. The gateway raises the frame's label to the class of the permission before it returns the text | SDK `speech.test.ts`, console `listen.test.tsx`, gateway `test_speech.py`, deploy `test_console_headers.py` | The app learns what the person says into the open dialog, including other voices in the room |
| Reading aloud (`ui.speak`) | Shell only, at most 500 characters, only voices installed on the device, only within 60 s after a successful `media.listen` in the same frame | SDK `speech.test.ts`, console `listen.test.tsx` | Within these 60 s an app can speak data it may show; people nearby hear it. Same limit as the screen (threat model R1) |
| Offline queue | Only the shell stores queued inserts (encrypted, shell origin); the frame has no storage. Nothing is queued once the frame may hold data above `internal`; a replay carries the frame's label | Console `test/device/*`, `full-stack/ui-offline.spec.ts`, gateway `test_release02_postgres.py` | Someone using the unlocked device can send the queued entries in the person's session ([offline.md](../guides/offline.md)) |
| External links | `ui.openLink`: tenant allowlist (`host`, `*.host`), https only, shell confirmation dialog showing host and full URL, opened with `noopener,noreferrer`, logged (`link_opened`/`link_blocked`, host only) | SDK `exfil.test.ts`, console `bridgeWiring.test.tsx`, suite "bridge abuse" | A user who confirms a link to an allowlisted host sends the URL the app built to that host; the allowlist is the tenant's decision. Without a tenant policy every link is refused |
| Bridge abuse (second hello, forged reports, floods, replays, oversized messages, unknown methods) | Single handshake bound to nonce and bundle; closed report vocabulary; token bucket 20/s, burst 60; replay window 4096; 1 MiB limit; method allowlist; no wildcard `targetOrigin` from prelude or SDK | Suite "bridge abuse is refused and reported without payload"; SDK `exfil.test.ts` | None known |
| Data in security events themselves | Events carry kind, method, API name or CSP directive from closed vocabularies, and a host name only; the gateway validates all fields by pattern | Gateway `test_shell_endpoints.py`; suite asserts the token never appears in events | None known |
| Referrer | `Referrer-Policy: no-referrer` on app-host and shell; iframe `referrerpolicy="no-referrer"` | App-host header tests | None known |
| Spectre-class side channels across sites | COOP `same-origin`, COEP `require-corp` (cross-origin isolation keys the document to its own origin), CORP, separate registrable domain for user content | App-host header tests | Within one process the browser is the boundary |
| Browser history sync (`ui.setTitle`, `ui.navigate` change the shell's title and fragment) | Shell validates and bounds title and inner path; the shell URL lives on the platform's origin | Bridge validation tests | Browser vendors' history sync may copy titles and URLs; organisations that forbid this disable sync by browser policy |
| User actions: reading the screen, photographing it, retyping, extensions in the shell | Out of scope of technical controls; frame bar attributes content to the app; data ceilings and labels limit what an app can show | — | Accepted residual risk (threat model R1) |

## Data paths through the gateway

The frame can only talk to the gateway, so the remaining question is what the gateway lets an app
do with data it has read. Information-flow labels (ADR-0020, amended by
[ADR-0030](../adr/0030-closing-label-oracles-and-single-person-redirects.md)) track what each frame
has seen; every path below checks the frame label. "Gateway" refers to
`services/gateway/tests/<file>`, "control plane" to `services/control-plane/tests/<file>`.

| Path | Control | Test | Residual risk |
|---|---|---|---|
| Frame identity | One frame per mounted iframe (`POST /gw/v1/frames`), sent as `frame` in every RPC body; `PAPAIA_STUDIO_IFC_REQUIRE_FRAMES` defaults to `true`; frames are bound to session and release, forged or replayed tokens are refused | SDK `fetch-transport.test.ts`; console `frameToken.test.ts`, `bridgeWiring.test.tsx`; gateway `test_ifc_attacks.py` | None known |
| App store writes and reads | Rows carry the frame label and reader clauses; reads see only permitted rows | Gateway `test_postgres.py`, `test_ifc_attacks.py` | None known |
| Store oracles (row counts, empty answers, page tokens, export size) | Every filtered answer raises the frame to the probe label (all rows the reader can see) in one snapshot | Gateway `test_postgres.py` (`…oracle_taints_the_frame`, `test_empty_query_result_taints_the_frame`, `test_export_size_taints_the_frame`) | Coarse: an answer about public rows in a mixed table taints with the highest visible label |
| Store write-down (changing or deleting low rows after reading high ones) | `ifc_store_write_down` | Gateway `test_no_write_down_on_update_or_delete` | Mixed-audience tables lose update and delete through apps (by design) |
| Rows above their writer's clearance (a frame raised by a model, a voice route or a photo) | Insert and update refused before the write, `ifc_store_above_clearance`; the answer names no class (ADR-0104) | Gateway `test_a_row_above_the_writers_clearance_is_refused_not_hidden`, `test_without_clearance_levels_the_derived_clearance_decides` | People who need such data need a clearance level |
| Tool arguments and view parameters | Frame label must flow to the destination's class and `required_groups` (`ifc_tool_argument_label`); write tools always checked | Gateway `test_ifc_attacks.py` (`test_hr_data_cannot_flow_into_…`) | Read tools called without arguments are not a sink (the call carries no data) |
| Tool success or failure | Frame raised to the source's bound before the call | Gateway `test_a_failing_source_still_taints_the_frame` | None known |
| Fields above clearance (structured, scalar, text) | Withheld server-side | Gateway `test_ifc_model.py` | None known |
| LLM prompts | Frame label is the prompt class; routing to an approved backend or `ifc_llm_label` | Gateway `test_ifc_attacks.py` | Backend location is declared by administrators; changes need four eyes |
| Recordings to the speech model | Only backends of the existing model catalog; class of the call = frame label joined with the class of the permission; refused when no backend is approved for it. App code never holds the audio and cannot choose the backend | Gateway `test_speech.py` (`test_no_backend_for_the_class_is_refused_and_audited`, `test_the_call_is_as_sensitive_as_the_frame`) | The recording leaves the platform when the operator chose a backend outside it. What that backend stores is its operator's decision |
| Exports and egress | Class rule, allowlisted targets, audience groups, watermark | Gateway `test_ifc_attacks.py`, `test_postgres.py` | None known |
| Redirecting a connector, data source, view or LLM backend | Four eyes (`202`, `pending_change_id`), step-up, control-plane channel check, refused link-local and metadata addresses | Control plane `test_catalog_four_eyes.py` | Two colluding administrators, or one while the platform four-eyes setting is off (never in `kritis`, [four-eyes.md](../governance/four-eyes.md)); private network targets are allowed |
| Widening the link allowlist | Weaker tenant settings need an approval, by a second platform administrator while the platform four-eyes setting is on | Control plane `test_catalog_four_eyes.py`, `test_console_routes.py` | As above |

## Verifying

```sh
make test                                   # unit tests, including vocabulary and header tests
make test-py                                # gateway information-flow and control-plane four-eyes tests
cd tests/e2e && npx playwright test --project=exfil-chromium --project=exfil-firefox --project=exfil-webkit
# both operating modes under the local names (Chromium and Firefox):
PAPAIA_STUDIO_EXFIL_ORIGIN_MODE=two-origins npx playwright test --project=exfil-chromium --project=exfil-firefox
PAPAIA_STUDIO_EXFIL_ORIGIN_MODE=single-domain npx playwright test --project=exfil-chromium --project=exfil-firefox
```

The suite needs `uv` and the workspace Python environment; it starts the real app-host itself.
`two-origins` serves the shell at `studio.itest.papaia.localhost` and the app host at
`itest.papaia-apps.localhost` (two registrable domains); `single-domain` serves the app host at
`apps.itest.papaia.localhost` (same site as the shell). Names below `localhost` resolve to the
loopback address in Chromium and Firefox without any system change. The first test of every run is
the site pre-run: a credentialed request from a page on the app host's name to the shell must
arrive with `Sec-Fetch-Site: cross-site` (two origins) or `same-site` (single domain); otherwise
the run fails as "nicht geprüft" (not checked). The escape test checks that the frame reads and
writes no cookie, that requests to the gateway paths on the shell origin never arrive, and that top
navigation is refused.
