---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0023, ADR-0042, ADR-0057, ADR-0061, ADR-0103
informed: authors, reviewers, administrators, information security officers
---

# Files people pick in an app are checked by content, scanned when a scanner is set up and served only as downloads

## Context and problem statement

Apps keep entries in their store and photos beside them (ADR-0057). Many cases need more: the
delivery note as a PDF, an offer as a Word document, a price list as a spreadsheet, a CSV export of
another system. Until now an app designer had no safe way to keep such a file. A file from a
person's device is untrusted input: it can carry macros, scripts, embedded programs, archive tricks
or markup that a browser would run, and its name and the type the browser reports say nothing about
its content.

## Decision drivers

- An app never reaches the device's file system; the shell chooses the file (ADR-0042).
- Only the platform decides what a file is, by its content.
- Formats with active content are refused, not cleaned; pictures are re-encoded without metadata.
- A scanner is optional, but where it is configured, a file is readable only after it answered
  "clean", and a scanner that does not answer stops uploads (fail closed). The security profile
  `kritis` takes no file without a scanner.
- A stored file is never rendered in the app or on the shell origin as an active document.
- Rights, information flow labels, retention and deletion follow the entry, as for photos.
- No new service in the default stack; no new dependency beyond what the lock already carries.

## Considered options

1. Content checks in the gateway, optional ClamAV through clamd's INSTREAM protocol, files in the
   existing attachment table beside photos.
2. A separate file service with its own storage and a sandboxed conversion step (for example to PDF/A).
3. Accept any file and rely on a scanner alone.

## Decision outcome

Chosen option 1. It keeps one place for attachments, one set of rights and one deletion path, and it
adds nothing to the default stack. Option 2 brings a converter with a large attack surface of its own
and a service to operate; it may follow for formats that cannot be checked safely. Option 3 trusts a
signature list with a decision it cannot make: a macro document without a known signature is not
"clean".

### Permission and SDK

The manifest declares `{kind: media, capture: [file], class: <class>}` (scope `media:file`). The
class is the least label of every stored file; the frame's label joins it. The block builder offers
the field type "Datei"/"File" beside "Foto"/"Photo" and derives the permission from the screens.

- `studio.files.pick()` asks the shell to open its own file dialog. The shell uploads the file to
  `POST /gw/v1/files` and the app receives `{attachmentId, name, bytes, mime, status}`.
- `studio.files.info(id)` reads the same fields again (status after a scan).
- `studio.files.open(id)` gives the shell a one-time, session-bound download URL, as for an export;
  the app learns only name, size and type. Kiosk sessions open files only where the kiosk allows
  exports.

### Content checks (`papaia_studio_gateway.file_safety`)

The type comes from the first bytes, never from the name or the browser:

| Kind | Accepted | Refused |
|---|---|---|
| PDF | `%PDF-` at offset 0, `%%EOF` near the end | `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile(s)`, `/RichMedia`, `/GoToE`, `/ImportData`, `/SubmitForm`, `/XFA`, `/Encrypt`; names are read with `#xx` escapes resolved, outside stream bodies, and inside object streams (Flate only, at most 64 MiB inflated; other filters in object streams are refused) |
| Picture | PNG, JPEG, WebP | GIF, BMP, TIFF, SVG; pictures above 50 megapixels or 12,000 pixels on a side; decompression bombs. Accepted pictures are decoded and saved again (first frame, orientation applied, no EXIF, GPS, comments or text chunks) and are the only kind served inline |
| Text | UTF-8, else Windows-1252; CSV detected by a consistent separator; stored as UTF-8 | NUL and control characters, undefined bytes, markup (`<html`, `<script`, `<svg`, `<?xml`, `<!doctype`, `javascript:`, a leading `<` and similar) |
| Office | DOCX, XLSX, PPTX (exactly one main part) | macro and ActiveX content types, `vbaProject.bin`, OLE objects, external relationships other than hyperlinks (remote templates, linked objects), DDE fields and formulas, `DOCTYPE`/`ENTITY` in parts, nested documents other than DOCX/XLSX/PPTX (checked recursively, two levels), legacy binary Office files |

Every ZIP container is read entry by entry against a budget: at most 5,000 entries, 256 MiB
unpacked, a ratio of 100 above 16 MiB, no encrypted entries, no duplicate names, no absolute paths,
`..`, backslashes, drive letters or control characters in names. Every entry is decompressed, so a
bomb is found where it is, not where the central directory says. Names are cleaned (no folders, no
control or bidirectional characters, at most 200 characters) and the download name always ends in
the extension of the detected type.

The largest file is `PAPAIA_STUDIO_FILE_MAX_BYTES` (default 20 MiB, at most 64 MiB). Photos keep
their own path and limits.

### Scanner

`PAPAIA_STUDIO_CLAMAV_URL` names a clamd. The gateway streams the checked file with INSTREAM. Only
the exact answer `stream: OK` is clean; `… FOUND` refuses the file, deletes it, and records the
security event `file_infected` (severity warn, with the signature, the type and the size, without
the name); every other answer, a timeout or a refused connection refuses the upload with
`file_scanner_unavailable`. While the scan runs the file is stored as `pending` and is neither read
nor handed out. The opt-in overlay `deploy/compose/docker-compose.clamav.yml` runs the official
ClamAV image, pinned by digest, on an internal network. With the security profile `kritis` and no
scanner, every upload is refused with `file_scanner_required`; it is a runtime refusal, not a start
finding, so an installation without apps that keep files runs as before.

Transport and size (amended 31 December 2026 after the internal security review): clamd speaks
plain TCP, so the control for the link is the network. The overlay gives clamd no published port and
an `internal` network it shares with the gateway only (`deploy/tests/test_compose_clamav.py`); in
Kubernetes a NetworkPolicy does the same. Where the link has to cross a network that is not trusted,
`tls://host:port` connects with TLS to a terminating proxy in front of clamd (for example stunnel),
verified against `PAPAIA_STUDIO_CLAMAV_TLS_CA_FILE`, optionally with a client certificate. clamd
answers a stream above its `StreamMaxLength` with `INSTREAM size limit exceeded` and hangs up, often
while the gateway is still sending; the gateway reads the answer that is already there and refuses
the file as `file_too_large`, and a hang-up without an answer as `file_scanner_unavailable`. Neither
lets a file through. The overlay keeps all clamd limits at the gateway's highest file size (64 MiB)
with `AlertExceedsMax` on.

### Serving

`GET /gw/v1/files/{id}` and the export download send the type found from the content,
`Content-Disposition: attachment` (inline only for re-encoded pictures), `X-Content-Type-Options:
nosniff`, `Cache-Control: no-store`, `Content-Security-Policy: sandbox; default-src 'none'` and
`Cross-Origin-Resource-Policy: same-origin`. Reading a file raises the frame's label to the file's
label.

### Rights, retention and deletion

A file id is held by an entry's `attachment` column; reading it needs the right to read that entry,
like a photo. Deleting entries deletes the files no other entry holds. Retention deletes them with
the entries. Pending files older than an hour and files never saved into an entry older than a day
are removed by the purge job.

### Security sheet

The app's security sheet names that the app keeps files, their class, the permitted kinds, the
largest file, whether a scanner is set up and required, and the retention. The gateway reports its
file settings to the control plane (`PUT /internal/v1/tenants/{tenant}/file-safety`) with its usage
report; an older control plane answers 404 and the sheet says "not reported yet".

### Consequences

- Good: app designers keep the documents their case needs, with the same rights and deletion as
  entries, and the information security officer can read the rules on the sheet.
- Good: no new service in the default stack; the scanner is one overlay.
- Bad: content checks cannot see harmful content in a permitted format: a phishing link in a PDF, a
  formula in a CSV that a spreadsheet runs when opened (CSV injection), an exploit for a bug in a
  PDF or picture reader, or new malware without a signature. Downloads stay attachments for that
  reason, and the person's own endpoint protection still matters.
- Bad: legitimate files are refused: PDF forms with XFA or submit actions, password-protected
  documents, macro workbooks, GIFs. The refusal names the reason.
- Bad: clamd speaks plain TCP; it must stay on an internal network, or be reached through a
  TLS-terminating proxy (`tls://`).
- Neutral: a file replaced in an entry stays until retention removes it (only files never saved are
  purged early).

### Confirmation

`services/gateway/tests/test_file_safety.py` builds a fixture for every refusal rule in the test
itself (no real malware; EICAR only against a fake clamd). `test_files.py` covers upload, refusals,
scanner verdicts, the `kritis` rule, labels, downloads and deletion; the control plane tests cover
the sheet and the report route.
