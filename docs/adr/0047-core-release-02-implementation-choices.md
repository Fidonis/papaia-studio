---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0033 (release contract), ADR-0037 (size profiles), ADR-0038 (import, fixes, vetted libraries), ADR-0039 (identity modes), ADR-0045, ADR-0046; release 0.2 contract §2, §4 M4/M5/M9, §5 S1/S3/S4/S8/S11, KM-2
informed: control-plane, gateway, console and docs-templates builders
---

# Release 0.2 in the core, CLI and builder: choices the contract left open

## Context and problem statement

The release 0.2 contract fixes the shared vocabulary of the core (fields, codes, messages) but
leaves several behaviours open: what a disabled works council means for approvals, which files in
a vetted-library folder count as tampering, how fixes are identified and applied, how the prompt
pack reaches a container without the repository, and where the context-verifier vectors come from.
Each choice below is binding for the other builders because they call these functions.

## Decision drivers

- Fail closed: an unclear case blocks or raises a class, it never widens access.
- One implementation per rule, shared by control plane, CLI and builder server.
- Profiles change effort, never protection (ADR-0037).

## Decision outcome

**Works council off (M9).** With `works_council.enabled: false` no works-council approval is
routed (`ApproverRole` route `not_required`); forbidden purposes stay blocked first. The built-in
`midsize` preset now has the works council disabled; `codetermined` and `large` enable it.
`preset_for_profile("midsize", works_council_present=True)` returns `codetermined`.

**New approver role.** `ApproverRole.PEER` ("peer") serves the small and professional profiles
(tier T reviewed by any qualified colleague who is not the author).

**Vetted libraries (S3).** A file under `vendor/<name>@<version>/` of a listed library is exempt
from *all* content scans when its SHA-384 matches, not only from `js.*`: the copy is byte-identical
to the reviewed file. Any other file in such a folder is `dependency.vetted_hash_mismatch` (block)
and is still scanned; licence and notice files (`LICENSE*`, `NOTICE*`, `COPYING*`) are allowed.
Exempt copies need no lockfile entry and appear in the SBOM with their SHA-384 hashes. The uPlot
entry lists `uPlot.esm.js` (the file docs-templates vendored), not the IIFE build.

**Fix engine (M5).** Fix ids are `"<code>:<file>:<line>"`. `apply_fixes` recomputes fixes from the
bundle it receives and refuses an unknown id with `FixError`; the patch in a hint is display only.
`FixHint` carries two fields beyond `FixHintOut`: `adds_files` (vendored files are listed, not
spelled out in the diff) and `snippet` (code for guided hints, not translated). Automatic fixes:
inline script to `inline-<n>.js` (data blocks such as `application/json` stay), `innerHTML` with a
plain-text literal to `textContent` (only when every sink on the line is such a literal), CDN
reference of a vetted library to the vendored copy (only with a `VendorStore` that verifies the
hash), missing manifest (only with `ManifestDefaults`). An `innerHTML` fix inside a moved inline
script is applied to the moved code. No fix adds a permission.

**Import (M5).** Shared in `papaia_studio_core.importing`; the additional info code
`import.dropped` reports left-out `.git/`, `node_modules/` and `__MACOSX/` folders. ZIP entries that
carry only permission bits (no file type) are regular files; links and devices are refused.

**Prompt pack (S3).** `templates/prompt-pack/rules.<locale>.md` is copied into the core package
(`papaia_studio_core/prompt_pack/`); a core test keeps the copies equal. `prompt_pack(locale)`
returns the rules, not the short system prompt, plus the library list. Unknown locales fall back
to English.

**Document classification items (S4, ADR-0046).** `items` accepts a string or a mapping from tool
name to item key; a mapping must name exactly the listed tools. `classify_result(..., tool=)`
selects the key.

**Context verifier (S1).** The package adopts the vector file of the external servers unchanged
(`vectors/v1.json`, 30 cases). The signature check uses `jwt.algorithms.ECAlgorithm` from
`pyjwt[crypto]`; the algorithm is fixed in code, never read from the token. A JWKS entry that
contains a private part (`d`) is refused as `signature`. Fetching the JWKS stays with each server.

**CLI.** `papaia-studio check --fix` applies automatic fixes in the app directory (never the
manifest; vetted copies come from `<templates>/vendor-libs` when present) and lists guided hints.
`admin apply` runs the core connector check first, so `spec.collections` is refused before any
request. Data source documents accept `postgres|mssql|rest|file|powerbi`, `identity`, and
`dialect` for REST; a view's `identity_mode` comes from its source, unknown sources mean `service`.

**Builder (KM-2, S3, S8).** `find_apps` and `get_build_rules` are read-only tools.
`create_draft` asks for similar apps with the template's purpose (or name); a failure of that
request never blocks the draft. The `tools/list` snapshot uses the wire format (camelCase
annotations).

### Consequences

- Good, because control plane, CLI and builder share one implementation of import, fixes and
  vetted-library checks.
- Bad, because the gateway's document filter must call `items_key(tool)` before indexing results
  when the mapping form is used.
- Neutral: `midsize` tenants that relied on works-council approvals must switch to
  `codetermined`; the size-profile wizard does this when a works council exists.

### Confirmation

Core tests `test_release_02_rules.py`, `test_import_and_fixes.py`, `test_manifest_release_02.py`,
`test_promptpack.py`; CLI `test_commands.py::test_check_fix_*`, configdocs tests; builder
`test_find_apps.py`, `test_get_build_rules.py`, `test_protocol_conformance.py`; context-verifier
`test_vectors.py`.
