---
status: accepted
date: 2026-11-16
decision-makers: papaia Studio maintainers
consulted: ADR-0003 (sandboxed iframe bridge), ADR-0025 (browser exfiltration defences), ADR-0030 (frames), ADR-0031 (shell-side flow guard), ADR-0042 (device features through the shell), ADR-0048 (console deferrals), ADR-0051 (gateway choices, items 9 and 11), release 0.2 contract §5 S6 and §6 C2
informed: console, SDK, gateway, control-plane and deploy maintainers
---

# Photo capture and the offline queue in the shell: implementation choices

## Context and problem statement

ADR-0042 decided that the camera and the offline queue belong to the shell, never to the app
frame. ADR-0048 deferred both in the console because the SDK bridge had no hooks for them and the
shell headers still denied the camera and every worker. The gateway already had the photo routes
and idempotent offline inserts (ADR-0051). This record fixes the remaining choices: the bridge
surface, how labels survive the trip through the shell, how the queue knows whose entries it
holds, and which headers change.

## Decision drivers

- The app frame stays exactly as it is: sandbox without `allow-same-origin`, `allow` with
  `camera 'none'`, the app-host CSP and Permissions-Policy unchanged, no worker and no storage.
- A photo or a queued row must never carry a lower label than the frame that produced it.
- Nothing personal in clear text on the device; nothing of one person sent in another person's
  session.
- Honest limits, written where people read them.

## Decision outcome

**Bridge (SDK 0.2.0).** Two methods: `media.capture` is a shell method (the bridge calls the new
`BridgeHost.capturePhoto(request, signal)` hook and maps its outcome `captured | cancelled |
refused`), `media.read` is a gateway method. A cancelled dialog answers `media_cancelled`;
refusal codes outside the protocol list become `internal`; a `killed` refusal also fires
`onKilled`. Shell methods now get the call's own abort signal instead of the transport timeout,
so a person may take minutes in the dialog. `store.insert` passes `queued: true` through. The
PDF `form` layout of `export.create` (sections, fields, attachment ids) is validated in the bridge.
The SDK decodes the photo's base64 itself instead of calling `atob`, because the platform's code
checks warn about `atob` in every app that vendors the SDK.

**Photo capture in the console.** The runner answers `capturePhoto` only when the launch grants
`media:photo` and names the `media` class (new `LaunchOut.media_class`); otherwise it refuses with
`undeclared` without opening anything. The dialog offers the live camera (`getUserMedia`, rear
camera preferred, no audio) and a file input (`accept="image/*" capture="environment"`); Firefox
and WebKit on desktops without a camera use the file input. Whatever the source, the shell decodes
the image with orientation applied, scales the longest edge to the requested 640 to 4096 pixels
(default 2048), re-encodes it as JPEG 0.85 and checks the JPEG signature; a canvas holds no
metadata, so EXIF, GPS and comments are gone before upload. The preview is drawn on a canvas, so
the shell CSP keeps `img-src 'self' data:` without `blob:`. The upload goes to
`POST /gw/v1/attachments` with the frame token in a header; network trouble keeps the dialog open
for a retry, a refusal is passed to the app.

**Photo labels.** The gateway stored a photo with the `media` class only. It now stores the join
of the frame's label and that class, like a store insert: a frame that has read personal data
cannot launder it into an `internal` photo.

**Offline queue.**

- Where: IndexedDB of the shell origin (`papaia-studio-shell`, store `offline-queue`), never the
  app frame, which has an opaque origin and no storage.
- What: only `store.insert` into tables of `spec.offline.tables` (new
  `LaunchOut.offline_tables`), only while the shell's bound of the frame label (ADR-0031) is at or
  below `internal`, never in kiosk sessions. Reads, updates and deletes are out of scope.
- When: when the browser reports offline, or when the call fails with `transport_error`. The app
  receives `{ids: [], queued: true}`.
- How: rows are encrypted with AES-GCM under a non-extractable key kept in IndexedDB; entry id,
  person, app, release, table, time and label are bound as additional authenticated data.
- Whose: each entry is tagged with `person_tag`, a new field of the session answer: a keyed hash of
  tenant and subject (the access log's argument hash, 32 hex characters), never the subject itself.
- Replay: on the `online` event, at start, every 30 seconds while entries wait, and on "Send now".
  Each entry is sent in a fresh frame of its release with `offline: {entry_id, queued_at, label}`.
- Label on replay: the gateway joins the sent `label` into the row label and refuses it above the
  preset's `offline_max_class` (`offline_not_allowed`), so a replay in a fresh frame cannot lower
  the label either.
- Discarding: entries of another person (session change), entries older than 72 hours, entries
  the gateway refuses, all entries of an app under a kill switch (answer `killed`, or the runner's
  kill notice), and everything on sign-out. The person is told how many and why; the rows are
  never shown again. Network errors, `unavailable`, `rate_limited` and session problems keep the
  entries.
- Visible: a status button in the header and the frame bar (`role="status"`), with a dialog that
  explains what the encryption protects against and what not, "Send now" and "Discard entries".

**Shell headers.** On the shell only: `worker-src 'self'` and `Permissions-Policy camera=(self)`,
in the console nginx and in the Compose proxy's fallback. The app iframe's `allow` attribute and
the app-host headers are unchanged. The shell service worker (`/sw.js`) caches the entry document,
the content-hashed `/assets/`, the theme script, the icon, the web app manifest and `config.json`;
it never touches `/gw/`, `/api/`, non-GET requests or other origins. It is registered in
production builds only.

### Consequences

- Good, because the sandbox, the app CSP and the label model are unchanged, and the exfiltration
  suite now proves that the frame gets no camera even when the shell origin may use it.
- Good, because a replayed or photographed record is never labelled below its frame.
- Bad, because a row whose answer was lost after the gateway stored it is queued again without an
  entry id on the first attempt and may arrive twice; sending every insert with an entry id would
  subject online inserts to the offline ceiling and mark them offline in the decision log.
- Bad, because apps cannot start without a connection: bundles live on the app-host origin, which
  the shell worker cannot cache. The queue covers a connection lost while an app is open.
- Neutral, because someone using the unlocked device can still make the shell send the entries;
  the guide says so.

### Confirmation

- SDK: `packages/sdk/test/media.test.ts`.
- Console: `apps/console/test/device/*`.
- Gateway: `test_attachments.py`, including the frame-label join, and `test_auth.py` (person tag).
- Control plane: `test_runner_status.py`, covering the launch fields.
- Deploy: `deploy/tests/test_console_headers.py`, which pins `camera=(self)` on the shell and
  checks that the app frame never gets the camera.
- Playwright:
  - `full-stack/ui-photo.spec.ts`: Chromium with a fake camera, Firefox and WebKit through the
    file input with a GPS-tagged JPEG.
  - `full-stack/ui-offline.spec.ts`: offline emulation in all three engines.
  - The exfiltration suite's camera fixture.
  - `templates.spec.ts` for `form-capture`.

## More information

`docs/guides/offline.md`, `docs/guides/builder.md` (photos), `packages/sdk/PROTOCOL.md` §4.6 and
§4.7, `docs/security/data-exfiltration.md`.

## Amendment 2026-11-16: idempotent offline inserts end to end

The consequence above ("a row whose answer was lost after the gateway stored it ... may arrive
twice") is closed:

- The shell's transport wrapper chooses the queue entry id **before** the first attempt of every
  insert into an offline table and sends it with the online call as `idempotency_key`. If the call
  fails with `transport_error`, the entry is queued under that same id, and the replay sends it as
  `offline.entry_id`.
- `idempotency_key` is a separate field, not the `offline` block: online inserts stay ordinary
  inserts (no `offline_max_class` ceiling, not marked offline in the decision log), which was the
  reason the first version sent no id online.
- The gateway writes the receipt (`gateway.offline_receipts`, primary key tenant, app, entry id)
  in the **same transaction** as the rows (`AppStore.insert_once`). The earlier claim-then-insert
  in two transactions could lose a row on a crash between them, and a concurrent second delivery
  saw the claim before the rows existed. A conflicting delivery now waits on the primary key and
  then answers with the stored ids and `duplicate: true`.
- Migration 6 adds `ids` (answered again) and `rows_digest` (the same id for other rows is
  `invalid_params`). Receipts are kept seven days (purged by the maintenance job), longer than
  the 72-hour queue.
- The bridge refuses `store.insert` params other than `table` and `rows`, so an app can set
  neither the key nor the offline marker.

Confirmation: gateway `test_release02_postgres.py` (online attempt then replay, five concurrent
deliveries, key reuse refused, retention), console `test/device/offlineQueue.test.ts`, SDK
`test/bridge.security.test.ts`.

## Amendment 2026-12-25: entries with a process, and who reads a photo

[ADR-0104](0104-entries-handed-over-to-a-process.md): an insert may carry a `process` with a key of its own. The
shell uses that key as the entry id and queues the process, encrypted, with the row. An attempt without an answer for
20 seconds is queued as well. A photo is readable for the person who took it and for whoever may read a row that
holds it, no longer for every user of the app who knows its id.
