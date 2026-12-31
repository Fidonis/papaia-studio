---
status: accepted
date: 2026-12-31
decision-makers: papaia Studio maintainers
consulted: ADR-0016, ADR-0023, ADR-0035, ADR-0038, ADR-0056, ADR-0106, ADR-0116; papaia ADR 0048 (catalogs and installation register)
informed: authors, reviewers, administrators, catalog publishers
---

# Remote app catalogs are signed with Ed25519, fetched by the gateway and verified by the control plane

## Context and problem statement

ADR-0116 lets people take ready-made apps over from catalogs, but only from the catalog that ships
with Studio: remote sources could be configured and were listed with
`catalog_remote_not_supported`. A vendor such as Fidonis wants to deliver micro-apps to customer
installations through a catalog of its own, including installations without a route to the
internet. Integrity so far rested on the SHA-256 pinned in an index and on https; nothing tied an
index to the vendor who published it, and the control plane has no network route out (ADR-0056).

## Decision drivers

- Nothing of a remote catalog is shown or taken over before it verifies, and verification does not
  depend on the transport or on the host that serves the files.
- Which publishers count is a decision of the platform administrators with four eyes (ADR-0106),
  per catalog source, with key rotation and an end date per key.
- Outbound requests leave through the gateway under its existing rules: no new route for the
  control plane, the operator's host list (`PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`, ADR-0035), no
  redirects, size caps, no private addresses unless explicitly allowed.
- Air-gapped installations get the same catalogs with the same checks.
- A failed fetch never removes a catalog people rely on; an old signed index cannot be played back.
- Use what the lockfile already has (`cryptography`); no payment or licence enforcement.

## Considered options

1. Detached Ed25519 signature over the raw bytes of `index.json`; trusted public keys per source in
   the four-eyes configuration document; the gateway fetches, the control plane verifies again and
   keeps the last good copy in its database; offline import of a ZIP catalog file.
2. Signed bundles (a signature per ZIP) instead of a signed index.
3. Sigstore or X.509 certificates with a CA chain.
4. Give the control plane its own egress route and fetch there.

## Decision outcome

Chosen option 1. One signature over the index covers every bundle through the hashes it pins, so a
bundle needs no signature of its own (option 2 would sign the same thing many times and still need
the index to say which versions exist). Ed25519 keys are 44 characters an administrator can paste
and compare; option 3 needs infrastructure no customer installation has offline. Option 4 would
widen the network surface of the component that holds the registry and the trail.

### Format

- `index.json` as in ADR-0116, plus `serial` (integer, default 0) and per app `license`
  (`included` | `commercial`, default `included`) and an optional `vendor_contact` (a mail address
  or an `https` page).
- `index.json.sig` next to it: `{"format": "papaia-studio/app-catalog-signature/v1", "key_id":
  "<16 hex>", "signature": "<base64>"}`. The signed message is the format string, a newline and the
  exact bytes of the index; nothing is put into a canonical form. `key_id` is the first 16 hex
  digits of the SHA-256 of the raw 32-byte public key.
- A catalog file for import is a ZIP with exactly `index.json`, `index.json.sig` and
  `bundles/<file>.zip` (at most 64 MiB, members capped at the index, signature and bundle limits
  while reading, no links, no other paths, no encryption).

`papaia_studio_core.app_catalog.signing` implements signing, verification and the catalog file;
`templates/scripts/app_catalog_publish.py` (`keygen`, `index`, `sign`, `verify`, `pack`) is the
tool for publishers. Private keys never enter the repository; tests generate keys per run.

### Trust

- A source document (collection `app-catalogs`) now carries `title`, `publisher`, `keys` (one to
  eight `{public_key, not_after?}`), an optional `url`, an optional `license_key_ref` and
  `private_network`. Every change waits for an approval as before, so adding or rotating a key is a
  four-eyes decision. A source without `url` is filled by import only.
- A stored source from before this decision has no keys and fails closed
  (`catalog_no_publisher_key`).
- Verification checks the signature over the raw bytes before the index is parsed (no JSON parser
  sees an unsigned document), then parses under the limits of ADR-0116. Problems:
  `catalog_signature_missing`, `catalog_signature_invalid`, `catalog_signature_unknown_key`,
  `catalog_signature_key_expired` (from the day after `not_after`), `catalog_no_publisher_key`.
- The copy in force is verified again with the source's current keys whenever it is read, so
  removing or expiring a key withdraws it at once.
- An index with the built-in catalog's id is refused (`catalog_id_reserved`). An index whose
  `serial` is not higher than the copy in force (or equal with other bytes) is refused
  (`catalog_rollback`).
- **Built-in catalog:** it stays trusted because it is part of the image: its bytes are pinned by
  the image digest and checked by the template check, and its bundles by the hashes in its index.
  It is not signed at build time; a dev key in CI would add a secret without adding trust. If an
  `index.json.sig` ships next to it, it must verify against `publisher-keys.json` shipped with it,
  or the built-in catalog is refused like any other. The console says "Mitgeliefert mit Studio,
  durch das Image geprüft".

### Fetching

The control plane cannot reach the internet. Like the notice mails of ADR-0056, a gateway replica
claims due sources over `/internal/v1/app-catalog-fetch` (leased for ten minutes, `SKIP LOCKED`):

1. The address must be `https`, pass the operator's host list and resolve only to public
   addresses; a private or loopback address only with `private_network: true` (approved with four
   eyes). Link-local, multicast, unspecified, reserved and metadata addresses are always refused.
   The peer address of the connection actually made is checked again before an answer is read.
2. `index.json` with `If-None-Match` (the ETag of the copy in force; a changed address starts
   afresh), then `index.json.sig` next to it. No redirect is followed (`catalog_fetch_redirect`).
   Caps: index 1 MiB, signature 4 KiB, a bundle at its declared size and at most 10 MiB, all bundles
   of a source at `PAPAIA_STUDIO_CP_APP_CATALOG_MAX_BYTES` (256 MiB). Timeouts 15 s (connect 5 s).
3. The gateway checks the signature itself, so the bundles of a refused index are never fetched,
   then fetches only bundles the control plane does not have, checks each hash and hands it over
   (`PUT …/bundles/{sha256}`, stored only under its own hash and within the budget).
4. It reports the index and signature (`POST …:result`). The control plane verifies everything
   again with its own copy of the keys, requires every pinned bundle, checks the serial and then
   replaces the copy in force in one transaction, removing bundles it no longer pins. The trail
   event `app_catalog.updated` names catalog, serial, key, channel and index hash.

A failure stores its problem code next to the last good copy, which stays shown. Sources are
fetched every `PAPAIA_STUDIO_CP_APP_CATALOG_REFRESH_MINUTES` (360) and retried after
`PAPAIA_STUDIO_CP_APP_CATALOG_RETRY_MINUTES` (30); "Jetzt abrufen" makes a source due at once.
The gateway job runs every `PAPAIA_STUDIO_APP_CATALOG_FETCH_INTERVAL` seconds (60) and can be
switched off with `PAPAIA_STUDIO_APP_CATALOG_FETCH_ENABLED=false`. Copies of removed sources are
deleted at the next claim.

### Import

`POST /api/v1/app-catalog/sources/{key}:import` (platform administrators, recent sign-in) takes a
catalog file and runs exactly the checks of a fetch against that source's keys. The file brings no
trust of its own. A refusal changes nothing.

### Licences

`license` and `vendor_contact` are shown on the card. A source may name `license_key_ref`
(`env:PAPAIA_STUDIO_SECRET_*` or `file:` below the secrets directory, ADR-0016), resolved by the
gateway and sent as `Authorization: Bearer` to that source's address only. A refusal reads
`catalog_license_refused`. Studio does not enforce licences and has no payment logic.

### Taking over and upgrading

Unchanged from ADR-0116: a remote bundle comes from the stored copy, is checked against its hash
again, read under the upload limits, compared with its card and imported as a private draft; the
origin names the source; the upgrade notice appears when the copy in force has a newer version.

### Routes

| Route | Who | Step-up |
| --- | --- | --- |
| `GET /api/v1/app-catalog/sources` | platform administrators | no (read) |
| `POST /api/v1/app-catalog/sources/{key}:refresh` | platform administrators | no: nothing shows before it verifies with keys approved under four eyes |
| `POST /api/v1/app-catalog/sources/{key}:import` | platform administrators | yes: it replaces what people can take over |
| `/internal/v1/app-catalog-fetch…` | the gateway's credential only | n/a |

### Consequences

- Good, because a vendor can publish once and serve connected and air-gapped installations with
  the same signed artefacts, and a compromised web host cannot change what is shown.
- Good, because the control plane keeps no route out and the gateway's outbound rules apply.
- Bad, because bundles are kept in the database (bounded by the per-source budget).
- Bad, because there is no freshness guarantee: an attacker who can block the address keeps the
  installation on the last good copy (no expiry of indexes; rollback is prevented by `serial`).
- Neutral, because a key compromise is handled by removing the key under four eyes, which
  withdraws every copy it signed at once.

### Confirmation

Core tests for signature verification (tampered index, tampered bundle, wrong key, forged key id,
expired key, missing keys, malformed signatures, deeply nested JSON), catalog files (paths, links,
duplicates, compression bomb) and the publishing script end to end; gateway tests against a mocked
catalog server (fetch, ETag, known bundles, refused signature before bundles, redirects, private
and link-local addresses, operator host list, size cap, licence header); control-plane tests for
source validation, import, install and upgrade from a remote catalog, rollback, expiry, the
internal fetch protocol and its failure handling; console tests with axe for both pages.
