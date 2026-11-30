# Template: form-capture

Inspection checklist with a photo per check point, a typed signature and a PDF record (contract
§5 S6, [ADR-0042](../../docs/adr/0042-device-features-through-the-shell.md)). Suits equipment
inspections, damage reports and acceptance records on phones and tablets. The backlog called this
idea "form with PDF"; the template name follows the binding contract.

| | |
|---|---|
| Permissions | `store:inspections`, `store:findings`, `media:photo` (class `internal`), `export:pdf` |
| Store | `inspections` (class `internal`, column `signed_by` personal), `findings` (class `internal`, column `photo` of type `attachment`, at most 5 MiB) |
| Retention | 730 days (`metadata.retention_days`, required because of the personal column) |
| Risk tier as shipped | H (personal column); private reach |
| SDK calls | `user.me`, `store.query/insert`, `media.capturePhoto/read` (SDK 0.2), `export.create` (PDF form layout), `ui.setTitle` |

## How photos work

The app never gets camera access. `studio.media.capturePhoto()` asks the platform shell, which
opens its own dialog ("Take photo" or "Choose file"), scales the image, re-encodes it as JPEG
(which drops location and device data) and stores it as an attachment of this app. The app gets
an attachment id, shows the photo through `studio.media.read()` and stores the id in the
`attachment` column. The photo carries the class of the `media` permission: raise it to
`personal` when photos may show people (the review tier becomes H and the works council may need
to be informed).

On platforms before 0.2, `studio.media` does not exist. The template then hides the photo buttons
and says so; the rest of the form works.

## Signature

The inspector types their full name and confirms a statement; the time of signing is stored with
the record. There is deliberately no drawn signature: it adds data without adding legal weight.
If your process needs a qualified electronic signature, sign the downloaded PDF in your signature
system.

## PDF

"Download PDF" calls `export.create` with the form layout: one section per check point, the photos
as attachments. The platform renders an A4 PDF with a cover naming the app, its version, the time
of generation and the data class. Export label checks apply (ADR-0020): a PDF never carries data
above what the app may export.

## Sharing

Share the app like any other (reach, deep link `/a/form-capture`). A finished PDF can be
downloaded, or sent through an outbound mail target the administrators configured (see
`docs/guides/outbound-mail-and-workflows.md`); the app never chooses addresses.

## Adapting

- Change the check points in `POINTS` and the `point.*` messages (both languages).
- Keep names of other people out of the notes; the note column is not marked personal.
- For a damage report, replace the result choices and add a `reported_by` column marked personal.
