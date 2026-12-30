# @papaia-studio/sdk

Client library for papaia Studio apps, plus the shell-side bridge and a mock gateway.

papaia Studio apps run in a sandboxed iframe on a separate origin. They have no cookies, no storage
and no network access. Every platform service (connector data, data views, LLM chat, the app's
own tables, exports, clipboard, notifications) is reached through the shell over a
`MessageChannel`. This package implements both ends of that channel. The wire format is
specified in [PROTOCOL.md](./PROTOCOL.md).

Zero runtime dependencies, ESM only, TypeScript types included.

| Entry point | Used by | Contents |
|---|---|---|
| `@papaia-studio/sdk` | app code | `papaia-studio` client, `createClient`, typed errors, API types |
| `@papaia-studio/sdk/bridge` | console app runner, local dev runner | `createBridge`, `createFetchTransport`, validators |
| `@papaia-studio/sdk/mock` | `papaia-studio dev`, template and app tests | `createMockTransport`, `parseMockFixtures` |

## In an app

```ts
import { studio, MediaCancelledError, ScopeMissingError, RateLimitedError } from "@papaia-studio/sdk";

const me = await studio.user.me(); // { displayName, locale }

const { rows, nextPageToken } = await studio.store.query("requests", {
  where: { status: "open", amount: { gte: 1000 } },
  orderBy: [{ column: "amount", direction: "desc" }],
  limit: 50,
});

await studio.store.insert("requests", { title: "Chairs", amount: 300 });
await studio.store.update("requests", { id: "42" }, { status: "approved" });

const order = await studio.data.call<{ total: number }>("erp", "get_order", { id: 7 });
const openOrders = await studio.data.view("open-orders", { region: "south" });

const answer = await studio.llm.chat({
  model: "default",
  messages: [{ role: "user", content: "Summarise these orders." }],
});

const stream = studio.llm.stream({ model: "default", messages: [{ role: "user", content: "Hi" }] });
for await (const { delta } of stream) render(delta); // `break` cancels the request
const final = await stream.final();

await studio.export.create({ format: "xlsx", table: "requests", filename: "requests" });
// Attach an own export to a mail to an administrator-defined target instead of downloading it:
const { exportId } = await studio.export.create({ format: "csv", table: "requests", attach: true });
await studio.egress.send("mail", "purchasing-approvals", { subject: "Open requests", text: "List attached.", attachments: [exportId] });
// Start a papaia Flow workflow and show the person their own requests (ADR-0092):
const run = await studio.flow.start("leave-request", { days: 3 });
const mine = await studio.flow.runs("leave-request"); // [{ runId, startedAt, status, decision? }]
// Save an entry and hand it over to a workflow in one step; one entry starts at most one (ADR-0104):
const process = { target: "driver-orders", fields: { customer: "customer" }, link: { field: "order_link", screen: "orders" } };
const saved = await studio.store.insert("orders", { customer: "Example Ltd" }, { process: { ...process, key: crypto.randomUUID() } });
if (saved.process?.status !== "started") await studio.flow.submit("orders", saved.ids[0], process); // later, again

// Mail or a workflow webhook to a target the administrator defined (S12):
await studio.egress.send("mail", "purchasing-approvals", { subject: "New request", text: "Request 2026-117 waits for you." });
await studio.ui.notify({ message: "Saved", level: "success" });
await studio.ui.navigate("/requests/17"); // updates the deep link /a/<slug>/requests/17

// Photos (needs the manifest permission `{kind: media, capture: [photo], class: internal}`):
// the shell opens its own camera or file dialog; the app frame never gets the camera.
try {
  const photo = await studio.media.capturePhoto({ maxEdge: 2048 }); // { attachmentId, width, height, bytes }
  const blob = await studio.media.read(photo.attachmentId); // show with URL.createObjectURL(blob)
  await studio.store.insert("findings", { point: "guards", photo: photo.attachmentId });
} catch (error) {
  if (!(error instanceof MediaCancelledError)) throw error; // the person closed the dialog
}

// Files (needs `{kind: media, capture: [file], class: internal}`, ADR-0117): PDF, pictures, text and CSV,
// Word, Excel and PowerPoint. The shell opens its own file dialog; the platform checks the content and,
// where set up, scans it. Keep the id in an `attachment` column; `open` starts a download in the shell.
const file = await studio.files.pick({ accept: ["pdf", "office"] }); // { attachmentId, name, bytes, mime, status }
await studio.store.insert("contracts", { title: "Rahmenvertrag", document: file.attachmentId });
await studio.files.open(file.attachmentId); // { name, bytes, mime }

// Documents (needs the photo permission and `{kind: llm, models: [documents], with_data: true}` for a model
// that reads images, ADR-0103): photos or a PDF, read into declared fields. Show every value next to the page
// and save only what the person confirmed; `status` says what was not read, `inText` what may be made up.
const { pages } = await studio.media.captureDocument({ maxPages: 4 });
const reading = await studio.documents.read({
  model: "documents",
  pages: pages.map((p) => p.attachmentId),
  fields: [{ name: "number", label: "Delivery note no.", type: "text", hint: "top right" }],
}); // { pages: ["<text>"], complete, fields: { number: { status: "read", value: "LS-1", inText: true } } }

// Speech (needs `{kind: media, capture: [speech], class: internal}`): the shell records in its own
// dialog, the platform turns it into text and drops the recording.
const { text } = await studio.media.listen({ maxSeconds: 15 });
await studio.ui.speak("12 open orders"); // only within 60 s after listen, else { spoken: false }

// Figures over the whole table, calculated by the platform (ADR-0096); `studio.store.query` pages at most 1000 rows.
const [perMonth] = await studio.store.aggregate(
  "requests",
  [{ column: "amount", where: { amount: { gte: 100, lt: 1000 } }, groupBy: [{ column: "created", period: "month" }] }],
  { timeZone: "Europe/Berlin" },
); // { groups: [{ keys: ["2026-12-01"], rows, n, sum, min, max }], truncated, total }
const latest = await studio.store.query("requests", { newestFirst: true, limit: 20 });

// Tables listed under `spec.offline.tables` may be queued by the shell while offline.
const { queued } = await studio.store.insert("handovers", { area: "line-1" });
if (queued === true) say("Saved on this device; it is sent when the connection is back.");

studio.on("killed", () => showReadOnlyNotice());

try {
  await studio.data.call("hr", "list_salaries");
} catch (error) {
  if (error instanceof ScopeMissingError) {
    // error.code: undeclared | unapproved | user_forbidden | author_ceiling | data_class | constraint
  } else if (error instanceof RateLimitedError) {
    // error.retryAfter seconds
  }
}
```

Every method accepts `{ timeoutMs, signal }` as its last argument. Defaults: 30 s per call,
120 s for LLM calls, 10 s for the handshake. The default `papaia-studio` client connects on first use;
importing the package has no side effects. Use `createClient({ retry: { maxRetries, maxDelayMs } })`
to retry `rate_limited` answers automatically (off by default: retries are a product decision).

Error classes: `ScopeMissingError`, `KilledError`, `QuotaError`, `RateLimitedError`,
`ValidationError`, `BridgeError`, all extending `PapaiaStudioError` with `code`, `messageKey` and
`retryAfter`. Show users the text for `messageKey`; branch on the class or `code`.

## In the shell

```ts
import { createBridge, createFetchTransport } from "@papaia-studio/sdk/bridge";

const iframe = document.createElement("iframe");
iframe.sandbox.add("allow-scripts", "allow-forms", "allow-modals"); // no popups (ADR-0010)
iframe.referrerPolicy = "no-referrer";
const nonce = freshNonce(); // 24 random bytes, base64url
iframe.name = `ty:${nonce}`; // the platform prelude sends it with the handshake

const bridge = createBridge({
  iframe,
  nonce,
  expectedBundle: `${release.tenant}/${release.digest}`, // only this bundle's prelude may connect
  linkPolicy: { allowHosts: tenant.linkHosts }, // ui.openLink; default: refuse every link
  appContext: { appId: release.appId, appSlug: release.slug, version: release.id },
  transport: createFetchTransport({ csrfToken: () => readCsrfCookie() }),
  host: {
    copy: (text) => navigator.clipboard.writeText(text),
    notify: ({ message, level }) => toasts.show(message, level),
    setTitle: (title) => frameBar.setTitle(title),
    navigate: (innerPath) => history.replaceState(null, "", `/a/${release.slug}${innerPath}`),
    download: ({ url, filename }) => triggerDownload(url, filename),
    onKilled: () => frameBar.showKilledNotice(),
    onSecurityEvent: (event) => telemetry.securityEvent(event), // kind + method only, no payloads
  },
});

iframe.src = bundleUrl; // set src only after the bridge listens
container.append(iframe);

// On unmount or app reload: dispose and replace the iframe; a bridge accepts one handshake only.
bridge.dispose();
```

Security properties enforced by the bridge (all covered by `test/bridge.security.test.ts`):

- only messages whose `event.source` is the iframe's `contentWindow` and whose origin is the
  opaque `"null"` origin are considered;
- exactly one handshake is accepted; afterwards only the dedicated port is used;
- `app_id`, `app_slug` and `version` come from `appContext`, never from the app;
- a fixed method allowlist (optionally narrowed with `allowedMethods`), a payload size limit
  (`maxPayloadBytes`, default 1 MiB), JSON-only params, per-method validation, a concurrency limit
  (`maxInFlight`, default 32) and an upstream timeout (`transportTimeoutMs`, default 130 s);
- export download URLs are handed to `host.download` and never reach the app; with `attach: true`
  the app gets only the export id for its own `egress.send`.

## Local development and tests

```ts
import { createBridge } from "@papaia-studio/sdk/bridge";
import { createMockTransport, parseMockFixtures } from "@papaia-studio/sdk/mock";

const transport = createMockTransport(parseMockFixtures(await (await fetch("/fixtures.json")).json()));
createBridge({ iframe, appContext: { appId: "dev", appSlug: "my-app", version: "dev" }, transport, host });
```

Fixture format (JSON):

```json
{
  "user": { "display_name": "Demo User", "locale": "de-DE" },
  "data": {
    "erp/get_order": { "cases": [{ "match": { "id": 7 }, "result": { "id": 7, "total": 12.5 } }],
                       "fallback": { "error": { "code": "not_found", "message_key": "error.not_found" } } }
  },
  "views": { "open-orders": { "result": [{ "id": 1, "region": "south" }] } },
  "store": { "requests": [] },
  "columns": { "requests": { "title": "text", "amount": "decimal", "created": "datetime" } },
  "scopes": ["tool:erp/get_order:read", "view:open-orders", "store:requests", "llm:default", "export:csv"],
  "latencyMs": 50
}
```

The mock keeps store tables in memory with the full filter grammar and calculates `store.aggregate` like
the gateway (both run `test/fixtures/store-aggregate.json`). `columns` names the column types of a table;
without it the mock judges by the values and cannot refuse everything the gateway refuses. It answers `llm.chat` with a
deterministic echo (or the `llm` fixture), streams word by word, and emulates the gateway's
"undeclared scope" rule when `scopes` is set. It produces real CSV exports with formula
escaping; XLSX and PDF need the server-side exporter and answer `unsupported`. Programmatic
handlers (`(params, call) => result`) are accepted in place of JSON entries in tests. The mock is
not a security boundary and must never be connected to real data.

## Development

```sh
npm run build -w @papaia-studio/sdk       # tsc -> dist (ESM + .d.ts)
npm run typecheck -w @papaia-studio/sdk
npm run test -w @papaia-studio/sdk        # vitest + happy-dom
npm run test:coverage -w @papaia-studio/sdk
npx eslint --max-warnings=0 packages/sdk
```

Tests model the two windows explicitly (happy-dom cannot load iframe documents) and use real
`MessageChannel` ports. Cross-browser behaviour of the real sandbox is covered by the Playwright
suite in `tests/e2e`.

## License

MIT. Copyright Fidonis GmbH and contributors.
