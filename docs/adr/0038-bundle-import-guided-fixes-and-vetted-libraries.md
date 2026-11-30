---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: workshop simulations (five of five asked for upload); ADR-0007, ADR-0025; spec §12
informed: authors, reviewers
---

# Apps can be uploaded as a folder or ZIP, with guided fixes and a list of vetted libraries

## Context and problem statement

People generate apps with chat assistants and end up with a folder or one HTML file. In release
0.1 the only way in was the CLI or pasting file by file. Typical generated code also fails the
platform's rules: inline scripts, scripts from a CDN, `fetch`, `innerHTML` (which Trusted Types
blocks at run time without any check finding) and browser storage.

## Decision drivers

- Business users must get an app in without a terminal.
- Checks stay authoritative; an upload must never bypass them.
- Automatic changes only where they are provably safe and reviewable as a diff.
- Charts and UI helpers that are known to work in the sandbox.

## Considered options

1. Server-side import into a draft (ZIP or multipart folder), the normal check pipeline, fix hints
   with automatic fixes for a small closed set of patterns, and a hash-pinned list of vetted
   libraries that the checks recognise.
2. A client-side converter in the console that rewrites code before upload.
3. Relax the sandbox for uploaded apps.

## Decision outcome

Chosen option 1. Imports are ordinary commits (`via = upload`) with strict archive limits (size,
entries, compression ratio, paths, symlinks, encryption). Missing manifests are generated as
private apps without permissions. A new check `js.inner_html` reports HTML-from-string sinks. The
fix engine in the core is pure and deterministic; automatic fixes (inline script extraction,
vetted-library rewrite, `textContent` for literal strings) are applied only on the author's click
and produce a second commit with a visible diff; everything else gets a guided hint with a snippet.
Vetted libraries are listed with version, licence and SHA-384 per file; matching files are exempt
from pattern findings, a mismatch under a vetted path blocks. Runtime protection is unchanged.
A prompt pack gives any chat assistant the rules up front.

### Consequences

- Good, because business users can upload and get plain-language help per finding.
- Good, because vetted libraries remove false positives (a library containing `fetch(`) without
  weakening the sandbox.
- Bad, because the vetted list needs maintenance (updates, re-hashing, sandbox test).
- Neutral, because option 3 was never acceptable.

### Confirmation

Core tests per automatic fix (finding disappears, idempotent), import abuse tests (zip bomb,
traversal), the vetted-library sandbox suite, and a full-stack upload test.

## More information

Contract §4 M5 and §5 S3.
