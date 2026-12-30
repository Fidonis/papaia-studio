# papaia Studio app bridge protocol, version 1

Status: **stable (v1)** · Reference implementation: `@papaia-studio/sdk` (`src/protocol.ts`,
`src/connection.ts`, `src/bridge/`) · Architecture: [spec §3, §9](../../docs/architecture/spec.md),
[ADR-0003](../../docs/adr/0003-sandboxed-iframe-postmessage-bridge.md)

This document specifies how an app running in a sandboxed iframe talks to the papaia Studio shell,
and how the shell forwards calls to the gateway. It is a public, versioned specification
(spec principle 9): anyone may implement either side in any language. The key words MUST,
MUST NOT, SHOULD and MAY are used as described in RFC 2119.

## 1. Roles and trust

| Party | Runs where | Trust |
|---|---|---|
| **App** | `<iframe sandbox="allow-scripts allow-forms allow-modals" name="ty:<nonce>">` on the usercontent domain, opaque origin | untrusted |
| **Platform prelude** | first script of every app document, inserted by the app-host (ADR-0025) | trusted platform code inside the untrusted frame |
| **Shell bridge** | console origin, one instance per app iframe | trusted |
| **Gateway** | `/gw/v1/rpc` on the console's site | trusted, policy enforcement point |

The app has no network access (`connect-src 'none'`). The only way out is the bridge. The bridge
is *not* the policy enforcement point; it filters obviously invalid traffic early and attaches the
app identity. The gateway decides.

## 2. Transport

1. **Handshake (window level).** The sender creates a `MessageChannel`, keeps `port1` and sends
   one *hello* message to `window.parent` with `port2` in the transfer list. In released bundles
   the **platform prelude** sends the hello before any app code runs, with the frame nonce (from
   the iframe name `ty:<nonce>`) and the bundle id (`<tenant>/<digest>`, from the document path),
   and hands the accepted channel to the SDK (`papaiaStudioPlatform.takeConnection`). The target
   origin is the shell origin the app-host wrote into the prelude; it is never `"*"`. An SDK
   running without the prelude (for example under `papaia-studio dev` without a shell origin) falls
   back to its own hello.
2. **Port.** Every later message travels over the transferred port. Window-level messages after
   the handshake are ignored, except *report* messages from the prelude (section 3.1).

### 2.1 Bridge acceptance rules (normative)

The bridge MUST consider a window message only when all of the following hold, and otherwise
ignore it without answering:

- `event.source === iframe.contentWindow` (and is not `null`);
- `event.origin` is in the configured allowlist, default `["null"]` (the opaque origin of a
  correctly sandboxed frame; a real origin means the sandbox was weakened);
- `event.data` is a valid *hello* (section 3.1) and `event.ports.length === 1`;
- when the shell set a frame nonce, `nonce` equals it; when the shell framed a released bundle,
  `bundle` equals its `<tenant>/<digest>` (a mismatching hello is reported as
  `handshake_mismatch` and does **not** consume the handshake);
- no handshake has been accepted by this bridge before, and the frame has not navigated.

The bridge MUST accept at most **one** handshake in its lifetime. Later hellos are ignored and
their ports closed. A shell therefore creates a fresh bridge, and a fresh iframe element, for
every app document it loads, and creates the bridge *before* the iframe starts loading.

After the handshake the bridge also enforces, per frame: a token-bucket request rate (default
20 requests/s, burst 60, `request_rate`), a replay window of the last 4096 completed ids
(`replayed_id`), and the existing size and concurrency limits. When the framed document is
replaced (the prelude's `navigation` report, a second document load, or a `frame-src` violation
in the shell), the bridge reports `frame_navigation`, aborts in-flight calls and closes the port
for good.

Because a hello sent before the bridge listens is lost, the app SHOULD repeat the hello with a
new channel (the reference client retries after 250, 500, 1000, 2000 and 4000 ms) until it
receives a *welcome* on one of the offered ports or its handshake timeout expires (default
10 s). It then closes every other offered port.

## 3. Messages

Every message is a plain object with `ns: "papaia-studio"` and a `type`. Receivers MUST ignore
messages that fail validation. Correlation ids are strings of 1 to 64 characters, chosen by the
app, unique among the requests in flight on the port.

### 3.1 App to shell

```jsonc
// window.parent.postMessage(hello, shellOrigin, [port2])
{ "ns": "papaia-studio", "type": "hello", "protocols": [1], "sdk": "prelude-1",
  "nonce": "<frame nonce>", "bundle": "<tenant>/<digest>" }

// window.parent.postMessage(report, shellOrigin) — platform prelude only, no port
{ "ns": "papaia-studio", "type": "report", "kind": "blocked_api", "api": "RTCPeerConnection", "nonce": "<frame nonce>" }

// on the port
{ "ns": "papaia-studio", "type": "request", "id": "r1", "method": "store.query", "params": { "table": "requests" } }
{ "ns": "papaia-studio", "type": "cancel",  "id": "r1" }
{ "ns": "papaia-studio", "type": "activity" }
```

`protocols` lists the major versions the app speaks (1 to 16 integers). `sdk` is informational.
`nonce` (16 to 64 base64url characters) and `bundle` are optional on the wire and required by a
shell that set them. A *report* names one API from the closed vocabulary `BLOCKED_APIS`
(blocked globals, `sendBeacon`, `nested-frame`, `navigation`, `csp.<directive>` and a few more);
the bridge accepts at most 64 per frame, only with the nonce, and turns each into a `blocked_api`
security event. Reports never carry URLs or data.
A *cancel* tells the shell the app no longer waits for `id` (timeout, `AbortSignal`, stream
consumer stopped); the shell aborts the upstream call and sends no response.
An *activity* message says that the person used the app (pointer, key, touch or wheel input
inside the frame), never what they did. The platform prelude sends it, or the SDK when it made
its own handshake, at most once every five seconds. The shell answers nothing, forwards nothing
and only restarts its idle timer (kiosk sessions); every valid request or cancel counts as
activity too. Input inside the sandboxed frame does not reach the shell document otherwise.

The bridge MUST rebuild the request from `id`, `method` and `params` only. Any other field the
app adds, in particular `app_id`, `app_slug`, `version` or `release`, is discarded.

### 3.2 Shell to app

```jsonc
{ "ns": "papaia-studio", "type": "welcome",  "protocol": 1 }
{ "ns": "papaia-studio", "type": "reject",   "reason": "unsupported_protocol", "protocols": [1] }
{ "ns": "papaia-studio", "type": "response", "id": "r1", "ok": true,  "result": { } }
{ "ns": "papaia-studio", "type": "response", "id": "r1", "ok": false, "error": { "code": "undeclared", "message_key": "error.undeclared" } }
{ "ns": "papaia-studio", "type": "chunk",    "id": "r2", "data": { "delta": "Hel" } }
{ "ns": "papaia-studio", "type": "event",    "event": "killed",   "data": null }
{ "ns": "papaia-studio", "type": "event",    "event": "navigate", "data": "/orders/17" }
```

- *welcome* carries the negotiated version: the highest version in both the app's and the
  shell's list. Without a common version the shell sends *reject* and closes the port.
- Exactly one *response* ends each request that was not cancelled. *chunk* messages, if any,
  precede it.
- Events: `killed` is sent once when the gateway reports a kill switch for the app;
  `navigate` reports a history move by the user (data: the new inner path).

## 4. Methods

Parameters and results use snake_case. Unless stated otherwise, results are JSON objects.
`Identifier` means `^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$`.

| Method | Params | Result | Answered by |
|---|---|---|---|
| `data.call` | `connector: Identifier`, `tool: Identifier`, `args: object` | tool-defined | gateway |
| `data.view` | `view: Identifier`, `params: object` | view-defined | gateway |
| `data.metric` | `metric: {id: string(1..200), version: int ≥1}`, `dimensions: string[≤16]`, `filters: DataFilter[≤32]`; exactly a selection the release's `app.screens.json` binds | `{metric: {id, version, title, status}, dataset: {id, version}, data_class, as_of, columns[], rows[][], evidence_url, latest_version, notices[], export}` | gateway, read from papaia Data as the viewer (S-16) |
| `llm.chat` | `model: Identifier`, `messages: ChatMessage[1..256]`, `opts?: ChatOpts`, `stream?: boolean` | `ChatResult` | gateway |
| `store.query` | `table`, `where?: Where`, `order_by?: OrderBy[≤8]`, `newest_first?: true` (not with `order_by`), `limit?: 1..1000` (default 100), `page_token?: string(≤1024)` | `{rows, next_page_token: string \| null}` | gateway (4.11) |
| `store.aggregate` | `table`, `time_zone?: string(1..64)` (IANA name, default `UTC`), `queries: AggregateQuery[1..8]` | `{results: AggregateResult[]}` in the order of `queries` | gateway (4.11) |
| `store.insert` | `table`, `rows: object[1..1000]` | `{ids: string[]}`; `{ids: [], queued: true}` when the shell queued it offline (4.7). With `process: Process & {key: uuid}` exactly one row and `process: SubmitResult` in the answer (4.13) | gateway (shell queue, 4.7) |
| `store.update` | `table`, `where: Where` (non-empty), `set: object` (non-empty) | `{count}` | gateway |
| `store.delete` | `table`, `where: Where` (non-empty) | `{count}` | gateway |
| `store.assign` | `table`, `id: uuid`, `assignee: uuid \| null` (a `ref`) | `{count}` | gateway |
| `store.assignees` | `table`, `search?` (100 characters) | `{people: [{ref, name}], more}` | gateway |
| `store.assignments` | `table`, `ids: uuid[1..50]` | `{items: [{id, assignee, created_by, steps}]}`, rows the person may not read left out | gateway |
| `export.create` | `format: "xlsx"\|"csv"\|"pdf"`, exactly one of `rows: object[]` or `table`, `where?` (with `table`), `columns?: Identifier[]`, `filename?: string(≤200, no / or \)`, `meta?: {title?, description?, fields?}`, `attach?: boolean`; or the PDF form layout (4.3) | see 4.3 | gateway, delivered by shell |
| `user.me` | `{}` | `{display_name, locale}` | gateway |
| `app.info` | `{}` | `{slug, name, version, status: "draft"\|"team"\|"reviewed", speech: boolean, image_models: Identifier[], tables: {name: ("read"\|"insert"\|"update"\|"delete"\|"assign")[]}}` (`image_models`: declared models that read images; `tables`: what the person may do in each table, a hint for the interface and never the decision) | gateway |
| `media.read` | `attachment_id: uuid` | `{attachment_id, mime: "image/jpeg", width, height, bytes, data: base64}` | gateway (4.6) |
| `files.info` | `attachment_id: uuid` | `{attachment_id, name, bytes, mime, status: "pending"\|"clean"\|"infected"}` | gateway (4.14) |
| `files.open` | `attachment_id: uuid` | to the app `{name, bytes, mime}`; the gateway answers the shell `{download_url, filename, mime, bytes}` | gateway, delivered by shell (4.14) |
| `document.read` | `model: Identifier`, either `attachments: uuid[1..8]` or `text: string(1..12000)`, `fields: DocumentField[1..40]`, `checks?: ("dangerous_goods"\|"hazardous_waste")[]`, each once | `{pages: string[], complete: boolean, fields, opinions, model}` | gateway (4.12, ADR-0103) |
| `egress.send` | `channel: "mail"\|"workflow"`, `target: string(^[a-z0-9][a-z0-9:_.-]{0,127}$)`, `payload: object`; for mail exactly `{subject: string(1..200), text: string(≤20000, plain text), attachments?: string[≤20]}` (export ids of this session or photo ids of this app) | mail `{delivered, recipients}`; workflow `{delivered, status}` | gateway (S12, ADR-0043) |
| `flow.run` | `target: string(^[a-z0-9][a-z0-9:_.-]{0,127}$)` (a declared `flow` start target), `run_id: string(^[0-9]{1,18}$)` (Flow's integer run id) | `{run_id, state, status: "running"\|"waiting"\|"approved"\|"rejected"\|"completed"\|"ended", decision?}`; runs of other people `not_found` | gateway (4.8) |
| `flow.runs` | `target` as above | `{items: [{run_id, started_at, status, decision: string \| null}]}`, the person's own runs of this app and target, newest first, at most 20; `status` as above or `"unknown"` | gateway (4.8) |
| `flow.submit` | `table`, `id: uuid`, `target`, `fields: {name: Identifier}` (at most 50), `link?: {field, screen}` | `SubmitResult`; `not_found` for a row the person did not enter | gateway (4.13) |
| `flow.entries` | `table`, `ids: uuid[1..50]`, `target` | `{items: [{id, own, status, repeatable?, run_id?, at?, decision?}]}`, rows the person may not read left out | gateway (4.13) |
| `task.context` | `task_id?: string(^[0-9]{1,18}$)` (only the frame's own task) | `{task_id, run_id, workflow, kind: "approval"\|"form", state, title, outcomes: string[], form: object \| null, input, due_at}` | gateway (4.8) |
| `task.complete` | `decision?: string(^[A-Za-z0-9_.:-]{1,64}$)`, `fields?: object`, at least one; `task_id?` as above | `{completed: true, task_id}`, or `{completed: false, task_id, counted: true, votes?, quorum?}` while others still have to decide; a second attempt `conflict` (`flow_task_done`, `flow_task_voted`) | gateway (4.8) |
| `ui.copy` | `text: string` | `null` | shell |
| `ui.notify` | `message: string(1..500)`, `level?: "info"\|"success"\|"warning"\|"error"` | `null` | shell |
| `ui.setTitle` | `title: string(≤200)` | `null` | shell |
| `ui.navigate` | `path: InnerPath` | `null` | shell |
| `ui.openLink` | `url: string(≤2048, https)`, `reason?: string(≤200)` | `{opened: boolean}` | shell (ADR-0010) |
| `ui.speak` | `text: string(1..500)`, `language?: "de"\|"en"` | `{spoken: boolean}` | shell, voice of the device (4.10) |
| `media.listen` | `language?: "de"\|"en"`, `max_seconds?: int 1..60` (default 15) | `{text, language}` | shell dialog, recognition through the gateway (4.10) |
| `media.capture` | `max_edge?: int 640..4096` (default 2048) | `{attachment_id, width, height, bytes, mime: "image/jpeg"}` | shell dialog, upload to the gateway (4.6) |
| `media.document` | `max_edge?: int 640..4096` (default 2048), `max_pages?: int 1..8` (default 4) | `{pages: [{attachment_id, width, height, bytes, mime: "image/jpeg"}]}`, at least one | shell dialog, one upload per page (4.12) |
| `files.pick` | `accept?: ("pdf"\|"image"\|"text"\|"office")[]`, each once (default all) | `{attachment_id, name, bytes, mime, status}` | shell dialog, upload to the gateway (4.14) |

Any other method MUST be answered with `method_not_allowed`. A shell MAY restrict the set
further by policy (for example disable `ui.copy`), never extend it.

`ui.openLink` is decided by the tenant link policy (`allowHosts`: `host` or `*.host`; optional
`allowUnlisted`, which offers unlisted hosts as bare origin only). Non-https URLs and unlisted
hosts are refused (`link_blocked`); otherwise the shell asks the user, showing host and full
address, and opens the link itself with `noopener,noreferrer` (`link_opened`, host only).
`opened` is `true` only when the user confirmed.

### 4.1 LLM

```ts
ChatMessage = { role: "system" | "user" | "assistant", content: string }
ChatOpts    = { temperature?: 0..2, max_tokens?: int ≥ 1, stop?: string[≤8], response_format?: "text" | "json" }
ChatResult  = { message: ChatMessage, model: string,
                finish_reason: "stop" | "length" | "content_filter" | "error" | null,
                usage: { prompt_tokens: int, completion_tokens: int } | null }
```

With `stream: true` the shell sends chunks `{delta: string}` whose concatenation equals
`result.message.content`, then the final response. A shell whose upstream cannot stream MAY send
the whole content as a single chunk. Streaming requests are never retried automatically.

### 4.2 Store filters (`Where`)

An object mapping column identifiers (at most 32) to a condition; all conditions must hold
(AND). A condition is a JSON scalar (equality), an object with exactly one operator, or a range:
one lower and one upper bound (`{gte|gt: x, lte|lt: y}`), which both have to hold.

| Operator | Operand | Semantics |
|---|---|---|
| `eq` / `ne` | scalar | equal / not equal; `ne` is null-safe (`IS DISTINCT FROM`) |
| `lt` `lte` `gt` `gte` | string or number | ordered comparison; type mismatch never matches |
| `in` | scalar[≤1000] | membership |
| `is_null` | boolean | column is (not) null or absent |
| `contains` | string | case-insensitive substring |

There is no OR in v1: filters must translate into parameterised, index-friendly SQL.
`update` and `delete` require a non-empty filter so that a single bug cannot wipe a table.

### 4.3 Exports

The gateway answers `export.create` with
`{filename, format, size, download_url, export_id}`. The shell hands `download_url` to the user
(it is session-bound and useless inside the sandbox) and returns only `{filename, format, size}`
to the app. A shell that cannot deliver files answers `unsupported` without calling the gateway.

`attach?: boolean` (SDK 0.2, `exportId` in the typed result): with `attach: true` the shell does
not download the file and returns `{filename, format, size, export_id}` instead, so the app can
pass the id in `egress.send` mail `attachments`. The bridge strips `attach` before the gateway
call and refuses an answer whose `export_id` is not an opaque token (`[A-Za-z0-9_-]{16,128}`,
`protocol_error`). The id is single use, bound to the session and to this app (another app of the
same session gets `attachment_unknown`), and expires with the export; a downloaded export has no
usable id because the download uses it up. The
exporter escapes formula prefixes (`= + - @ TAB CR`) and adds a metadata sheet or cover page.

PDF form layout (protocol 1, SDK 0.2): `{format: "pdf", layout: "form", title?: string(≤200),
sections: [{heading: string(1..200), fields: [{label: string(1..200), value: string(≤5000)}]
(≤200)}] (≤100), attachments?: uuid[≤50], filename?}`. No `rows`, `table`, `where` or `columns`.
The gateway renders an A4 document with a cover (app name, version, time of generation, data
class) and the photos; the export label check applies as for every export.

### 4.4 Inner paths

`ui.navigate` paths are appended to `/a/<app-slug>`, so they MUST stay inside it: start with a
single `/`, at most 2048 characters from the RFC 3986 path/query/fragment set, and after
percent-decoding contain no backslash, no control character, no leading `//` and no `.` or `..`
segment.

### 4.5 Data limits

The bridge MUST reject, without contacting the gateway:

- `params` whose UTF-8 JSON serialisation exceeds the payload limit (default 1 MiB):
  `payload_too_large`;
- `params` that are not pure JSON data (structured clone also carries `Date`, `Map`, typed
  arrays, `Blob`, `BigInt`, `NaN`; none of those are allowed) or nested deeper than 32 levels,
  or that violate the rules above: `invalid_params`;
- more than the configured number of concurrent requests (default 32): `rate_limited` with
  `retry_after: 1`;
- a request whose `id` is already in flight: dropped without answer (answering would settle the
  first request).

### 4.6 Photos (`media.capture`, `media.read`)

The app frame never gets camera access (ADR-0042): its iframe keeps `allow` with `camera 'none'`
and the app-host denies the camera in its `Permissions-Policy`. `media.capture` is answered by
the shell, which opens its own dialog on the shell origin (live preview with `getUserMedia`, which
needs `Permissions-Policy: camera=(self)` on the shell document only, or a file chooser), scales
the image to `max_edge`, re-encodes it as JPEG (quality 0.85) through a canvas, which drops EXIF
data such as the location, and uploads it to `POST /gw/v1/attachments`. The gateway checks the
`media:photo` scope, the JPEG structure, the size (≤ 10 MiB, ≤ 4096 px per edge), strips any
remaining metadata segment, and labels the attachment with the join of the frame's label and the
class of the `media` permission (a frame that has read personal data cannot store an `internal`
photo).
The app receives only the attachment id and size. Errors: `media_cancelled` when the person
closes the dialog, the policy codes (`undeclared`, `killed`, ...) when the upload is refused,
`unsupported` when the shell offers no dialog.

`media.read` returns one of the app's photos (base64 JPEG). It raises the frame's label to the
attachment's class. A photo belongs to the person who took it; everybody else reads it only when they
may read a row that holds it, and an unknown id and a foreign one get the same answer. Store columns
of type `attachment` accept only ids of the same app that the person may read; a row's label joins
the labels of the photos it references.

### 4.7 Offline inserts

A shell MAY keep `store.insert` calls in an offline queue when the device has no connection
(contract C2): only for tables the manifest lists under `spec.offline.tables`, only while the
shell's bound of the frame label is at or below `internal`, and never in kiosk sessions. The shell
then answers `{ids: [], queued: true}` without contacting the gateway. It sends the entry later,
once online and signed in as the same person, as `store.insert` with
`offline: {entry_id: uuid, queued_at: RFC 3339 time, label: <data class>}`; the gateway stores a
receipt per `entry_id` (a resend succeeds without a second row), refuses entries older than 72
hours and joins the row label with `label`. Offline reads, updates and deletes do not exist.

So that an answer lost after the gateway stored the rows does not lead to a second row, the shell
chooses the entry id before the first attempt and sends it with the online call as
`idempotency_key: uuid`; a later replay uses the same id as `offline.entry_id`. The gateway writes
the receipt (tenant, app, id; kept seven days) in the same transaction as the rows and answers a
second delivery with the first one's ids and `duplicate: true`; the same id with other rows, or an
`idempotency_key` that differs from `offline.entry_id`, is `invalid_params`. The bridge refuses
`store.insert` params other than `table`, `rows` and `process`, so neither field can come from the app.
A `process` brings an id of its own (`key`): the shell then uses that one, and queues the process with the
row (4.13).

### 4.8 Flow runs and steps (S-17, S-18)

`flow.run` reads the state of a run the signed-in person started from a declared `flow` start
target (`egress:flow/<target>`). The gateway asks Flow with the person's token (audience
`flow`) and answers only when Flow names the person as `started_by` and the run belongs to the
target's workflow; anything else is `not_found` without data. `status` is the plain state:
`waiting` (for example for an approval), `approved` or `rejected` (the last decision of a
finished run), `completed`, `ended` (failed, cancelled or timed out) or `running`. `decision` is
the word of the last decision (an outcome the workflow names, `^[A-Za-z0-9_.:-]{1,64}$`), present
once it is made and never while the run waits; who decided and any comment stay in Flow.

`flow.runs` lists the runs the person started from this app and target in the last 90 days. The
platform keeps only which runs those are; `status` and `decision` are read from Flow with the
person's token at the time of the call. A run Flow does not name to the person, or gives no answer
for, has the status `unknown`. The rights are those of `flow.run`; an app without the `flow` target
in its manifest (every display app) and a shared terminal are refused.

`task.context` and `task.complete` work only in a frame the shell opened for a Flow task
(`POST /gw/v1/frames` with `task_id`, after Flow confirmed that the person is an assignee and
the task names the app and a release number it meets). Without such a frame they fail with
`method_not_allowed` (`flow_task_unbound`). A `task_id` other than the frame's is refused
(`user_forbidden`, `flow_task_foreign`) and recorded as a security event. `task.context`
raises the frame's label to `personal`. `task.complete` sends the decision (approval step, one
of `outcomes`) or the form fields (form step) to Flow once; a step that is already decided answers
`conflict` (`flow_task_done`). A step that needs several votes is not complete after the first one:
the answer is `completed: false` with `counted: true`, and a second vote of the same person answers
`conflict` (`flow_task_voted`).
Fields are sent only when the frame's label flows to `personal`. After model output in the frame
`task.complete` waits for the person like every other effect (4.9).

### 4.9 Effects that wait for the person (S-04, ADR-0079, ADR-0104)

A `data.call` of a writing function (pinned with `write` or `delete` access, or declared as a
write action of its connector) is sent to the connection only after the person confirmed the
shell's own dialog. The gateway's first answer is `confirmation_required` with a
`confirmation` member beside the error (`connection`, `function`, `object`, `class` of
`reversible`, `final` or `affects_others`, `affects`, `details`, `details_more`, `token`,
`expires_in`). `details` are the arguments that are sent, at most 20 entries `{name, value}`;
`details_more` counts the ones left out. A value longer than 300 characters ends with `…`, and `more` of the entry counts
the characters it leaves out. Lengths are counted in code points on both sides, so an emoji is one.
The bridge keeps it, asks `host.confirmWrite` and, only when the person confirmed, repeats the call with the
token in the envelope field `confirm`. A confirmed write answers with a `receipt` member beside
`result` (`executed_at`, `id` and, for a reversible action, `undo` with the reversing `tool`, a
token and `expires_in`). Neither `confirmation`, `receipt` nor any token reaches the app: the
app sees the result, or `confirmation_required` when the person cancelled. A refusal by the
connection is `downstream_denied` (module code `STUDIO-RIGHT-001`). Functions the
administration did not release for apps are refused with `user_forbidden`
(`write_not_enabled`).

After model output in the frame (ADR-0082) the same holds for every other effect: `store.update`,
`store.delete`, `store.assign`, `egress.send` on every channel, `flow.submit`, `store.insert` with a `process`, and
`task.complete`. The first answer carries the reason `model_output_effect` (module code
`STUDIO-SAFE-001`), and its `confirmation` has besides the members above `kind`, `operation` (for example
`egress.mail`, `store.update/<table>`), `target`, `details` and `details_more` as above for what is
written or sent, `object_more` and `connection_more` (conditions and recipients left out). `object_title` is what the stored entry
calls itself, read by the gateway as this person; a detail may have `label` and `text` from the app's screens and a
`kind` the shell words itself (`assignee`, `unassigned`, `link`, `yes`, `no`, `date`, `datetime`, `photo`).
A receiver MUST show `name` beside `label`, because a label alone could mislead. The conditions of a filter name
columns, never labels, and a text that could be taken for another condition stands in quotation marks. Characters
nobody would see are shown as `U+FFFD` in a value and are left out of a title.
A `flow.submit` also waits, in an app without a model too, when the stored entry was no longer what its creator typed
as they sent it once more: reason `entry_changed`, and `reason: "changed"` in the `confirmation`.
Labels come from the reviewed release and the title from the stored row, everything else from the call. The token fits exactly that call of that session, frame and release, lives 60
seconds and works once. When the person took longer, the bridge asks again and uses the new token only for
the same content. The time in the dialog does not count towards the limit of a request.

### 4.10 Speech (`media.listen`, `ui.speak`, ADR-0090)

The app frame never gets the microphone: its iframe and the app-host keep `microphone 'none'`.
`media.listen` is answered by the shell, which opens its own dialog on the shell origin, shows
that it records, stops at `max_seconds` at the latest and sends the recording to
`POST /gw/v1/speech`. The gateway checks the `media:speech` scope, has the recording turned into
text and drops it; neither the recording nor the text is logged. It raises the frame's label to
the class of the `media` permission before it returns the text. The app receives only
`{text, language}`.

Errors: `media_cancelled` when the person closes the dialog, the policy codes (`undeclared`,
`killed`, ...) when the request is refused, `unsupported` when the shell offers no dialog, and
`unsupported` with the message key `error.speech_not_set_up` when the platform has no speech
recognition. An app SHOULD then offer typing instead.

`ui.speak` has a text read aloud. The shell MUST use only voices of the device (`localService`),
so the text goes to no speech service. The bridge MUST answer `{spoken: false}` without calling
the shell unless the same frame received a text from `media.listen` within the last 60 seconds,
and after a kill switch. `spoken: false` is not an error; apps show the text in any case.

### 4.11 Figures and the order of entry (`store.aggregate`, `newest_first`, ADR-0096)

```ts
AggregateQuery  = { where?: Where, column?: Identifier, group_by?: GroupBy[≤2], limit?: int 1..1000 }  // default 200
GroupBy         = { column: Identifier, period?: "day" | "week" | "month" | "quarter" | "year" }
AggregateResult = { groups: Group[], truncated: boolean, total: Figures }
Group           = Figures & { keys: (string | number | boolean | null)[] }
Figures         = { rows: int, n: int, sum: string | number | null, min: ..., max: ... }
```

The gateway calculates over every entry the person may read, also beyond the rows an app would load.
Rights, row filter and data label are those of `store.query`: whoever may not read the table gets the
same refusal, entries the person may not see are not counted, and the frame takes the label of
every visible entry, also when nothing matches.

- `rows` counts entries, `n` those with a number in `column`. Without `column`, `n` is 0 and `sum`,
  `min` and `max` are `null`. An average is `sum / n`. Decimals travel as text, as in `store.query`;
  so does a whole number beyond 2^53 - 1.
- `column` MUST be of type `integer` or `decimal`. `group_by` takes every column of the manifest
  except types `json` and `attachment`. `period` needs `date` or `datetime`; the key is the first day
  of the period as `YYYY-MM-DD`, weeks start on Monday, and a `datetime` is cut in `time_zone`. Entries
  without a value form a group with the key `null`.
- Order: when the first grouping has a `period`, newest first, otherwise most entries first; ties by
  key, `null` last. Without `group_by`, `groups` is empty. `total` covers every matching entry;
  `truncated` says that groups beyond `limit` are missing.
- All queries of a call read the same state of the table. Together they have 10 seconds; a longer
  calculation answers `unavailable` with `retry_after`. A gateway process calculates 3 calls at a time, 2 of
  one person; the others wait up to 10 seconds for their turn, then they answer `unavailable`, too. Every group counts as one row against the
  volume budget, and figures without `group_by` as one.
- The set of keys is closed: the bridge refuses unknown ones at every level (`invalid_params`).

`store.query` with `newest_first: true` starts with the entry added last. Its page token names the last
entries of the page (at most 8), never a time: an app learns which entry came later, not when. Entries
added meanwhile neither repeat nor hide another one. The next page starts behind the last of these
entries that still exists. When all of them were deleted, paging starts again at the newest entry:
entries may then come twice, none is left out. An app that collects pages tells them apart by `id`.

### 4.12 Documents (`media.document`, `document.read`, ADR-0103)

`media.document` opens the shell's dialog like `media.capture` (4.6), for one or more photos or a
PDF. The shell turns the pages of a PDF into JPEGs and uploads every page like a photo, so the
gateway stores JPEG only. A document with more than `max_pages` pages is refused in the dialog;
nothing is left out silently.

`document.read` has a model copy the pages and fill in declared fields. The pages must be photos of
this app and of the calling person; anything else is `not_found`. `DocumentField` is
`{name: ^[a-z][a-z0-9_]{0,62}$, label: string(1..120), type: "text"|"longtext"|"integer"|"decimal"|"boolean"|"date"|"datetime"|"choice", options?: string[1..50] (choice only), hint?: string(≤300)}`.
The gateway writes the request itself; no parameter is a prompt. It needs `media:photo` and
`llm:<model>:data`. The labels of the pages raise the frame **before** the backend is chosen, and
only backends the model catalog marks with `images` are asked.

The answer is checked strictly against the fields. `fields` maps every declared name to
`{status: "read"|"not_read"|"unusable", value, in_text: boolean | null}`; `value` is `null` unless
the status is `read`, and `in_text` is `false` when the copied text does not hold the value and `null` when the
text proves nothing about it: always for a yes/no, and for a choice that names it in other words. An app that
decides something on a value SHOULD have a person confirm it unless `in_text` is `true`.
`complete` is `false` when a page was not copied in full. `opinions` holds the model's own view per
requested check (`yes`, `no`, `unclear`), a signal and never a result.

The result is model output (ADR-0082): foreign addresses are removed and the frame is marked, so
changes, deletions and sends wait for the person; `store.insert` stays allowed. Errors besides the
policy codes: `method_not_allowed` with `gateway.document_no_image_model`, `unavailable` with
`gateway.document_failed`, `payload_too_large` with `gateway.document_too_long` or
`gateway.document_too_large`, `rate_limited` when two documents of the session are being read.

### 4.13 Entries handed over to a process (ADR-0104)

`store.insert` with `process` stores one row and starts a papaia Flow process with it in the same call;
`flow.submit` does the second half later or once more. `Process` is `{target, fields, link?}`: a declared
`flow` start target, names of the process mapped to columns of the table, and optionally the field that
gets the address of the row (`<console>/a/<slug>/<screen>/<row id>`). The gateway reads the input from the
stored row; the app sends no values. Attachment columns are `invalid_params`.

`SubmitResult` is one of

- `{status: "started", run_id}`;
- `{status: "open", code, message_key, fields?}`: the row is stored, nothing was started. `flow.submit`
  answers this case with the error itself;
- `{status: "unclear", repeatable}`: the row is stored, Flow's answer never came. With `repeatable: true` a
  further `flow.submit` finds out; with `false` only Flow can tell. A receiver MUST treat a status it does not
  know like `unclear` without `repeatable`.

One row starts at most one process: the key sent to Flow is derived from tenant, app, table, row and target,
an unanswered start is repeated with the same input for 23 hours (Flow keeps a key for 24), and only the
person who entered the row may hand it over. `key` of `store.insert` makes the whole step repeatable: the
same key with the same row answers with the stored row (`duplicate: true`) and goes on with its hand-over.

`flow.entries` answers for rows the person may read: `open`, `unclear`, for own rows the state of the run as in
`flow.run` (`unknown` without an answer of Flow), for rows of others `submitted`, because what became of
their run is Flow's to say.

### Assigned rows

A table with `assignment` in the manifest gives rows to people (ADR-0104). `store.assign` needs a grant with
`assign`; `assignee` is a `ref` of `store.assignees`, which is valid in this app only, or `null` to take the row
back. A person who cannot open the app or could not confirm the row is refused with `assignee_unknown`. When
another person gets the row, its confirmation columns are emptied. A row that has been assigned and taken back 500 times in all
is refused with `assignment_limit` (`conflict`); it can still be taken back. When several people who can take the row
have one name, `name` ends with the first six characters of their `ref` in brackets.

In `store.assignments` a person is `{me, ref?, name?}`; `ref` and `name` are present only for holders of the right to
assign, and `name` is empty for somebody the directory no longer knows. `steps` are `{kind, at, by, to?, columns?}` with `kind`
`assigned`, `withdrawn`, `changed` or `confirmed`, oldest first. A receiver MUST ignore a kind it does not know.

`where` of the `store` methods and of `export.create` takes the key `_assigned` for such a table: `"me"`, `"nobody"` or
`"somebody"`.

### 4.14 Files (`files.pick`, `files.info`, `files.open`, ADR-0117)

`files.pick` needs the manifest permission `{kind: media, capture: [file], class}` (scope `media:file`).
The shell answers it with its own dialog on the shell origin; the app frame keeps no file input that
reaches the device. The shell uploads the chosen file to `POST /gw/v1/files` (frame token, app and release
in headers, the name percent-encoded in `X-Papaia-Studio-File-Name`). The gateway decides the type by
content, never by name or browser type: PDF, PNG, JPEG, WebP, plain text and CSV, Word, Excel and
PowerPoint documents. It refuses macros, scripts and embedded files in PDFs, encrypted files, archive
tricks and markup (SVG, HTML), re-encodes pictures without their metadata, and scans the file when the
platform has a scanner. Refusals are the gateway's own reasons: `invalid_params` with
`gateway.file_type_refused`, `gateway.file_unsafe` or `gateway.file_infected`, `payload_too_large` with
`gateway.file_too_large`, `unavailable` with `gateway.file_scanner_required` or
`gateway.file_scanner_unavailable`. The bridge passes a refusal's `message_key` to the app only when it is
a `gateway.*` key of a known code. `accept` narrows what the chooser offers and is a convenience only.

`files.info` and `files.open` raise the frame's label to the file's label. `files.open` answers the
shell with a one-time, session-bound download URL, like an export (4.3); the shell starts the download and
the app receives only name, size and type. Only `clean` files open: a file still being checked is
`conflict` with `gateway.file_not_ready`; a kiosk session opens files only where the kiosk allows exports. The file is served as a download (`Content-Disposition: attachment`) with
`X-Content-Type-Options: nosniff` and a sandboxing `Content-Security-Policy`, under the type found from the
content.

## 5. Gateway binding (`POST /gw/v1/rpc`)

Only the shell calls the gateway. Request:

```http
POST /gw/v1/rpc
Content-Type: application/json
Accept: application/json
X-Papaia-Studio-CSRF: <double-submit token>
Cookie: __Host-ty_session=...

{ "v": 1, "id": "r1", "app_id": "...", "app_slug": "purchase-requests", "version": "<release>",
  "method": "store.query", "params": { "table": "requests" } }
```

`app_id`, `app_slug` and `version` come exclusively from the shell's own state for the iframe,
as do the optional `frame` token and `confirm`, the confirmation of a write (section 4.9).
The gateway resolves the release from them and the session, and MUST re-validate everything,
including `params`; unlike the bridge, it MUST reject fields it does not know.
The fetch uses `credentials: same-origin`, `mode: same-origin`, `cache: no-store` and
`redirect: error` (a redirect is a login page or a proxy fault, never an answer).

Response body (any status): `{"ok": true, "result": ...}` or
`{"ok": false, "error": {"code", "message_key", "retry_after"?, "fields"?}}`. Without a valid envelope the
shell maps `401` to `session_expired`, `403` to `csrf_failed`, `413` to `payload_too_large`,
`429` to `rate_limited` (`Retry-After` seconds or HTTP date, default 1), `503` to `unavailable`
(`Retry-After` if present), a non-JSON `2xx` to `protocol_error` and everything else to
`transport_error`. A `Retry-After` header fills a missing `retry_after`.

## 6. Error codes

`message_key` is an i18n key for a plain-language message that never names resources the user
cannot see. `retry_after` is in seconds. Receivers MUST treat unknown codes as a generic failure.

`fields` (additive, at most 50 entries) names the entries papaia Flow did not accept:
`{field, rule, min?, max?}` with `rule` one of `required`, `type`, `range`, `length`, `date`,
`choice`, `unknown`, `invalid`. `field` is a name the app sent or the form of its task has; it is
empty for a rule about the whole input or about a field the app did not send. Entries never carry a
value or a text of Flow. The SDK exposes them as `PapaiaStudioError.fields` and drops malformed ones.

| Code | Origin | SDK class | Meaning |
|---|---|---|---|
| `killed` | gateway | `KilledError` | kill switch covers app, release, owner, connector, view or scope |
| `undeclared` | gateway | `ScopeMissingError` | scope not declared in the manifest |
| `unapproved` | gateway | `ScopeMissingError` | scope not approved for this release |
| `user_forbidden` | gateway | `ScopeMissingError` | the user lacks the downstream right |
| `author_ceiling` | gateway | `ScopeMissingError` | unreviewed release exceeds the author's rights |
| `data_class` | gateway | `ScopeMissingError` | data-class policy forbids the channel |
| `constraint` | gateway | `ScopeMissingError` | arguments violate a manifest constraint |
| `forbidden_or_not_found` | gateway | `ScopeMissingError` | no grant of the app table allows this operation to the user (`store.*`, table export); the answer does not say whether the right or the rows are missing. The envelope may carry `module_code` (`STUDIO-STORE-001`) |
| `rate_limited` | gateway, bridge | `RateLimitedError` | too many requests; honour `retry_after` |
| `quota_exceeded` | gateway | `QuotaError` | budget exhausted (LLM tokens; `gateway.storage_quota_exceeded`: the app's storage budget for entries or photos and files, ADR-0118) |
| `invalid_params` | gateway, bridge | `ValidationError` | malformed parameters |
| `schema_drift` | gateway | `PapaiaStudioError` | connector tool schema changed since pinning |
| `not_found` | gateway | `PapaiaStudioError` | resource does not exist or is not visible |
| `conflict` | gateway | `PapaiaStudioError` | concurrent modification |
| `session_expired` | transport | `PapaiaStudioError` | the shell session ended; the shell re-authenticates |
| `csrf_failed` | gateway, transport | `PapaiaStudioError` | the shell's double-submit token or origin check failed (HTTP 403); the shell reloads its session |
| `confirmation_required` | gateway | `PapaiaStudioError` | the person did not confirm a write into a connection, or another effect after a model answer, in the shell's dialog (cancelled, or the confirmation expired or was used); nothing was written or sent (section 4.9) |
| `unavailable` | gateway, transport | `PapaiaStudioError` | the platform cannot decide right now and fails closed (HTTP 503, for example stale kill switches); retry after `retry_after` if present |
| `method_not_allowed` | bridge | `BridgeError` | method unknown or disabled |
| `payload_too_large` | bridge, gateway | `BridgeError` | params above the size limit |
| `unsupported` | bridge | `BridgeError` | the shell does not offer this service |
| `timeout` | client, bridge | `BridgeError` | no answer in time |
| `cancelled` | client | `BridgeError` | the app aborted the call or closed the client |
| `media_cancelled` | shell | `MediaCancelledError` | the person closed the photo dialog without a photo |
| `not_embedded` | client | `BridgeError` | document is not framed by a shell |
| `protocol_error` | client, transport | `BridgeError` | handshake refused or malformed answer |
| `transport_error` | transport | `BridgeError` | network or upstream failure |
| `internal` | bridge | `PapaiaStudioError` | unexpected shell failure (details are not disclosed) |

## 7. Versioning and compatibility

- The protocol has a **major version** (the integer negotiated in the handshake). The SDK package
  follows SemVer; its major version changes when, and only when, its default protocol major
  changes or its public TypeScript API breaks.
- Within a major version, changes are **additive only**: new optional parameters, new result
  fields, new methods, new error codes, new events. Receivers MUST ignore unknown result fields
  and events and treat unknown error codes generically. The bridge forwards unknown parameter
  fields; the gateway rejects those it does not support with `invalid_params`, so an app built
  against a newer minor version fails loudly, never silently, on an older platform.
- **N-1:** a shell MUST support the current and the previous protocol major version. An app SDK
  SHOULD offer both while a migration is under way; the handshake picks the highest common one.
- Removing or changing the meaning of a message, method, parameter or error code requires a new
  major version and an ADR.
- An app declares the SDK range it was built for in its manifest (`spec.sdk: "^1.0"`); the
  platform SHOULD refuse to publish an app whose range it cannot serve.
- While the package is below 1.0.0 it already speaks protocol v1; the wire format above is
  stable, the TypeScript API may still change in minor releases.

## 8. Security considerations

- **Confused deputy.** App identity is never read from app messages (section 3.1). Effective
  rights are computed by the gateway (spec §5.3).
- **Port hijack.** A second hello, also from the real frame after a navigation, is ignored; the
  shell reloads an app by replacing the iframe and the bridge together. A hello without the
  frame nonce or from another bundle never gets a port.
- **Wildcard target origins.** Neither the prelude nor the SDK posts with target origin `"*"`
  when the platform facts are available; the shell origin comes from the app-host.
- **Foreign frames and extensions.** Window messages from any other source, or from a
  non-opaque origin, are ignored and reported as security events (without payload).
- **Denial of service.** Payload size, nesting depth, concurrency and id length are bounded on
  the shell side; the gateway applies its own rate limits.
- **Exfiltration.** Every egress channel (LLM, export, clipboard, external links) is a protocol
  method the shell or gateway can log, restrict or switch off. Download URLs never enter the
  sandbox. Browser channels outside the protocol are closed as listed in
  `docs/security/data-exfiltration.md`.
- **Logging.** Security events carry the event kind and, for known methods, the method name;
  for `blocked_api` the API name, for link events the host; never parameters, URLs or results
  (spec §7). Kinds: `foreign_source`, `foreign_origin`, `duplicate_handshake`,
  `handshake_mismatch`, `malformed_message`, `unsupported_protocol`, `method_not_allowed`,
  `payload_too_large`, `invalid_params`, `too_many_in_flight`, `request_rate`, `duplicate_id`,
  `replayed_id`, `blocked_api`, `link_blocked`, `link_opened`, `frame_navigation`.
