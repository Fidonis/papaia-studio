# @papaia-studio/e2e

Playwright suites for papaia Studio. Most of them need no running platform: a
small harness emulates the two browser origins with the exact headers of
spec §3 and drives the real SDK build.

| Spec | Proves | Runs against |
|---|---|---|
| `sandbox.spec.ts` | Inside the app iframe: fetch, XHR, WebSocket, image and beacon requests to external hosts and to the gateway are blocked by CSP; no cookies, web storage, IndexedDB, service workers or workers; no top navigation, no external form posts, no access to the parent DOM; foreign origins cannot frame an app; postMessage reaches the shell only through the handshake. A positive control shows the same probes succeed without the headers. | harness |
| `bridge.spec.ts` | Forged identity fields are dropped; foreign frames and non-opaque origins get no port; second hello and window-level requests are ignored; oversized, non-JSON and unknown-method requests never reach the gateway; more than 32 concurrent requests are rate limited. | harness |
| `kiosk-idle.spec.ts` | Kiosk idle timer (UI-02): taps and key presses inside the sandboxed frame reach the shell as a throttled, payload-free activity signal and keep a shell idle timer from expiring for two and a half idle periods; without input it expires; no security event, nothing upstream. | harness |
| `kill.spec.ts` | After a kill switch the app gets one `killed` event, calls fail with `KilledError`, the shell shows a plain-language notice, and a template locks its controls. | harness |
| `templates.spec.ts` | All six templates start without errors, work end to end, and have no axe-detectable WCAG 2.1 AA violations. | harness |
| `templates.unit.spec.ts` | Calculator expectation table, prompt sync, shared-copy drift, fixture validity. | Node only |
| `console/console-a11y.spec.ts` | The production console build with a fixed, synthetic API (`console/server.ts`): catalog, "My reports", "New app", qualification and "My data" have no serious or critical axe violations (WCAG 2.0 to 2.2 A and AA) in light and dark mode, reflow at 320 px without horizontal scrolling, and a failed submit focuses the error summary (ADR-0064). | the console build (`console-chromium`, `console-mobile-chromium`) |
| `console/states.spec.ts` | Empty catalog (also for a person who may not build) and task list (one sentence, at most one action), a catalog read that hangs (the slow sentence, then the message after 30 s), the failures of eight situations as the gateway reports them (three parts in order, the echoed correlation id, no status code or stack trace) and the page "not found or not permitted"; screenshots in light and dark mode at the project viewport, attached to the report. | the console build (`console-chromium`, `console-mobile-chromium`) |
| `phone/phone.spec.ts` | Apps on phones (ADR-0105), German and English: the production console in the frame the gateway renders (`phone/render.py`) with a sandboxed block app. The app fills the phone, the navigation is at the lower edge, tables are cards without sideways scrolling, fields do not zoom, targets reach 44 px, the way to the home screen, the photo dialog, and that a manifest reveals an app only to people who may open it; with axe. `PAPAIA_STUDIO_E2E_PHONE_SHOTS=<folder>` writes screenshots. | the console build and `uv` (`mobile-chromium`, `mobile-webkit`) |
| `phone/install.spec.ts` | The full Chromium judges two apps of one origin as installable, each as an app of its own, and gets no manifest without the session. | the same (`mobile-chromium`) |
| `console/document.spec.ts` | "Check a delivery note" (ADR-0103): the console with its production Content-Security-Policy, the real bridge, block runtime and PDF reader. A PDF of three pages, a photo with a scanned PDF, a PDF that is too long, saving, and a phone at 360 px. The answers of the platform are fixed and hold the true text of the test set; no model reads. `PAPAIA_STUDIO_E2E_DOCUMENT_SHOTS=<folder>` keeps pictures. | the console build (`console-chromium`, `console-mobile-chromium`, `console-firefox`, `console-mobile-webkit`) |
| `full-stack/full-stack.spec.ts` | Real sign-in for six roles; Q3 author builds an app from a template through the draft files API, runs checks and requests a tier-H release; the author, given the real review id, cannot approve it and the release stays pending; the data owner approves in the console (four eyes); a person who holds the reviewer role gets `separation_of_duties` on their own release; a Q1 author's team release is refused with `qualification_required` and creates nothing; a Q2 author publishes a private app without review; HR member reads the HR file, non-HR member gets `user_forbidden` with a decision id and no label of the refused resource; store rows written by the HR member are not readable by the non-HR member; a kill switch stops the app within 2 s; CLI device login, the CLI token reads but gets 403 for release, promote, approve and kill switch, and is revoked by `logout`; the trail export of the run verifies offline with the core verifier and names nobody. | the Compose stack (`PAPAIA_STUDIO_E2E_BASE_URL`) |
| `full-stack/user-story-share.spec.ts` | An author builds a dashboard with the CLI (`init` from the kpi-dashboard template, edit, `check`, device login, `push`, `request-review` with the server's tier); a bundle that calls `fetch()` is blocked locally, by `push` and by the server's checks with a plain-language message; the author cannot approve the own release, a reviewer approves it in the console; a colleague in the shared group signs in, finds the app in the catalog and sees the figures; a colleague outside the groups neither finds nor opens it. | the Compose stack |
| `full-stack/user-story-identity.spec.ts` | Two people with different groups open the same shared app; the identity probe sees each person as subject for `gateway_sts` (`act` = the app release, audience = that connector) and `token_exchange` (`azp` = the gateway client, never a service account), and returns each person's own rows; the app's permissions still limit the person; `service_view` is the only mode with a service identity and the data-flow register shows it; removal from the group in the IdP takes effect at the next sign-in and, with `PAPAIA_STUDIO_E2E_SLOW=1`, in a running session once its access token expires (about five minutes); the kill switch blocks running sessions within 2 s. | the Compose stack |
| `full-stack/a11y.spec.ts` | axe-core (WCAG 2.0/2.1/2.2 A and AA) on every console route and the runner (with a private app the spec publishes itself), light and dark; serious or critical violations fail. | the Compose stack |
| `full-stack/ui-*.spec.ts` | Console fixes of the third review round (`docs/security/review-2026-11.md`): upload dialog after fixes and without duplicate apps, deputy picker, "My data" labels, the changeable-claim warning (`ui-user`), kiosk, works-council feed and size-profile screens (`ui-kiosk`, `ui-workscouncil`, `ui-profile`). | the Compose stack |
| `full-stack/mail.spec.ts` | Outbound mail and webhooks (S12) and the works-council mail reminder (M8): an app mails a fixed target over STARTTLS with its own export attached; refusals after reading data above the target's class and for recipients outside the organisation's mail domains (configuration and send); an export of another app of the same session cannot be attached (RT-02); a workflow stub receives the envelope and verifies the gateway token; a works-council member who chose German gets the immediate mail for a new presentation once, with purpose, deadline, users only from k and a feed link, no personal data, and can opt out. Only with `PAPAIA_STUDIO_E2E_MAIL=1`; the digest part is Chromium only and must not run in parallel with `ui-workscouncil` and `release-02`. | the Compose stack with `make mail-test-up` |
| `full-stack/ui-dashboard.spec.ts` | Dashboard from blocks (ADR-0088): figures under one and two filters equal the count of the rows the connector returns to the same app; drill-down from the table of a chart by keyboard; refresh by button and every minute keeps the filter; a refresh without connection says so. | the Compose stack |
| `full-stack/ui-figures.spec.ts` | Figures over a whole table (ADR-0096, ADR-0097): the key figures, comparison, charts and list of 2,500 entries equal the values calculated from all entries; the next entry changes them at once; a value only the oldest entries have can be chosen; the platform's answer by month, its refusals, and pages of the newest entries while others save and delete; a colleague with `rows: own` gets figures of the own entries only. | the Compose stack |
| `full-stack/ui-start-source.spec.ts` | A dashboard asks for its data first (ADR-0098): nothing is created without a source, the first page names the fields of the function, the proposed currency applies after a click and shows the connector's sum in euros; a display over an own table becomes an app with a form; the question passes axe and reflows on a phone in both themes. | the Compose stack |
| `full-stack/ui-privacy-answer.spec.ts` | Requests about the own data (ADR-0100): the person reads why a correction was rejected, coordinators do not get the text back; an erasure by two coordinators removes the person's favourites and nobody else's; a display name finds nobody. | the Compose stack |
| `full-stack/ui-display.spec.ts` | Display app (ADR-0089): display view without the console's frame, arrow keys, pause, rotation (none under reduced motion), way out by keyboard, no new rights for the frame; no form element on any page, and every writing, sending, exporting, model and speech call made with the app's own frame is refused by the gateway; a version that asks for a writing tool or contains an export is blocked before release; figures are marked without a connection and gone after the end of the session. | the Compose stack |
| `full-stack/ui-voice.spec.ts` | Voice app by typed commands in every engine (ADR-0090): filter, count, screens, unknown command and value, `fill` puts text into the form and only the person saves. On a stack without a speech model: no microphone, and a recording is answered with "not set up". | the Compose stack |
| `full-stack/speech.spec.ts` | Voice input (ADR-0090) against a stand-in for the speech model: the recording of the shell's dialog becomes the text of the app's command line and runs its built-in help; a spoken command sets a filter, an unknown sentence changes nothing, dictated text waits in the field; closing the dialog or cancelling halfway sends nothing and releases the microphone; a recording in a wrong container, without CSRF token or for an app without the permission is refused. It shows the way through dialog, gateway, model catalog and app, not that speech is recognised. Only with `PAPAIA_STUDIO_E2E_SPEECH=1`; recording is Chromium only: with the browser's fake device on Linux, with a generated tone on macOS, where headless Chromium never opens that device. | the Compose stack with `make speech-test-up` |
| `full-stack/screenshots.spec.ts` | Documentation images of every console page, light/dark × desktop/mobile, into `docs/screenshots/`, and of the three kinds of block apps (`-g "app kinds"`, needs `make speech-test-up`) (only with `PAPAIA_STUDIO_E2E_SCREENSHOTS=1`, Chromium only). | the Compose stack |

Projects: `chromium`, `firefox`, `webkit`, `mobile-chromium` (Pixel 7),
`mobile-webkit` (iPhone 13), `unit`, `exfil-*`, `console-chromium`, `console-mobile-chromium`, `console-firefox` and `console-mobile-webkit` (documents only), and `full-stack-chromium`,
`full-stack-firefox`, `full-stack-webkit` when a base URL is set.

## Running

```sh
npm install
npx playwright install chromium firefox webkit   # once
npm run e2e -w @papaia-studio/e2e                      # builds the SDK, then runs everything
npm run e2e -w @papaia-studio/e2e -- --project=webkit sandbox
```

Against the Compose stack (profile `dev`, synthetic users only):

```sh
make compose-up
export PAPAIA_STUDIO_E2E_BASE_URL=https://papaia-studio.localhost
npx playwright test --project=full-stack-chromium --project=full-stack-firefox --project=full-stack-webkit
PAPAIA_STUDIO_E2E_SCREENSHOTS=1 npx playwright test --project=full-stack-chromium full-stack/screenshots.spec.ts
```

| Variable | Default |
|---|---|
| `PAPAIA_STUDIO_E2E_BASE_URL` | none for `npx playwright test`: without it there are no full-stack tests. `make mail-test` and `make speech-test` take `PAPAIA_STUDIO_PUBLIC_URL` from the env file |
| `PAPAIA_STUDIO_E2E_USERCONTENT_URL` | `PAPAIA_STUDIO_USERCONTENT_URL` from the env file |
| `PAPAIA_STUDIO_E2E_PASSWORD` | `PAPAIA_STUDIO_DEV_USER_PASSWORD` from the env file |
| `PAPAIA_STUDIO_E2E_ENV_FILE` | `deploy/compose/.env` |
| `PAPAIA_STUDIO_E2E_IDP_ISSUER` | `PAPAIA_STUDIO_OIDC_ISSUER` from the env file |
| `PAPAIA_STUDIO_E2E_SLOW` | unset; `1` runs the test that waits for an access-token expiry |
| `PAPAIA_STUDIO_E2E_CA_FILE` | none; the proxy's local root certificate for the CLI device-login test (`docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .`) |
| `PAPAIA_STUDIO_E2E_MAIL` | unset; `1` runs `mail.spec.ts` (needs `make mail-test-up`) |
| `PAPAIA_STUDIO_E2E_SPEECH` | unset; `1` runs `speech.spec.ts` (needs `make speech-test-up`) |
| `PAPAIA_STUDIO_E2E_MAILPIT_URL` | `http://127.0.0.1:<MAILPIT_HTTP_PORT>` (Mailpit API) |
| `PAPAIA_STUDIO_E2E_WORKFLOW_SINK_URL` | `https://127.0.0.1:<WORKFLOW_SINK_PORT>` (webhook stub, test CA) |

The suite only uses the public origin, the identity provider's login form
and the browser session, never an internal port or a database. The user-story
specs also use the development IdP's admin API (`KEYCLOAK_ADMIN_USER` and
`KEYCLOAK_ADMIN_PASSWORD` from the env file) to create a group and move a
user in and out of it, and they register connectors and views for the
`identity-probe` service of the `dev` profile. It never
targets real accounts: the users are those of `deploy/compose/keycloak`.
The development realm locks an account for a while after ten failed
logins; run the suites with at most three workers. The CLI device-login
test runs in Chromium only (it drives the CLI process, not the engine).

`full-stack/fixtures/demo-tools.json` holds the demo connector's tool
definitions the suite pins. A demo-connector test
(`services/demo-connector/tests/test_tool_pin_fixture.py`) fails when they
drift; refresh the file from `tools/list` of the demo connector.

`E2E_BASE_URL` is accepted as an alias for `PAPAIA_STUDIO_E2E_BASE_URL`.

## The harness (`harness/`)

`node harness/server.ts` starts three servers on the loopback interface:

| Server | Origin | Role |
|---|---|---|
| shell | `http://localhost:4710` | Harness shell page (`shell/`), the SDK build under `/sdk/`, and an emulated gateway at `POST /gw/v1/rpc` with session cookie, double-submit CSRF and strict envelope validation. Answers come from `@papaia-studio/sdk/mock` with the app's fixtures. |
| app-host | `http://127.0.0.1:4711` | Harness apps (`/a/harness/<name>/`) and templates (`/a/templates/<name>/`) with the app-host headers from `config.ts`; `vendor/papaia-studio-sdk/` is served from the SDK build. `/nocsp/a/harness/...` serves the same files without CSP (positive control). |
| sink | `http://localhost:4712` | An "external" server that records every request and WebSocket upgrade; `/frame?src=` is a foreign page that tries to frame an app. |

`localhost` and `127.0.0.1` are different sites, like the separate
registrable domains of a real deployment. Without TLS, the session cookie is
called `ty_session` instead of `__Host-ty_session`. Ports can be changed
with `PAPAIA_STUDIO_E2E_SHELL_PORT`, `PAPAIA_STUDIO_E2E_APP_HOST_PORT` and
`PAPAIA_STUDIO_E2E_SINK_PORT`.

The shell page takes `app=harness/<name>|templates/<name>`,
`sandbox=spec|adr0010|weak`, `control=1`, `foreign=1` and `appq=<query for
the app>`; everything the bridge reports is mirrored into `window.__harness`.

Harness apps:

- `apps/probe`: tries every way out of the sandbox and records the outcome;
- `apps/attacker`: speaks the wire protocol by hand to attack the bridge;
- `apps/kill-demo`: one gateway call and a `killed` event marker.

## Exfiltration suite (`exfil/`)

`exfil/server.ts` starts the **real Python app-host** (via `uv run`, with a file kill list and a
temporary bundle store under `/a/exfil/<digest>/`), a minimal shell that frames apps like the
console runner (sandbox, nonce in the frame name, bridge bound to nonce and bundle, tenant link
policy), attacker HTTP (with WebSocket upgrades), TCP and UDP listeners, and separate control
listeners. `exfil/fixtures/` holds the hostile apps; `exfil/exfil.spec.ts` runs them on
Chromium, Firefox and WebKit (`exfil-*` projects) and asserts after every test that the attacker
listeners saw nothing, that no window opened and nothing downloaded, and that the platform
reported the attempt. Positive controls show the listeners are reachable when nothing stops the
browser. Channel table: `docs/security/data-exfiltration.md`.

```sh
npx playwright test --project=exfil-chromium --project=exfil-firefox --project=exfil-webkit
PAPAIA_STUDIO_EXFIL_ORIGIN_MODE=two-origins npx playwright test --project=exfil-chromium --project=exfil-firefox
PAPAIA_STUDIO_EXFIL_ORIGIN_MODE=single-domain npx playwright test --project=exfil-chromium --project=exfil-firefox
```

Needs `uv` and the workspace Python environment (`make bootstrap`).

`PAPAIA_STUDIO_EXFIL_ORIGIN_MODE` picks the app host's operating mode (E-20): `loopback`
(default: `localhost` and `127.0.0.1`), `two-origins` (shell `studio.itest.papaia.localhost`,
app host `itest.papaia-apps.localhost`) or `single-domain` (app host
`apps.itest.papaia.localhost`, the same site as the shell). WebKit runs `loopback` only. Each
browser first runs the site pre-run (`exfil/site.setup.ts`, setup project `exfil-<browser>-site`)
that reads the browser's `Sec-Fetch-Site` verdict for the pair; when it does not match the mode
the pre-run fails as "nicht geprüft" and the suite in that browser is skipped, not reported green. Ports:
`PAPAIA_STUDIO_EXFIL_*_PORT` (`SHELL`, `APP_HOST`, `ATTACKER_HTTP`, `ATTACKER_TCP`,
`ATTACKER_UDP`, `CONTROL_HTTP`, `CONTROL_UDP`, `PROBE`; 4730 to 4737).

## Suite tests (`suite/`)

Studio beside the other modules, against `make suite-test-up` (`deploy/compose/docker-compose.suite-test.yml`):
the gateway runs in the mode `suite` and finds papaia Flow in a platform catalog; a stand-in answers in the
shapes of Flow's contract (`deploy/compose/suite-double/neighbours.py`).

| Spec | Proves |
|---|---|
| `suite/flow.spec.ts` | An author sees the own workflows with fields; a request to enable one reaches the administrators and its answer comes back; an order form names the broken rule and no word of Flow; the order waits in "My requests", is rejected by someone else in a Studio app that serves the step, and reads rejected; the sender can neither open nor decide the step; "My data" names the number of started workflows. |
| `suite/driver-orders.spec.ts` | Entries handed over to a workflow (ADR-0104) from the template "Driver orders" on a phone: an order recorded before the workflow is enabled waits and is handed over later; an order with a photo starts one run and its state follows the decision; an order recorded without a connection is stored and started once; a second driver sees neither order nor photo, the dispatcher sees all and opens order and photo through the link. The dispatcher then gives an order to one of the drivers, who alone sees it under "My orders today", confirms it with a photo and can neither change, delete nor pass it on; the dispatcher reads the history. |
| `suite/driver-story.spec.ts` | One day of a driver on a phone (ADR-0103 to ADR-0105): the dispatcher assigns an order; the driver finds it as a task, confirms it with a photo, has a delivery note of two pages read and checked for dangerous goods, declines the shell's question once and then hands the note over; the approver opens entry and pages through the link and decides. `vision-stub` stands in for the model. |
| `suite/modules.spec.ts` | With exchanged person tokens: `papaia-me`, `papaia-work` and `flow-console` read the same Studio tasks as the console and reach nothing else; Flow's app list holds three fields; the personal area reads its section; the workplace calls the builder MCP server; foreign, forged and wrongly addressed tokens are refused; the way back takes no address from outside. |
| `suite/chat-clients.spec.ts` | Chat clients (ADR-0099): an unregistered id and the platform's own names are refused; a registered program signs in by device sign-in under its own name and calls the builder MCP server; one administrator switches it off for running connections while the built-in client goes on, two switch it on again; a lower class binds a running connection at once. |
| `suite/states.spec.ts` | Flow stops and starts in the catalog while Studio runs: a quiet state, no error page, no way back into a module that does not run. |
| `suite/update.spec.ts` | The core's write lock during a platform update (ADR-0100): saving is refused with the reason, reading and signing in go on, the notice comes and goes without reloading the app, an entry with offline capture is stored once afterwards, a damaged lock counts as on, an emergency stop can be set. |

`make suite-test` runs them with one worker. The specs name nothing of the stand-in but its marker text, so
they also run against a real papaia Flow under the same address that has the workflows `suite-order`,
`suite-driver-order` and `suite-travel`. The stand-in is no proof of Flow itself.

## Known gaps recorded as tests

- The app-host header set of spec §3 lacks `Access-Control-Allow-Origin`,
  without which no browser executes ES modules in an opaque-origin frame.
  The harness sends `Access-Control-Allow-Origin: *` as proposed in
  ADR-0014.
