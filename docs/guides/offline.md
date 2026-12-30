# Offline use on mobile devices: what works and what does not

Service technicians and drivers lose the connection in basements, halls and on the road. Release
0.2 supports **one** offline case honestly: entering new records that are sent later (contract §6
C2, [ADR-0042](../adr/0042-device-features-through-the-shell.md),
[ADR-0057](../adr/0057-photo-capture-and-offline-queue-in-the-shell.md)). Everything else needs a
connection.

## What works

| Works offline | Condition |
|---|---|
| Reloading the console shell, also from the start screen (installable web app) | The device was online once; the shell's service worker caches only the console's static files, never data, answers of the platform or app bundles. Without a connection the shell then says that the platform cannot be reached. Before the first visit, or after the browser's storage was cleared, a static offline page (`/offline.html`, cached at install) explains the situation in German and English instead of the browser's error page (ADR-0063) |
| **Adding** rows to an app table while the app is open | The app declares the table in `spec.offline.tables`, the table's class is at most the preset's `offline_max_class` (at most `internal`), and nothing the app has read in this frame is above `internal` |
| **Handing entries over** to a process of papaia Flow | The process waits with the entry and starts when the entry is stored, once. In an app that uses a model the entry is stored and the person hands it over in the app, because Studio asks first there |
| Sending the queued rows | Automatically, once the device is online **and the same person** is signed in |

## What does not work

| Does not work offline | Why |
|---|---|
| Reading data (lists, views, documents) | Data on a lost device is a data leak; the platform does not cache answers |
| Changing or deleting rows | Conflicts with other people's changes cannot be resolved safely without the server |
| Opening an app that was not open before the connection dropped | App bundles are not cached |
| Personal, employee or confidential data | Above `internal` nothing is queued (floor) |
| Kiosk devices | Shared terminals must never hold one person's data for the next (refused) |
| Photos | Taken by the shell and uploaded at once; not queued in 0.2 |
| Mixing data | Once an app has read anything above `internal` in its frame, new rows are not queued either; the app gets the usual network error |

These limits are in the deferred register; offline reads, changes and deletes are not planned
without a data protection concept for lost devices.

## What the person sees

- While the device is offline or entries wait, the header and the app's frame bar show a button
  such as "1 entry waiting to be sent". Screen readers announce changes politely.
- An entry sent while the platform is being updated is kept in the same way, although the device is
  online, and goes out by itself afterwards.
- The button opens a dialog that starts with what does not work (apps cannot be opened or
  reloaded), then this page's limits in short, "Send now" and "Discard entries".
- Catalog cards say "Needs a connection" while the device is offline. Kiosk devices, which have no
  queue, still show "No connection" in the header.
- An attempt without an answer for 20 seconds counts as a lost connection, also when the device believes it
  is online.
- When entries are sent, a short notice confirms it. A second one says how many of them are stored but not handed
  over to their process. When entries are discarded, a notice says how
  many and why: older than 72 hours, refused by the platform, app stopped, another person's entries,
  or signed out.

## How the queue protects data

- Each queued entry is encrypted with AES-GCM using a key the browser cannot export, kept in the
  shell's own storage (IndexedDB of the console origin, never the app frame, which has no storage
  at all). The entry's id, person, app, table, time and class are bound to the ciphertext: editing
  them in storage makes the entry unreadable instead of sending it elsewhere.
- Entries are tagged with a keyed hash of the person's identifier (`person_tag` of the session) and
  sent only in a session of that person. When another person signs in on the device, the previous
  person's entries are discarded unsent. Signing out discards every entry on the device.
- Entries older than **72 hours** are discarded, with a notice to the person.
- Each insert into an offline table gets a unique id **before** the first attempt. The shell sends
  it with the online call too (`idempotency_key`) and keeps it when it queues the entry
  (`offline.entry_id` on the replay). The gateway writes a receipt per app and id in the same
  database transaction as the rows (`gateway.offline_receipts`, kept seven days): a second
  delivery, online or replayed, gets the first delivery's ids and stores nothing. A receipt for
  different rows under the same id is refused.
- Every queued insert is checked when it arrives exactly like an online insert (permission, class,
  emergency stop). It also carries the class of the frame that queued it, so the row is never
  labelled lower than an online insert from that frame would be. An app switched off in the
  meantime gets nothing, and the shell discards all of that app's entries.
- Sending is retried when the browser reports a connection, every 30 seconds while entries wait,
  and on "Send now". Network errors and a busy platform keep the entries; refusals discard them.

What it does **not** protect against: someone who uses the unlocked device and browser profile
while the person is signed in. Lock screens and device management stay necessary.

If the connection drops after the platform stored a row but before its answer arrived, the shell
cannot tell and queues the row; because the queued entry carries the id of the first attempt, the
replay is recognised and the row is stored only once. The app sees `queued: true` in that case
even though the row already exists; the ids of the replay's answer are those of the stored row.

## What is stored on the phone

This is everything papaia Studio leaves in the browser of a device, also when an app was added to the
start screen. The app's own frame has no storage at all (sandbox, ADR-0003); nothing below comes from it.

| Where | What | Data of apps? | When it goes |
|---|---|---|---|
| IndexedDB of the console origin, `offline-queue` | New entries of tables an app declares for offline use, at most class `internal`, encrypted (see above) | Yes, only these entries | When sent, after 72 hours, when another person signs in, when signing out |
| IndexedDB, `offline-keys` | The device key of the queue; a script cannot export it | No | Stays; without entries it opens nothing |
| Cache Storage of the console origin | The service worker's static files: the console's script and style files, the kit stylesheet, symbols, `config.json` (addresses of the platform, no person) and the offline page | No: documents, answers of the platform and app bundles are never put into it | Signing out empties it; the offline page is kept again right after |
| HTTP cache of the browser | Files the browser keeps on its own; answers with data are `no-store` | No | Signing out asks the browser to drop it (`Clear-Site-Data: "cache"`) |
| `localStorage` (`papaia-studio.*`) | Conveniences: hidden columns of a table, whether the tour was seen (with the identifier of the sign-in, no name) | No | Stays; the browser's settings remove it |
| `localStorage`, `submit.resume` | Builder only: the step of the submit dialog during a fresh sign-in, at most 15 minutes | No | When signing out |
| Cookies | The session (`HttpOnly`) and its CSRF token; appearance and side bar of the frame (`pk_ui`, `pk_sidebar`) | No; the session cookie is only a reference | Session and token when signing out or when the session ends; the others stay |

The offline cache therefore follows the data classes by holding no data: what an app shows is read
from the platform each time and is gone when the page is closed. Only the queue holds entries, and only
up to the preset's `offline_max_class`.

Signing out happens in the frame's menu, or with "Switch person" at a shared terminal. Both empty the
queue and the Cache Storage before the session ends. An app on the start screen starts at its own
address again and asks for the sign-in there.

## For app authors

In the builder: the switch **Record without a connection too** in the settings of a form. In the
manifest:

```yaml
spec:
  permissions:
    - kind: store
      tables: [handovers]
  store:
    tables:
      - name: handovers
        class: internal
        columns: [...]
  offline:
    tables: [handovers]     # insert only
```

- The check `manifest.offline_class_too_high` rejects a declaration above the preset's limit.
- `offline:<table>` is a capability: it appears in the capability diff and in the review.
- When an insert was queued, tell the person ("saved on this device, will be sent automatically"),
  not "saved". The template [`shift-checklist`](../../templates/shift-checklist/) shows the pattern.
- Refusals arrive later: a queued insert that the gateway refuses (for example
  `offline_not_allowed`) is reported to the person in the shell when the queue is flushed.
- `studio.store.insert()` resolves with `{ids: [], queued: true}` for a queued row: there is no
  row id yet. Do not use the result as proof that the row exists.
