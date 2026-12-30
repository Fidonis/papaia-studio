# Files in apps

An app can keep files people pick: a delivery note as a PDF, an offer as a Word document, a price
list as a spreadsheet, a CSV from another system. The platform checks every file before it is stored
and hands it out only as a download. The decision and its limits are in
[ADR-0117](../adr/0117-file-attachments-checked-by-content-and-scanned.md). German:
[de/dateien.md](de/dateien.md).

## In the builder

Add a field of the type **File** to a table. Where a form shows the field, people pick a file; lists
and entries show its name, size and state, and **Download** once it is checked. The builder adds the
permission `{kind: media, capture: [file], class}` with the class of the table. A file field cannot
be handed over to a workflow, used as a document field or filled from an import file; give the
workflow **Link to the entry** instead.

## In code

```ts
const file = await studio.files.pick();          // the platform's own dialog
await studio.store.insert("receipts", { receipt: file.attachmentId, note });

const info = await studio.files.info(file.attachmentId);   // status after a scan
await studio.files.open(file.attachmentId);                // the browser downloads it
```

- The manifest needs `{kind: media, capture: [file], class: <class>}` and the store column the type
  `attachment`.
- `pick()` returns `{attachmentId, name, bytes, mime, status}`. Cancelling is `MediaCancelledError`,
  a normal outcome.
- `status` is `pending` while a malware scanner reads the file and `clean` afterwards. Only clean
  files open or attach to mail.
- Never show a file inside the app. `files.open` makes the shell download it; the app gets name, size
  and type only.

## What the platform accepts

The type is decided from the content, never from the name:

| Kind | Accepted | Refused |
|---|---|---|
| PDF | Documents without active content | JavaScript, launch actions, embedded files, multimedia, XFA and submit forms, password protection |
| Pictures | PNG, JPEG, WebP; saved again without location, camera data and comments | GIF, BMP, TIFF, SVG, very large pictures |
| Text | Plain text and CSV (UTF-8 or Windows-1252; stored as UTF-8) | HTML, XML, scripts, binary content |
| Office | Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`) | Macros (`.docm`, `.xlsm`, ...), ActiveX, embedded objects other than Office documents, remote templates and links, DDE, password protection, old `.doc`/`.xls`/`.ppt` |

Archives with tricks (very many entries, very high compression, odd names) are refused. The largest
file is 20 MB unless the administrators set another limit. A refusal names its reason, and the dialog
stays open so the person can pick another file.

## Scanner

When the administrators set up a malware scanner, every file is scanned before it is stored. A file
with a finding is refused and not stored, and the administrators see a security event. If the
scanner does not answer, uploads stop until it does. With the security profile `kritis`, files are
only taken with a scanner. The app's security sheet says whether a scanner is set up.

## Storage budget

Photos and files count against the app's storage budget (1 GB per app unless the administrators set
another, [ADR-0118](../adr/0118-storage-budgets-per-app.md)). A full app refuses new files with
`quota_exceeded` (`storage_quota_exceeded`); the dialog says so and stays open.

## Rights, retention and deletion

A file belongs to the entry that holds it: whoever may read the entry may read the file, at the
class of the permission or higher. Deleting the entry deletes the file; retention removes both.
Files that were picked but never saved into an entry are removed after one day.

## What the checks cannot catch

The checks refuse active content; they cannot judge what a permitted file says. A PDF can still carry
a phishing link, a CSV can contain a formula that a spreadsheet runs when it is opened, a reader
program can have a bug, and new malware has no signature yet. Treat files from others with the usual
care, and keep the endpoint protection of your devices current.
