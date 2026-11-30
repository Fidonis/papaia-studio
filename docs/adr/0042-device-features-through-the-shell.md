---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0003, ADR-0010, ADR-0020, ADR-0025; workshop simulations (photo capture four of five, shared terminals two of five, offline two of five)
informed: console and SDK maintainers, operators
---

# Camera capture, kiosk sessions and the offline queue are shell features, never app-frame permissions

## Context and problem statement

Forms need photos, shared terminals need fast and safe person switching, and field staff ask for
offline use. Each of these is a powerful browser capability. The app frame is an opaque-origin
sandbox with every powerful feature denied, and that must not change: app code is untrusted.

## Decision drivers

- App code never gets camera, storage or network access.
- Every byte that enters or leaves an app still crosses the bridge and the label checks.
- The next person at a shared device never sees the previous person's work.
- Honest limits where the browser cannot protect data.

## Considered options

1. Mediate through the shell: the shell owns capture dialogs, device sessions and the offline
   queue; apps get opaque handles and SDK calls.
2. Grant `camera` and storage to app frames under a manifest permission.
3. Do not offer these features.

## Decision outcome

Chosen option 1.

- **Camera.** `studio.media.capturePhoto()` asks the shell, which shows its own dialog (live
  preview or file chooser), scales and re-encodes the image (dropping EXIF data such as location)
  and uploads it to the gateway. The app receives an attachment id; reading the bytes back raises
  the frame label. The manifest declares `media:photo` with a class; attachments carry that label
  into store rows, exports and mail.
- **Kiosk.** An administrator registers a device and enrols it with a one-time code; the device
  holds an HttpOnly cookie. Every sign-in on it forces a fresh IdP login (badge, NFC or smart card
  are IdP authenticators), sessions are short and limited to allowed apps, export, clipboard,
  links and egress are off by default, and idle expiry is enforced on the server.
- **Offline.** An installable shell caches only static console assets. Only inserts into store
  tables an app declares for offline use, at class `internal` or below, are queued, encrypted with
  a non-extractable key and flushed only for the same person. This protects against copying the
  browser's files, not against someone using the unlocked device; the documentation says so.

### Consequences

- Good, because the sandbox and the label model stay unchanged.
- Bad, because the shell grows; each feature needs its own accessibility and security tests.
- Neutral, because offline reads, updates and deletes are deferred.

### Confirmation

Full-stack tests for capture (EXIF removed, frame still without camera), kiosk switching and idle
expiry, and the offline queue; gateway tests for attachment labels and idempotent offline inserts.

## More information

Contract §5 S6, S9 and §6 C2.
