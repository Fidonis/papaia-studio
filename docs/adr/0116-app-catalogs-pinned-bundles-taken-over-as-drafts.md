---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0023, ADR-0038, ADR-0058, ADR-0085, ADR-0091, ADR-0106; papaia ADR 0048 (catalogs and installation register)
informed: authors, reviewers, administrators
---

# Apps come from catalogs as pinned bundles that a person takes over as a private draft

## Context and problem statement

Many companies need the same small apps: a defect report, a visitor registration, a leave request.
Building each from scratch is slow, and a vendor who has built a good one has no way to offer it to
other installations. papaia Flow offers workflows from a catalog; Studio should offer apps the same
way, so that a vendor can sell reusable micro-apps. Code from a catalog is code from outside the
company: it must never run before the checks and the review that every other app goes through.

## Decision drivers

- No code of a catalog runs before the normal checks and review; imports never bypass the pipeline
  of ADR-0038.
- What a person installs is exactly what the catalog published, and the card does not understate
  what the app asks for.
- Which catalogs count is a decision of the platform administrators, with four eyes.
- A taken-over app is the person's own: adapted, shared and submitted as usual; nothing is updated
  behind her back.
- Use what the repository already has (no new signing infrastructure, no new dependency).

## Considered options

1. An `index.json` with one ZIP bundle per app version, each pinned by SHA-256; sources configured
   through the existing four-eyes configuration documents; taking over imports the bundle as a new
   private draft through the upload pipeline.
2. Catalog entries as releases that go live in the installation directly (like an add-on install).
3. Signed catalogs with publisher keys, as papaia ADR 0048 plans for add-on catalogs.

## Decision outcome

Chosen option 1, because it keeps the review as the only way to production and reuses the upload
pipeline, the configuration documents and the four-eyes setting as they are. Option 2 would let a
catalog decide what runs. Option 3 needs key management, rotation and a trust store that the
repository does not have; it is left for a later decision (see below).

### Format

`index.json` (format `papaia-studio/app-catalog/v1`, at most 1 MiB and 500 apps) names the catalog
(`id`, `name`, `publisher`) and its apps. An app entry carries `id` (English, lowercase), `name`,
`summary` and `description` (the catalog's language), `vendor`, `version` (semantic version),
`categories`, an optional `icon` (a symbol name of the console's icon set, never a URL), optional
`screenshots`, `bundle` (`bundles/<file>.zip`, always below the index), its `sha256`, its `size`
and `requires`: connectors with functions, data views, Flow processes, model aliases, other egress
channels, data classes, whether it keeps personal data, device media and export formats. The
bundle is an upload as in ADR-0038 (manifest, entry page, files).

`papaia_studio_core.app_catalog` reads and checks the format; the control plane uses it in
`services/app_catalog.py`.

### Taking an app over

`POST /app-catalog/{catalog}/apps/{entry}:install` (body: `team`, optional `name`):

1. The bundle is compared with the `sha256` of the index; a mismatch is refused
   (`catalog_hash_mismatch`), and so is a bundle above 10 MiB.
2. It is read by `importing.read_archive` under the upload limits (sizes, ratio, paths, links).
3. `requires` is derived again from the bundle's manifest; a bundle that asks for more than its
   card shows is refused (`catalog_requirements_mismatch`).
4. The manifest gets the new app's slug, name and team, and private reach.
5. `imports.import_new_app` makes it the first commit of a new private app (`via = upload`, so the
   review treats it like every upload); every check runs and the result is answered as for an
   upload. Nothing is released.

An app that needs a connector or Flow process the installation lacks is still taken over; the
check report says what is missing. The trail event `draft.imported` names catalog, app, version and
hash. The table `app_catalog_origins` (migration 0039) keeps catalog, app id, version, hash and the
commit the catalog's files arrived in. `GET /apps/{id}/catalog-origin[?commit=]` answers owners and
reviewers; a version whose files equal that commit is "unchanged", otherwise "adapted". The app's
overview and the review page show it.

### Updates

When the catalog lists a newer version, the catalog page and the app's overview say "Update
available". `POST /apps/{id}/catalog-origin:update` (owners) brings it into the draft through
`imports.import_into_draft` as one commit with its diff; the app's metadata (slug, name, team,
purpose) and its reach stay as the owners set them. Nothing is applied automatically.

### Trust model and sources

- The catalog "Fidonis Mikro-Apps" ships with Studio as package data of the core
  (`app_catalog/builtin`). It is built from `templates/app-catalog` and the vendored block runtime
  by `templates/scripts/app_catalog.py`; the template check fails when the built files are stale and
  runs the check pipeline on every bundle.
- Further sources are documents of the configuration collection `app-catalogs` (ADR-0023):
  `https` address of an `index.json`, no credentials, and a title. Adding, changing and removing a
  source waits for an approval with the platform's four-eyes setting (ADR-0106), like clearances.
- A remote catalog cannot use the built-in catalog's id.
- No signature: integrity rests on the hash pinned in the index, the https transport and the
  administrator-approved source. A detached signature would need publisher keys and a trust store
  that Studio does not have today; it follows together with the publisher keys of papaia ADR 0048.

### Not in this release

> Superseded in part by [ADR-0119](0119-signed-remote-app-catalogs-fetched-by-the-gateway.md):
> remote catalogs are signed, fetched by the gateway and can be imported as files; an index carries
> a `serial` against rollback.

- Remote catalogs are configured and listed, but not fetched: they show the problem
  `catalog_remote_not_supported`, and taking over works only from the built-in catalog. Fetching
  will use `https` only, no redirects, the size limits above, and refuse an index whose apps point
  outside it.
- No rollback protection of an index (a monotonic `serial` as in papaia ADR 0048).

### Consequences

- Good, because a vendor can publish micro-apps and a company can take them over without any
  shortcut around the review.
- Good, because the card cannot hide a permission: the server compares it with the manifest.
- Bad, because the built-in bundles carry a copy of the block runtime each (about 400 KiB per app)
  and must be rebuilt after a change of `packages/blocks` or `packages/sdk`.
- Neutral, because an update overwrites own adaptations in the draft; the previous state stays in
  the history and can be restored.

### Confirmation

Core tests for the format, the hash check, the limits and the requirement comparison; a test that
builds the catalog in memory and compares it with the committed files, and runs the check pipeline
on every bundle; control-plane tests for taking over (no blocking finding), origin, refusal on a
hash mismatch, no update without a newer version and sources under four eyes; console tests with
axe for both pages and the origin block.
