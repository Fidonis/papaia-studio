---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: design review (RF-02), data protection officer role
---

# Uploads are private and expiring; sharing only via a data-owner view

## Context and problem statement

Q1 builders may upload their own files (spreadsheets, CSV). If an uploaded file could be shared
after the uploader labels it, an ERP export uploaded as XLSX and self-labelled `internal` would
bypass data owners, views, k-minimum and data classes — the same shadow IT as before, now with
the platform's seal. Column detection (names, IBANs) cannot recognise revenue per customer,
conditions or personnel numbers without names.

## Decision drivers

- Fast start for private use.
- No bypass of data owners and classification for shared data.
- Storage limitation (Art. 5(1)(e) GDPR).

## Considered options

1. Self-classification at upload; sharing from Q2 after review
2. Uploads private and expiring; sharing only after a data owner turns the file into a classified
   view ("view from file")
3. No uploads at all

## Decision outcome

Chosen option: **2**.

- Uploads are visible only to the uploader's private apps, count against quota, expire after
  `PAPAIA_STUDIO_UPLOAD_TTL_DAYS` (default 30).
- Column detection warns; Art. 9 patterns block.
- A data owner can convert an uploaded file into a *view from file* with class, purpose, retention
  and version (DAT-10, 0.2). Only views are shareable.
- Uploads never contribute data to apps with reach beyond private.

### Consequences

- Good, because the upload path no longer bypasses governance.
- Good, because private experimentation stays frictionless.
- Bad, because teams that want to share a spreadsheet need a data owner; the console explains this
  and offers a request.
- Neutral, because the 0.1 release ships without view-from-file; until 0.2, sharing upload data
  requires an administrator-defined file-backed view.

### Confirmation

Gateway and control-plane tests: an app with reach > private cannot read upload tables; expired
uploads are deleted; Art. 9 pattern detection blocks.

## More information

Requirements PRIV-08, DAT-10; attack A21 in the threat model.
