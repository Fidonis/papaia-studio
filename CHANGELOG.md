# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- **Remote app catalogs are signed and verified before they show (ADR-0120):** a catalog source names its
  publisher and one to eight Ed25519 public keys (with an optional last valid day), approved with four eyes. The
  gateway fetches `index.json` and `index.json.sig` over https only (operator host list, no redirects, no private
  addresses unless the source allows them, peer address checked, ETag, size caps), checks the signature before any
  bundle and each bundle's SHA-256; the control plane verifies again, refuses older serials (`catalog_rollback`) and
  the built-in id, and keeps the last verified copy when a fetch fails. Removing or expiring a key withdraws its
  copies at once. Cards show `license` (`included`/`commercial`) and the vendor contact; an optional licence key
  (secret reference) is sent as bearer token to that source only. Administrators fetch now
  (`POST /api/v1/app-catalog/sources/{key}:refresh`) or import a signed catalog file
  (`POST /api/v1/app-catalog/sources/{key}:import`, step-up). `templates/scripts/app_catalog_publish.py` creates keys,
  signs, verifies and packs catalogs; guides in English and German. Migration 0042; trail event `app_catalog.updated`.
- **Every app has a storage budget (ADR-0118):** stored entries and bytes of photos and files per app, 1,000,000 entries
  and 1 GiB by default, set per app or as a new default on the quotas page (`store_rows:…`, `file_bytes:…` on
  `PUT /api/v1/quotas/{id}`). The gateway refuses inserts and uploads above the limit with `quota_exceeded`
  (`storage_quota_exceeded`) before anything is stored; a resend of a stored entry still gets its ids, and
  the shell keeps a refused offline entry queued. Use is counted in the database and reported to the control plane
  (`PUT /internal/v1/tenants/{tenant}/storage-usage`); the quotas page shows it with the limit that applies.
- **Files people pick are checked by content before they are stored (ADR-0117):** PDFs with scripts, launch actions,
  embedded files or encryption, Office documents with macros, ActiveX, OLE objects, remote templates or DDE, archive
  bombs and odd entry names, SVG, HTML and other markup are refused; pictures are saved again without metadata. Files
  are served only as downloads (`attachment`, `nosniff`, sandboxing CSP) under the type found from the content. With a
  malware scanner (`PAPAIA_STUDIO_CLAMAV_URL`, clamd INSTREAM) a file is readable only after it was found clean; a
  finding refuses it, stores nothing and records the security event `file_infected`; a scanner that does not answer
  stops uploads. The security profile `kritis` takes no file without a scanner.
- **Kiosk sessions reach only what a terminal needs:** below `/gw/v1/` a kiosk session reaches the routes that run the
  device's apps and nothing else (deny by default); other routes answer as without a session.
- **App text in a table export takes the frame label:** a table export that carries the app's own text (title,
  description, header names, value labels, file name) is decided on the label of the rows joined with the frame label.
- **Apps with an offline queue never read group-restricted data:** a queued entry keeps only the class of its frame, so
  in such an app a read that would add reader clauses to the frame is refused (`offline_not_allowed`, ADR-0057).
- **Assigning an entry is audited** as a write on the row.
- **Delegating a review role needs a fresh sign-in**, like reassigning it.
- Review of the app runtime: [docs/security/review-2026-12-30.md](docs/security/review-2026-12-30.md).
- **Follow-up to the review of the app runtime:** approving an OAuth device grant needs a sign-in of at most
  15 minutes; deciding a Flow step writes an audit line (`egress.flow`, `complete`); the app host always sets
  `require-trusted-types-for 'script'`; the console accepts bundle paths below `/a/` only. Storage budgets are reserved
  on one count per app in PostgreSQL (gateway migration 10), so several replicas writing at once cannot pass a limit.
  A file above the scanner's stream limit is refused as too large (`file_too_large`) and never stored; a scanner that
  closes the connection mid-stream stops the upload. `PAPAIA_STUDIO_CLAMAV_URL` accepts `tls://` for a TLS proxy in
  front of clamd (`PAPAIA_STUDIO_CLAMAV_TLS_CA_FILE`, `…_CLIENT_CERT`, `…_CLIENT_KEY`).
- **Personal data is never lowered without a reason:** in the simple builder a column whose name names people is marked
  personal when it is added or renamed (as it already was at the start), and the table's protection level shows the
  class it counts with. Removing the mark, or lowering a table from "personal" or above, asks for a short reason first.
  The reason goes into the manifest as `not_personal` on the column or table, onto the review's data sheet and into the
  `release.requested` trail event, so reviewers and data owners see it also for private apps without a review. A column
  that names people and is neither marked nor declared keeps the app from being submitted; it offers the declaration
  directly, also where the mark is locked. The class itself is never
  lowered automatically (ADR-0061, amendment 2026-12-30).
- **A copy of refused work is reviewed before use:** a copy of an app whose latest decision was a rejection goes live
  only after a review, also under "live first", until a version of the copy is approved. A copy of a version that met
  its requirement is not affected.
- **A changed pseudonym key makes the origin of a copy unknown:** a copy keeps a mark of the key its authors were written
  with. After a change of the key nobody can approve its versions (`history_incomplete`); rejecting stays possible.
- **Erasing the names of approvers locks the apps first**, like every decision about versions, so that the two cannot wait
  for each other.
- **Signing out empties the phone:** besides the offline queue, signing out (the frame's menu or "Switch person" at a
  terminal) now empties the Cache Storage of the console origin and forgets the builder's place in the submit dialog;
  the service worker keeps its offline page again right after. Both sign-out routes answer with
  `Clear-Site-Data: "cache"`. The offline guide lists everything papaia Studio leaves on a device (ADR-0105, amendment
  2026-12-30).

### Added

- **Workflows that use an app, requests for workflows and the waiting step come from papaia Flow (ADR-0123):** with
  Flow 0.4 the list of an app's workflows and the overview name the workflows with a step the app serves or that
  assign its entries (`POST /gw/v1/flow/app-uses`, one call for up to 50 apps, as the person), instead of "set in
  papaia Flow". "Request a workflow" sends a request to Flow (`POST /gw/v1/flow/workflow-requests`, idempotent per
  attempt) and "My requests" shows its state and the reason (`GET /gw/v1/flow/workflow-requests`). A handed-over entry
  and a run say "Waiting for: <step>" from Flow's `waiting_step` (`flow.run`, `flow.runs`, `flow.entries`). With
  Flow 0.3, or without Flow, everything stays as before (`state: unsupported`), without an error. The suite stand-in
  offers the routes; `SUITE_FLOW_VERSION=0.3` switches them off.
- **Existing apps get the current blocks (ADR-0119):** an app keeps the block runtime it was built with, so fixes of
  the runtime reached only new apps. The app's page now says when its draft or its running release has older blocks,
  with the change lines of the newer versions, and the owners bring the current ones in with "Bausteine aktualisieren"
  (`POST /api/v1/apps/{id}/block-runtime:upgrade`): one draft commit with the current runtime, the app's own files
  unchanged, the checks run again, and it goes live only through the normal release path. A runtime changed by hand is never
  replaced. `GET /api/v1/apps/{id}/block-runtime` reports the state; the inventory lists apps with older blocks
  (`GET /api/v1/inventory/block-runtime`). Every replaced runtime build is kept in
  `papaia_studio_core/vetted/block-runtime-history.json`, and `packages/blocks/CHANGELOG.md` holds the change lines.
  Apps taken over from a catalog get the current runtime also when the catalog carries an older one, and an upgraded
  runtime does not mark them as adapted.
- **Usability round 3:**
  - The review page shows a block app as a read-only preview on sample data above the code changes
    (`GET /api/v1/reviews/{id}/preview`, same access as the code changes); code apps say they are tried in the sandbox.
  - Choosing an audience in the share and submit dialogs says how many people it reaches, with the names on demand
    for members of the audience and for administrators, help desk and qualification admins
    (`GET /api/v1/apps/{id}/audience-estimate`, ADR-0121).
  - The access simulator evaluates a whole group or role across the apps: per app whether it opens, why, and with
    which scopes (`POST /api/v1/admin/group-simulations`, console only, no fresh sign-in).
  - Chart blocks can show a plan beside the actual values (`plan`, `better`): a second, dashed data set, the deviation
    absolute and in percent in the table, and a line that judges the deviation after "better is". The simple builder
    offers it for sums and averages without a split.
  - Store columns named like personal data (names, e-mail addresses, phone numbers, IBANs, birth dates, addresses,
    visitors, employees) that are neither marked personal nor declared not personal are a warning
    (`store.personal_undeclared`) with a fix hint in the code view, the CLI and the builder MCP server.
  - The simple builder proposes the class "Employee data" for tables about staff (leave, working time, cover, staff
    numbers), which brings the works council into the review where the organisation has it (ADR-0122).
  - The file dialog of apps has one cancel action.
- **Files in apps (ADR-0117):** `studio.files.pick()`, `files.info()` and `files.open()` with the permission
  `{kind: media, capture: [file], class}`; the shell opens its own file dialog and uploads to `POST /gw/v1/files`. The
  block builder offers the field type "File" beside "Photo"; forms pick a file, lists and entries show name, size, check
  state and a download. The largest file is `PAPAIA_STUDIO_FILE_MAX_BYTES` (20 MiB by default). The app's security
  sheet names that the app keeps files, the permitted kinds, the largest file, the scanner and the retention. Opt-in
  overlay `deploy/compose/docker-compose.clamav.yml` with the official ClamAV image pinned by digest. Guides:
  [docs/guides/files.md](docs/guides/files.md), [docs/guides/de/dateien.md](docs/guides/de/dateien.md).
- **Workflows: which apps use which workflows of papaia Flow.** The section **Workflows** in an app's settings and on
  the review page lists every link of the app with Flow, derived from the release: workflows it starts (request with
  approval, entries and confirmations handed over), lists that read the person's own runs back, tables a workflow may
  assign entries in (`assign_entry`) and steps of Flow the app serves. Each line names the workflow of the start target
  in force, the direction ("App starts workflow" / "Workflow uses app"), the fields that go over, the data class, as
  whom it runs and a link to the workflow in Flow's console. The page **Workflows** (`/processes`) lists the same for
  all apps with filters by direction and workflow (administrators, reviewers and compliance readers see every app,
  builders their own), so a change to a workflow shows what it affects. New read routes
  `GET /api/v1/apps/{app_id}/flow-links` (optional `release_id`) and `GET /api/v1/flow-links`; `GET /gw/v1/flow/processes`
  also names Flow's console (`console`, https only). **Request a workflow** offers the enabling request of ADR-0092 for
  workflows that exist and a request text for the administration of Flow for those that do not. Concept page
  [Studio and Flow](docs/guides/studio-and-flow.md) ([Deutsch](docs/guides/de/studio-und-flow.md)).

- **App catalog:** Build -> Ready-made apps (and "From the catalog" on the start page) lists apps of catalogs with
  vendor, version and what they need in plain words (Flow process, connector, language model, personal data), with a
  search and a filter by area. "Take over" imports the app as a new private draft of the person through the upload
  checks (ADR-0038): the bundle must match the SHA-256 its `index.json` pins and may ask for no more than its card shows.
  The origin (catalog, app, version, hash) is kept and shown on the app's overview and on the review page as
  "unchanged" or "adapted"; a newer catalog version shows "Upgrade available" and is applied only on request, as one
  draft commit with its diff. Studio ships the catalog "Fidonis Mikro-Apps" with ten apps built from the starters
  (`templates/app-catalog`, built by `templates/scripts/app_catalog.py`, checked for staleness by the template check).
  Administrators propose further https app catalogs under Administration -> App catalogs with four eyes, like clearances
  (collection `app-catalogs`); this release lists them but does not fetch them yet. New routes `GET /app-catalog`,
  `POST /app-catalog/{catalog}/apps/{entry}:install`, `GET /apps/{id}/catalog-origin` and
  `POST /apps/{id}/catalog-origin:update`; migration 0039 (ADR-0116).
- **Security sheet per app ("Security & data protection"):** generated from the manifest of the current release and the
  platform's settings: data, tables, classes and personal columns, who sees which entries, models with location and
  host, whether data leaves the own infrastructure, sources, channels to the outside, exports, what stays on the device
  and the approval history. Users open the short view from the app menu of the running app; owners, reviewers and
  administrators open the full view from the app's management page or the inventory, print it or save it as a file
  (`GET /api/v1/apps/{app_id}/security-sheet`). It reuses the review's data sheet.
- **Clearances page:** Administration -> Clearances lists up to which data class members of a group see data,
  proposes new and changed clearances and lets a second administrator approve or reject them. A clearance can now be
  removed (`DELETE /api/v1/config/clearances/{name}`); the removal waits for an approval like every power-granting
  change, and `GET /api/v1/config-changes` takes `collection` to list the changes of one collection.
- **Acceptance routes checked in order** (ADR-0112): a document block can name the first of several routes (for
  example own recycling, backfilling, own landfill, an external landfill with a price) whose limits all hold, with the
  values that rule out the better routes. A missing or unconfirmed value or another unit leaves the result open; a
  qualified person decides on acceptance. Routes and their limits are edited in the simple builder. New template "Check
  acceptance of mineral waste" with made-up example limits that have to be replaced. One reading now takes up to 56
  fields instead of 40.
- **Values matched against a list, and import files** (ADR-0114): a field of a document block can be matched against
  the rows of a source; the person picks a suggestion, an unknown value stays visibly without a match, and the rows
  never go to the model. A table block can write an import file for another system with its own columns, separator,
  decimal sign, date format, encoding and header, only of entries that meet given values, with values looked up in a
  source. New template "Voice notes"; the delivery-note template offers a booking proposal.
- **Help at the terminal:** a question box can keep a question nobody could answer in an app table,
  on the person's press and without the answer; the new template "Hilfe am Terminal" / "Help at the
  terminal" asks the wiki and has such questions assigned to somebody who writes the answer down
  (ADR-0115).
- **What the company keeps, on the review page:** the summary of a review names every model of the version that
  gets what the company keeps (ADR-0102), not only the comparison of versions that switches it on.
- **Dispatching orders with papaia Flow (ADR-0113):**
  - A confirmation step of an assigned entry can go on to a process (`assignment.handover`): once per
    confirmation, as the confirming person, never lost, with its state in the row. The starter "orders" hands
    "done" over to `driver-order-done`.
  - A step of a workflow run can assign an entry or take it back as its person (`assign_entry` of
    `studio.api`), with every check of the console. Flow calls it once it runs REST operations of the catalog.
  - The person who started a run reads its notes under the state, in apps and in "My requests".

- **Role mapping page:** Administration -> Role mapping shows read-only how the gateway reads roles, groups and the
  qualification level from the sign-in token, which platform role names it translates, the group mappings and the
  active accounts per role (`GET /gw/v1/admin/role-mapping`). It is found by searching for roles or the identity
  provider. Changes stay at the identity provider or in the manager.
- **Models on the review page:** the review names each model of the version once, with location and host of each
  backend and the highest data class (`ReviewDiffOut.models`).
- **Data sheet on the review page:** each table of the version with its data class, personal columns, who may do what
  and how long entries are kept (`ReviewDiffOut.data_sheet`).
- **Search names closed pages on demand:** matching pages the person's roles do not open are listed behind a
  disclosure, with the roles that open them.

### Fixed

- **Quieter app page:** a private app's responsibility tab says it needs no deputy without asking the server, so
  no refused request shows up in the browser; the suite double names its driver order workflow as the example in
  the guide does ("Fahrauftrag bestätigen").
- **Words of the papaia Flow links:** an app's workflows sit in its overview instead of the responsibility tab;
  lists name workflows by their title from papaia Flow, the technical name only as a tooltip or where no title is
  known; "My requests" names the app a request came from; the request dialog says who decides (the platform
  administration enables an existing workflow, the administration of papaia Flow builds a new one); plainer words
  for workflows the person cannot open.
- **Round 3 polish:** the review preview shows the app without the builder's frames and block tags; a chart's
  "Plan beside it" no longer offers the value column itself; the block change notes, kept in English, say so in the
  German console and are marked `lang="en"`.
- **A step title written as a template is not shown:** Flow sends a step's display name as written in the version;
  a title holding an expression (`${trigger.data.customer}`) now leaves the app with its own "waiting for a
  decision" instead of showing the raw template. The suite double sends titles the same way, unfilled. A request
  from the workflows page no longer carries an empty "App:" line.
- **A refused app catalog names its reason:** importing or fetching a catalog showed the general "the details are incomplete" text for every refusal; the administration of the catalogs now shows the plain-language reason of the `catalog_*` code, such as a key that is not registered.
- **The builder image carries the runtime of its own commit:** it builds the SDK and the block runtime and vendors them
  into the templates in a build stage, instead of copying whatever `templates/*/vendor` held in the working tree; the
  first image after a change of the runtime no longer ships the previous one. `.dockerignore` keeps generated vendor
  folders out of every build context.
- **MS SQL test server** is pinned to the fixed tag `2022-CU27-ubuntu-22.04` with its digest; the registry had removed the digest pinned under `2022-latest`, so `make mssql-test-up` failed on fresh hosts.
- **Files in apps:** `studio.files.pick` reaches the shell's file dialog; the app frame forwarded every other device hook but
  this one, so a running app got `unsupported`. Every hook of the bridge is now forwarded by type.
- **File columns in tables** show name, size, check state and a download instead of the word "File", and a file can be
  replaced while an entry is edited.
- **A full storage budget** says so in apps ("This app has reached the storage …") instead of "Too many requests"; the
  file refusals of the gateway have their own messages in blocks.
- **Security events:** a file refused by the virus scanner is named "Harmful file refused" under the new category
  "Harmful file" instead of its raw kind under "Other".
- **Quotas page:** storage use follows within a minute of a write instead of with the 15-minute usage report, small files
  show in kilobytes instead of "0 MB", and "Reset to default" removes an app's own storage limit
  (`DELETE /api/v1/quotas/{id}`).
- **Ready-made apps page** opens when its address is loaded directly or reloaded; the gateway no longer reads `/build/catalog` as a draft.
- **The submit dialog opens again after a sign-in asked for by the deputy choice:** choosing the deputy inside the
  dialog may need a fresh sign-in; the dialog now keeps its step for the way back in the simple and the code builder.
- **The group simulation says why a permission could not be checked:** each row names the reason. An app that is not
  shared with the administrator, which the gateway cannot look up with their account, points to the check of single
  people. "1 permission" is written in the singular.
- **The review page stays true after the decision:** an approved review says whether the version runs or waits for
  the app's owners instead of promising a preview, and the reason hint of an approval asks about code changes, as its
  introduction does. The audit log's detail lists the items of a list (such as the declarations above) line by line.
- **Field types and money:** "Anzahl Tage" becomes a whole number and "Auftragseingang" an amount; amount columns of a
  new app start with the currency format (EUR unless the name names another currency), so amounts show € and two
  decimals. This format is set when the app is created, not only offered.
- **Small texts:** the question about entries without a match in an import file asks in the conditional ("würden …
  leer bleiben"), and a similar app whose description only repeats its name is listed once.
- **The table download opens right in a spreadsheet:** "Download as CSV" writes the column labels, the names for
  values instead of codes, and numbers and dates in the notation of the language (in German with semicolon, decimal
  comma and `dd.mm.yyyy`), in UTF-8 with a byte order mark. It uses the layout of import files (ADR-0114), which now
  takes `labels` for stored values; `export.create` without a layout stays the machine-readable variant.
- **Negative numbers stay numbers in exports:** a JSON number or a value of a number column is no longer prefixed
  with the formula guard's apostrophe in CSV, XLSX and PDF, also when the store hands it over as text. Every text
  keeps the guard.
- **Search and filter decide what a file holds:** while they hide entries, the table asks next to its buttons whether
  the download and the import file hold only the shown entries (the default) or all of them.
- **Import files name entries without a match:** instead of writing rows with empty looked-up columns, the table names
  the entries and asks whether to leave them out or to create no file.
- **Key figures judge costs no longer as "higher is better":** "Better is" offers "no rating" besides a higher and a
  lower value. Until a choice is made, a figure whose field or label names costs or expenses says only "higher" or
  "lower", on screen and for screen readers, and its target only the gap.
- **Clearance levels** name a known data class: the configuration API refuses one with a class nobody knows.
- **A terminal shows no console frame:** a kiosk session gets its start page and its apps without the sidebar; every
  other console page leads to the start page, so the catalog no longer reports that its filters could not be loaded.
- **Help at the terminal at a terminal:** `app.info` says whether the session may see assigned entries
  (`assignments`); a terminal does not, and the app leaves out "Questions for me" and "Assign questions" there. Apps
  built before this release need to be published again.
- **Domain notice:** two names below a one-label top-level domain such as `.localhost` count as separate sites, so the
  console and the doctor no longer claim that the apps run under the main domain.
- **No "saved" for a row its author cannot see:** a form, a document or a voice note whose model or voice route raised
  the data above the person's clearance stored the row and then withheld it from that person without a word, also in
  an installation without clearance levels. The gateway now refuses such a write before anything is stored
  (`ifc_store_above_clearance`, ADR-0104) and the app says "Ihre Freigabe reicht für diese Daten nicht …". The suite
  demo seed sets a clearance level (four eyes), so the template "Voice notes" saves out of the box.
- **A confirmation handed over to Flow shows what became of it:** for the driver who confirmed, the list of assigned
  entries reads the run back from Flow, with its state, decision and notes, instead of "handed over" for good
  (ADR-0113). Nobody else's run is read.
- **Status lines go away:** "Die Felder werden ausgefüllt …" and "Foto hinzugefügt." no longer stay in the app's live
  region once the fields are filled or the photo is taken.
- **Change list:** the start of a process after a confirmation reads "Der Prozess „…“ startet, sobald „Erledigt am“
  bestätigt ist." instead of a field with an empty name.
- **Review page:** the rights of a table read in words ("read, add, change, delete (all entries)") instead of JSON, and long settings such as acceptance routes or the fields of a document reading open on demand.
- **A refused reading says why:** when the model of a document block may not take the data class of the app (for
  example a dictated note into a personal table), the block says so in one sentence where the fields begin, instead of
  only asking to fill them in.
- **The suite test stack shows every template's case without manual steps:** `make suite-test-up` pairs the gateway
  with the stand-in for papaia Flow at the development identity provider; the stand-in offers the guide's example
  workflows, among them `driver-order-done` with its notes; the model stand-in reads all parameters of the acceptance
  template from four new test reports (one per result) and fills the voice-notes template from known dictations, and
  the platform catalog lets it and the speech stand-in take personal data. `make suite-demo-up` adds the speech
  stand-in with those dictations, a wiki stand-in for "Help at the terminal" and a seed that pins its tool, enables
  the workflows and publishes the app that decides Flow's tasks. Test only.
- **Submitting an app** says why the audience could not be saved when the platform names a reason, for
  example a missing authorisation, instead of only asking to try again.
- **A confirmed step whose hand-over did not start** no longer says "handed over": the message names the
  confirmed step and why nothing went on (ADR-0113).
- **Speaking at a shared terminal:** a recording counts as activity, so nobody is signed out while
  speaking, and "Switch person" drops a recording, its recognition and anything read aloud before the
  next person signs in (ADR-0115).
- **Apps on an iPhone home screen** get their name, symbol and colour: the manifest comes from an
  address that holds all of it and needs no session (ADR-0115, amends ADR-0105).
- **The tour reaches the catalog:** the catalog page kept its pages under the same cache entry as the overview's
  catalog section and failed with "Unexpected Application Error" when the tour opened it from the overview.
- **A page that fails shows a plain error page:** instead of the router's English page with a stack trace, the console
  says what happened in the person's language and offers "Neu laden", "Zur Übersicht" and a reference; the
  technical message stays behind "Technische Angaben".
- **Personal data said early and as the platform applies it:** the simple builder no longer promises that personal
  columns are fine "as long as only you use the app". A marked column now says that the draft may hold it, but using
  the app, even only for yourself, needs level Q3; the start page says so as soon as the named fields include people,
  and the submit dialog shows a missing qualification on its first step. Field names such as Name, Vorname, Besucher,
  Mitarbeiter, Telefon, E-Mail, Geburtsdatum or Adresse, and "… von" after a participle ("Genehmigt von"), mark the
  field as personal; an unmarked column that names people offers "Als personenbezogen markieren". A class is only
  ever raised, never lowered.
- **Form apps can be corrected:** the table of the start point "Form / capture" and of the form template allows editing
  and deleting entries; who may do it follows the table's rights.
- **Field types from whole words:** "Kostenstelle", "Kostenart", postcodes and other numbers that name something
  become text instead of amounts; "Plan", "Ist", "Soll", "Budget" and "Ergebnis" become numbers; "Monat",
  "Stichtag", "Urlaub von" and "gültig ab" become dates; "Uhrzeit", "Ankunft" and "Abfahrt" date and time; "Genehmigt",
  "abgegeben" and "vorhanden" yes/no.
- **The first figure of a new dashboard adds up an amount or a quantity**, never a cost centre or another number that
  names something; without one it shows the count only.
- **"Nur ich" in the submit dialog tells the truth:** the first step says whether an approval is still needed, and by
  whom, instead of always "Keine Prüfung nötig". After "Weiter" and "Zurück" focus moves to the new step's heading.
- **Owners by name:** the app's management page shows the accountable person and the deputy by name instead of an
  account id, and hands the app over to a colleague chosen by name from the own team (ADR-0060, amended:
  `GET /apps/{id}/accountable-candidates`, `PUT /apps/{id}/accountable`, names in `GET /apps/{id}/owners`). The account
  id field stays behind "Mit Kennung übergeben".
- **Hints about a missing retention or purpose lead to the field:** in the settings the hint "Aufbewahrung fehlt" is
  named after its section and moves to the retention field instead of opening the manifest file.
- **Own drafts are found:** the catalog, the search and the overview list the person's drafts that have no live
  version yet, marked with their state, as the catalog's introduction promises.
- **A common app name no longer stops a new app:** when the short address is taken by an app of somebody else in
  the organisation, the new app gets the name with a short random suffix instead of the message "Diese Kurzadresse
  ist bereits vergeben".
- **A locked audience explains the level:** "Wer soll die App nutzen?" names the needed level with its meaning
  ("Q2 – Team-Apps bauen"), says in one sentence what a level is and links to "Meine Qualifikation".
- **One question, one set of words for who uses an app:** the submit dialog, the sharing tab and the settings all
  ask "Wer darf die App nutzen?" and say "Alle im Unternehmen" for the whole organisation. While a version waits for
  review, the sharing tab names whom it will open the app to (`after_review` in `GET /apps/{id}/shares`) instead of
  "mit niemandem geteilt".
- **The builder heading follows a rename:** the heading, the way back and the phone link of the simple builder show
  the name from the settings at once instead of the name the app had when it was opened.
- **A fresh sign-in no longer ends the submit dialog:** when the platform asks to sign in again before submitting,
  the builder opens the dialog again at the step it left once the sign-in is done (kept for 15 minutes in this
  browser).
- **No workflow is picked for the author:** "Ablauf starten" asks which workflow before it is added, also when only
  one is offered, and "An einen Ablauf übergeben" starts with an empty choice. Both say plainly that a
  missing workflow does not exist yet and that the administration of papaia Flow sets up new ones; the block's
  settings say so too.

- **Every administration page in the sidebar:** overview, app inventory, access simulator, kiosk devices, settings,
  role mapping and Studio's own audit log (without a manager) have a row; the pages that show the running platform
  form the new group "Betrieb" / "Operations".
- **Inventory rows open the app for the platform administration:** platform administrators read one app's metadata,
  releases and owners (`GET /api/v1/apps/{id}`, `/releases`, `/owners`), never drafts or history; app links elsewhere
  are shown only to roles that can open them.
- **Group simulation answers:** "Simulate" in group mode says why it cannot run (no version, versions not loaded) and
  checks every declared permission, models, storage and exports included; the RBAC overview lists them
  (`AppAccessOut.scopes`).
- **Four eyes with names and reasons:** the reason of an approval lands in the audit log as that of a rejection does;
  the change list names proposer and decider and shows the reason (`ConfigChangeOut.proposed_by_name`,
  `decided_by_name`, `decision_reason`); the clearances page shows its requester a rejected proposal with who decided
  and why, and calls a clearance that is not in force yet new.
- **Empty kiosk start page says why:** no app assigned to the device, or apps assigned but none shared with the person
  (`kiosk.assigned_apps` in `GET /gw/v1/session`, a count only).
- **Review page in words:** data classes in changes read in words, a model shows as one row, and a private app says it
  is used only by the person who built it.
- **Emergency stop names the role** that may trigger it and links the role mapping.
- **Review page on a phone:** the decision comes right after the summary and the code changes stay closed until
  opened; the claim button reads "Claim review"; the approval asks to confirm the presentation only when the version
  runs and can be opened; the risk heading speaks of the tier like its badge.
- **Apps on the phone's start screen:** an open app on a phone now asks for `viewport-fit=cover`, so the shell's
  safe-area insets keep it clear of notch and home indicator; the documents of the frame did not ask for it, and every
  inset was zero. The document also names the app as installable for Chromium (`mobile-web-app-capable`), sets the
  status bar style and colours the bar in the colour of the app's symbol (`theme-color`). "Try again" on the offline
  page opens the same address instead of the catalog, so an installed app stays in its own window. The entry in the
  app's bar is now called "Als App auf dem Handy speichern" / "Save as an app on the phone" on every width (ADR-0105,
  amendment 2026-12-30).

## [0.3.0] - 2026-12-29

First published release, for papaia core 1.16.0. Version 0.2.0 was never published: there is no
tag and no image of it, and 0.3.0 contains everything its section below lists. A note on an update
from 0.2 concerns only installations built from the sources of that version.

### Security

- **Review after going live:** a new version no longer ends the open review of the version it replaces. The
  review passes on with its deadline until somebody decides, an overdue one acts on the version that runs, and
  every review shows all changes since the last version that met its requirement (ADR-0108).
- **No way around an approval:** every way to a running version asks today's rules in one place (ADR-0109).
  - A private version no longer puts a waiting share in force, and an app that is shared is reviewed like one, whatever
    reach its manifest names. When an overdue version turns private, its shares wait again.
  - A version that owed its review owes it again after a rollback, promotion or restore, with the old deadline. A version a
    review rejected cannot be promoted, rolled back to or restored.
  - An older commit, a restored state, a new draft and a copy of a copy keep the mark of an uploaded file, and whoever wrote
    the files in them cannot approve them.
  - A delegated approval ends when the identity provider reports a change of the giver's groups.
  - Tightened rules also count for versions that were accepted and do not run yet. Then `:promote` and `:rollback` answer
    with `pending_review`, and the running version stays. A group nobody of which has signed in counts as large.
  - A late approval no longer replaces a version that went live meanwhile: the version stays approved, the owners are told and
    decide (`waits_for_owner`). Two entries for the same group are two approvals.
  - After a rejection every version others can open is reviewed before use until one is approved. Going back to an earlier
    version in between starts no new deadline.
  - A copy can be decided after its original was erased: it keeps the authors as pseudonyms. A reviewer can always reject.
  - A decision and a promotion at the same time no longer block each other. Database migration 0038.
- PostgreSQL comes from an own image, `papaia-studio-postgres` (ADR-0101): the official PostgreSQL 16.16
  image on Alpine without the Go helper `gosu`, with the fixed busybox and `krb5-libs`. The scan
  finds nothing on both platforms, and the 26 exceptions in `.trivyignore.yaml` are gone. Server, sort
  order, entrypoint and data directory stay as they were. The image runs as `70:70` and refuses to start as root.
  `POSTGRES_IMAGE` and `PAPAIA_STUDIO_POSTGRES_IMAGE` still name another image; Compose builds the
  image with the one-shot service `postgres-image`.
- **Chart:** the backup job runs `papaia-studio-postgres` as `70:70` and uses `global.imagePullSecrets`.
  `backup.image.repository` and `tag` are empty by default; a repository of your own needs a tag.

- **Photos** are readable only for the person who took them and for whoever may read an entry that holds them
  (ADR-0104). Until now every user of an app could read a photo of that app whose id they knew. An app that
  shows photos to others without keeping their id in a table column of the type `attachment` has to do so.

- **Reviews** also see what a page hands over to a workflow, the checks and limits for read documents, what a model
  reads there, who an entry can be assigned to with which fields, and the class of photos and speech. A release that
  changes only one of these waits for a review (ADR-0104).
- **Reviews** also see other labels of tables, fields, values and steps that existed before, and other values for a
  connection or a workflow: the arguments of a row action, fixed arguments of a source, the inputs of a start button.
- **Hand-over:** an entry that somebody changed between the first and the second try no longer goes to papaia Flow
  unseen in an app without a model; the person sees it first. An entry sent once more after it was deleted is not
  stored again (ADR-0104).
- **Limits for read documents:** a yes/no, or a choice the text does not name word for word, no longer turns the
  traffic light green before a person has confirmed it with "Value is right" or changed it (ADR-0103).
- **Assigned entries:** people with the same name who can take an entry have a short code behind it, in the list and in
  the confirmation. After 500 assignments and withdrawals an entry cannot be assigned again, and the app says so (ADR-0104).
- **Confirmation** of a write into a connection shows every argument that is sent. All confirmations show the names of
  table and fields below their labels, name the conditions of a filter by columns, make invisible characters visible and
  say how many characters of a long value are left out. A text full of emoji can be confirmed (ADR-0079, ADR-0104).

### Added

- `company_memory: true` on an `llm` permission (off by default): the platform adds what the
  company keeps to the model requests of the app, up to the class of the request
  (`x-papaia-memory: company`, ADR-0102). Not possible together with an `egress` permission.
- **Example workflows for papaia Flow:** `docs/guides/examples/flow-driver-order.yaml` and
  `flow-delivery-note.yaml` go with the templates *Driver orders* and *Check a delivery note*. A person decides and
  finds the link to the entry in the task.
- **Four eyes without the papaia platform:** `PAPAIA_STUDIO_FOUR_EYES=off` (Compose) or `governance.fourEyes: "off"`
  (chart) lets one administrator run Studio alone. The default stays `on`; within the platform only its own setting
  counts (ADR-0106).
- **Models in the administration** (ADR-0110): add, change, switch off and test language models under *Data catalog →
  Language models*, without API, seed directory or shell. New entries and changes wait for approval, by a second
  person while four eyes are on. The form asks where the gateway finds the key and never takes the key itself. *Test* sends an approved model a fixed
  question and, if it reads images, a made-up picture, and says in one sentence what is wrong; the trail records it
  as `llm_model.tested`. In the papaia stack the page names what the operator has to do first.
- Emergency stop by name: apps, versions, owners, integrations, platform sources and data views are found by typing
  their name, and the name confirms the stop; a pasted identifier still works, and the whole organisation still needs
  its identifier. `GET /api/v1/killswitches:targets` gives the role `killswitch` names and ids for this and nothing else.
- An open app shows after at most about 12 seconds that it was stopped, also on a display nobody touches, and a display
  opens it again after the stop was lifted. `GET /gw/v1/halt` takes the open app and answers `app_stopped`; this costs no
  request more than before. The gateway refuses the calls of a stopped app within 2 seconds as before.
- **Approval rules** (ADR-0109): administrators choose for team apps "no approval", "live first, check within N days"
  or "before use", and for personal or confidential data, sending and writing "live first" or "before use". They name
  people, groups of the directory or roles, any one of whom decides, and can ask for a further approval for a connection, a data
  source, a target or a team. Without rules nothing changes, and choosing a profile keeps them. Harmless and specially protected
  apps, uploaded files and the works council cannot be configured. API: `GET /api/v1/approval-rules`,
  `PUT /api/v1/config/approval-rules/default`.
- The page "Approvals" in the administration sets the approval rules in plain words: two templates to start from, one search
  for people, groups and roles, a summary before saving, warnings when nobody can approve, and the running apps below today's rule.
- Approval rules as configuration as code: `kind: ApprovalRules` for `papaia-studio admin apply` and `export`. The command
  line only proposes a change; it is confirmed in the console.
- People named as approvers are part of access and erasure requests. An erasure replaces their name in rules, versions and
  reviews by a pseudonym; decisions stay, and a rule that named them waits and warns (ADR-0109).
- People who approve by name or through a group can name a deputy among those named with them.
- Before submitting, the author reads in one sentence who approves the version and when, or that nobody has to.
- Administrators can reassign an open review to the people the rules name today, with a reason; they get a task when
  nobody can decide a review or a rule.
- An approval the author gave herself is shown as "Approved by the author".
- Every app can be put on the home screen of a phone under its own name, symbol and colour and opens
  directly (ADR-0105). Authors choose them under "On the phone" (`spec.home_screen`); the frame bar and the
  builder show a QR code, the steps for iPhone and Android, or the browser's own installation. The web app
  manifest of an app (`GET /api/v1/apps/{app}/manifest.webmanifest`) answers only people who may open the
  app. Apps still need a connection.
- Block apps are made for phones: the screens are a bar at the lower edge, the rows of a table are cards
  with a list for sorting, fields do not make Safari zoom, and an open app takes the whole page. Published
  apps get this with their next version.
- Entries that go on to a workflow (ADR-0104): a form saves an entry and hands it over to papaia Flow in one
  step. An entry starts at most one workflow, also after a lost answer, a second try or a time without a
  connection. "My requests" can list the entries of a table with their state and a button to hand over later;
  a link in the workflow opens the entry with its photo for people who may see it. The template "Driver orders" is
  usable before the workflow is enabled. SDK: `store.insert` with `process`, `flow.submit`, `flow.entries`. App tables get
  the system column `_flow` when a release is first used.
- Entries assigned to a person (ADR-0104): whoever has the new right `assign` gives an entry to somebody of the
  directory. That person sees it next to their own entries, confirms it step by step with time and optionally a
  photo, and can change nothing else about it. The building block "Assigned entries" shows both sides, and the
  template "Driver orders" has "My orders today" and "Assign orders". Who assigned, changed and confirmed an entry
  and when is kept with it, and privacy requests cover it. Manifest: `assignment` of a table, `rows: involved` and
  `assign` of a grant; an app with such a table needs a retention period. SDK: `store.assign`, `store.assignees`,
  `store.assignments`, filter `_assigned`. An entry a person has not confirmed yet is a task in "My tasks" of the
  console and the other modules; it names the app, never the entry. A page can be left out for people without a
  right (`onlyFor`), which is a convenience and no protection. App tables get the system columns `_assignee_sub` and `_trail`.
- Forms have the switch "Record without a connection too".
- After an answer of a language model, Studio asks before a mail, a webhook, a start or a decision in papaia Flow and
  before changing, assigning or deleting entries, and shows target and content (ADR-0104, amends ADR-0082). Until now
  these were refused. Conditions and recipients that do not fit into the dialog are counted. It names
  tables, fields and values as the app does, and an entry by its content instead of its id.
- Studio works with the other modules of the platform without settings (ADR-0091): the gateway finds
  papaia Flow and papaia Data in the platform catalog and follows it without a restart, offers its tasks
  to Mein Bereich and Flow and the person's apps to Flow, and translates the roles
  `studio-member`, `studio-author`, `studio-reviewer`, `studio-admin` and `papaia-auditor`, in the papaia
  stack also the older name `reviewer`. **People with the role `reviewer` in the papaia realm can then
  approve releases of every team** (`docs/operations/upgrades.md`). A module that is missing, stopped or
  without a confirmed pairing gives a quiet state. `GET /gw/v1/me/tasks` names the source in both languages
  (`source_labels`).
- "Request with approval" without code (ADR-0092, ADR-0095): the building blocks "Start workflow" and "My
  requests", the choice of a workflow with its fields in the builder, a request to enable a workflow, and
  the tab "Outgoing targets" in the administration. Flow targets work without address and connector
  where the platform offers Flow. SDK: `studio.flow.runs` lists the person's own requests with their
  state. Studio remembers for 90 days which workflows a person started (migration `0033`), and tells an
  author why a request was declined (migration `0034`).
- Submitting a block app asks per own table who may see and edit entries; the new grant subject
  `audience` means everyone who may open the app (ADR-0093). The check `store.unreachable` warns about
  a shared app whose table only its owners reach.
- The overview shows my tasks, my apps and new apps. An app or task opened from another module leads
  back there once that module passes on where the person came from: the gateway resolves `from` against the platform catalog and names the module and its
  address in the document (ADR-0084).
- Requests for correction (Art. 16 GDPR) from the personal area and from "My data", with
  `POST /api/v1/subjects/requests/{id}:close` for the coordinators and the trail event
  `subject.rectified`; every privacy request shows the date to answer by. One person has at most ten
  corrections open. Started and requested workflows in the
  personal area, with export and deletion.
- The workplace of the platform reaches the builder server with the person's platform token
  (ADR-0094). New functions `list_my_apps` and `list_my_tasks`.
- Format of block apps (`screens.v1.json`, all optional): more chart kinds, data sets, periods and
  drill-down, targets, comparison and trend for key figures, the blocks `filter` and `status`
  (ADR-0088), the section `display` for apps that only show data (ADR-0089) and the section `voice`
  for commands by voice or typed text (ADR-0090). The Python and the TypeScript validator now run
  the same cases.
- Dashboards in the block runtime: a filter per page, key figures against the period before, status
  lists and drill-down from chart or table. A part whose source was cut at 2000 rows says so, and so
  does a part that a filter does not apply to. The refresh button, the automatic refresh and the
  time of the data now appear in every app with a readable source, not only with papaia Data.
- Display view: "Show on screen" above an app or `/a/<short name>?view=display` hides the console, offers
  full screen, keeps the screen on where the browser can, and always shows the exit. Not on kiosk
  devices and not for tasks of papaia Flow. An ended session leads to the sign-in, not to old figures.
- Apps read documents (ADR-0103): the building block "Read document" takes photos or a PDF, a model that sees
  images copies the pages and fills in the fields, and the person compares and corrects before a new entry
  is saved. Values that were not read or are not in the text are marked. With the option "Check for dangerous
  goods", fixed rules look for UN numbers and other signs in the text and the fields; the app never says that
  goods are free of danger. "Check for hazardous waste" does the same for codes of the European list of waste
  (also when the asterisk was lost in reading), asbestos and tar. "Traffic light from your own limits" compares
  the checked values with rules of the author; a missing value or another unit is never good. The block also
  takes a dictated or typed text instead of pages. Templates "Check a delivery note" (with a
  choice to look for hazardous waste too) and "Check laboratory values", which holds no limits: until the author
  enters some, every result is "not decidable". SDK: `studio.media.captureDocument`,
  `studio.documents.read` and `imageModels` of `studio.app.info`; new bridge host hook `captureDocument`.
- Model catalog: a backend has the field `images`. **Pages go only to backends marked with it**; without one
  apps say what the administration has to do. Settings `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` and
  `PAPAIA_STUDIO_DOCUMENT_TIMEOUT` (Helm: `documents.*`). Guide: `docs/guides/documents.md`.
- Voice input through the shell: a recording dialog with visible state, level and time limit, and
  `POST /gw/v1/speech`, which has the recording recognised by a model of the existing catalog and
  drops it. Off until `PAPAIA_STUDIO_SPEECH_MODEL` names an alias; further settings
  `PAPAIA_STUDIO_SPEECH_MAX_BYTES` and `PAPAIA_STUDIO_SPEECH_TIMEOUT` (Compose, add-on, and Helm
  `speech.*`). **With it, recordings of people's voices go to the configured backend**; read
  `docs/guides/voice.md` before switching it on.
- Compose test overlay `docker-compose.speech-test.yml` (`make speech-test-up`, `make speech-test`): a
  stand-in with fixed answers takes the place of a speech model, so that voice input can be tried and
  tested end to end. It recognises nothing and is not part of a deployment.
- Guides for screens and voice input in German and English; the record of processing, GDPR,
  works-council, threat-model and exfiltration documents cover both.
- Manifest: `speech` as a second kind of the `media` permission, scope `media:speech`.
- Restore without a journal at the backup target: `erasure-replay` with
  `PAPAIA_ERASURE_TARGET=none` applies the local copy and reports it as `complete`, `behind` or
  `missing` (#28).
- `deploy/compose/scripts/init-env.sh` takes a project name, an image name prefix and host ports, so
  that a second stack runs on the same host.
- SDK: `studio.media.listen()` returns what the person said as text, `studio.ui.speak()` has a short
  text read aloud by a voice of the device. New bridge host hooks `listen` and `speak`;
  `createMockSpeech` answers them from fixtures.
- Starter apps `display` and `voice`, a dashboard starter with filter, comparison, trend and states,
  and the same kinds as neutral starting points. The preview's sample rows cover several months
  where a block works with periods, and suit filters and status rules.
- Templates `management-dashboard`, `wall-display` and `voice-app` over the demo connector, in German
  and English.
- Catalog cards mark apps that only show data and apps that can be operated by voice (`features` of
  `GET /api/v1/apps/catalog`).
- The records of processing (`GET /api/v1/exports/vvt`) list every app that takes speech; the backend
  and a possible third-country transfer are marked for the DPO.
- Metric `papaia_studio_speech_requests_total`. The session answer says with `speech` whether speech
  recognition is set up.
- Custom blocks: `ctx.filter(rows)` applies the filters of the page and `ctx.onChange(listener)` tells
  about a refresh, a changed table or another choice. A custom block with sources that ignores the
  filters is labelled "Not filtered by".
- A display that cannot be opened tries again every 30 seconds, and its app has the keyboard at once.
- The describe assistant builds dashboards, displays and voice apps. Comparisons, data sets, filter
  fields and voice commands that lack data are removed, and the summary says so.

- `labels` in `app.screens.json` names stored values for people (`paid` as "Paid") in tables, charts,
  filters and status lists; the builder edits it on the Data tab.
- The check before a release validates `app.screens.json`: a file the runtime would refuse, or a
  display app that asks for more than it shows, is blocked (`screens.invalid`,
  `screens.display_permission`). A display over its own, never filled table is a warning.
- The simple builder takes the fields of a function from its pinned output schema
  (`output_lists` of `GET /api/v1/builder/manifest-options`), finds the list in the answer, fills the
  preview of functions with sample rows and warns about unknown fields and displays that stay empty.
- Desktop preview at the width of a real screen, scaled to the pane, with a large preview without the
  side panes; displays appear in their own layout.
- The templates `management-dashboard`, `wall-display` and `voice-app` are in the console's gallery.
- `studio.app.info()` says with `speech` whether speech recognition is set up; apps then offer no
  microphone from the start.

- "My data" names how many workflows the person started from apps and asked to enable.
- Compose test overlay `docker-compose.suite-test.yml` (`make suite-test-up`, `make suite-test`): Studio in the
  mode `suite` beside a stand-in for papaia Flow that it finds in a platform catalog, and the calls of
  Mein Bereich, the workplace and Flow's console with exchanged tokens.

- Figures over a whole app table (ADR-0096): `studio.store.aggregate` counts, adds up and groups over
  every entry the person may read, by up to two columns and by day, week, month, quarter or year in a
  time zone; rights, row filter, data label and volume budget are those of `store.query`.
  `studio.store.query` lists the latest entries first with `newestFirst`, without telling the time of
  entry. A filter condition may hold a lower and an upper bound (`{ gte: 10, lt: 20 }`). The SDK mock
  calculates the same and takes column types under `columns`; `papaia-studio dev` fills them from the
  manifest.
- Key figures, comparisons, trends, charts, filter options and status counts of block apps cover the whole
  app table, also beyond 2000 entries; lists start with the latest entry.
- Value formats: say once per field whether a number is a currency, a percentage, a number with a unit or a
  code (`formats` in `app.screens.json`, ADR-0097). The simple builder proposes them on the Data tab
  and applies them only after a click.
- "Dashboard" and "Display" ask where the figures come from (company function, data view, or an own table
  with a form) and build the first page from the real fields (ADR-0098).
- Registered chat clients take effect: each has its own id, name, switch and highest data class
  (*Administration › Settings › External programs*, ADR-0099). Switching off and lowering apply within
  seconds, also to running connections, and need one person; adding, switching on and raising need a
  second one.
- During a platform update the gateway refuses what changes, sends or starts something (`503`,
  `STUDIO-HALT-003`) and the console says so; reading, signing in, model calls and setting an emergency
  stop go on (ADR-0100).
- Copy and erasure by the privacy coordinators cover started and requested workflows, favourites and
  recently used apps (migration `0036`). When the identifiers match no account, the request says that these
  lists are not covered (`matched_accounts`); without SCIM only the principal id and the person id match.
- The person reads the reason of a rejected copy, erasure or correction in "My data" and in the export.

### Changed

- **Model catalog:** an address with a user name, a password, `?` or `#`, and a name or key reference that looks like an
  access key, are refused (ADR-0110), also from the seed directory. Models stored earlier keep working and have to be
  corrected with their next change. Switching a model off or on withdraws a change of it that still waits.
- With the platform's four-eyes setting off, one person may give several approvals of one version in the tiers T and H.
  K always needs two people. An approval can no longer be delegated to somebody who worked on the version, and it ends when
  the person who delegated it may no longer decide (ADR-0109). Database migration 0037.
- **The platform setting `approvals.four_eyes` decides every approval** (Fidonis/papaia#808, ADR-0106;
  `docs/governance/four-eyes.md`). While it is off, **the default of the papaia platform**, the person who
  submitted something may decide it herself: policy versions, every configuration change (role mappings,
  chat clients, outgoing targets, models, clearances, weaker tenant settings, branding, not only
  connections), confirming and lifting the emergency stop, copies, erasures, corrections and rejections of
  privacy requests, and clearing a forced review duty; the trail event carries `selbstfreigabe: true`. While
  it is on, always in `kritis` and when the catalogue cannot be read, a second person is needed as before.
  Set it to `on` in the core before the update to keep the second person. `GET /api/v1/me` returns
  `four_eyes`; the console enables the decision buttons on the caller's own items while it is off, the
  requester's review roles appear in `my_roles`, and "My tasks" lists her own submissions. Console, command
  line and guides no longer promise a second person where the setting decides.
- The papaia add-on generates its six keys at install (ADR-0107, #19); an install without questions starts.
  Keys in `PAPAIA_STUDIO_*_KEY` stay in force and are never replaced. The gateway also reads keys in base64url.
- The control plane refuses to start (exit status 4) with a trail, signing or data key that does not fit the stored
  data, and names the variable. `PAPAIA_STUDIO_CP_ALLOW_CHANGED_KEYS` starts anyway when a key is lost (ADR-0107).
- **Registrations of chat clients stored earlier had no effect and take effect now.** Look through the list
  after the update. The names `papaia-studio-cli`, `papaia-studio-builder-mcp` and `papaia-work` can no
  longer be registered. Update gateway and control plane together (`docs/operations/upgrades.md`).
- A display over an own table becomes an app with an entry page, from every start point; "Show on screen"
  opens it on a screen.
- The governance trail records that a reason was given for a decision on a data subject request, no longer
  its text. Rejecting a copy or an erasure in the console asks for a reason.
- Decimals that arrive as text show at least two places and no zeros beyond them.
- The papaia add-on needs a core of 1.16.0 or later. With it every platform administrator becomes a
  Studio administrator; the duty roles stay a step by hand (add-on changelog).
- The papaia add-on reaches the model gateway under the neutral name `model-gateway` (contract
  generation 32, Fidonis/papaia#1009). Model entries that exist keep their address (add-on changelog,
  "Upgrade notes").
- Studio runs papaia-kit 0.6.0. It reads platform catalogs with widgets, model names of any form and
  classes lowered by an operator; an older kit refused the whole file and closed model routes and
  connections. The frame follows the shell of the kit: a symbol in every navigation row, a line with the
  platform and Studio release, the brand leads to the start page of Studio, and a band at the edge of
  the sidebar shows in a low window that more entries lie beyond it. Kit 0.6.0 is a visual release:
  papaia-manager 1.14.0, papaia-me 0.5.0, papaia-work 0.6.0 and this release go together.
- Refusals of papaia Flow have their own reasons in German and English, with field errors.
  `task.context` hands out the business values of a step only, no longer its whole configuration.
  `task.complete` may answer `completed: false` while others still have to decide.
- `find_apps` names `id`, `target` and `features` and links to `/run/<id>`.
- The settings for the works council's mail reminder are offered in the personal area only while the
  reminder is on.
- Numbers typed into forms, tables and process starts are read in the language of the app: "2.400" is
  2400 in German, "2,400" is 2400 in English. Before, "2.400" was stored as 2.4 and "2.400,00" was refused.
- Cards of one row have the same height. A pie or donut names at most six slices and adds up the rest
  as "Other"; a value keeps its colour across the charts of an app; charts no longer round to two
  decimals; counts have whole numbers on the axis.
- Decimals that connectors send as text are shown in the notation of the language, aligned right.
- A page of `store.query` without `order_by` starts behind the last row of the page before, so entries
  added between two pages neither repeat nor hide others. Page tokens of an older version stay valid.
- Answers of aggregating views carry `meta.small_groups_hidden`.
- Figures of existing block apps: an average or sum over entries without any number shows "–" instead
  of 0. A pie chart with values below zero, or without one above, shows only its table and says why.
  A chart that only counts is labelled "Count", even when
  `y` is set. Charts say how many entries hold no readable number.
- An answer of a tool that a row limit shortened carries `truncated: true`; blocks mark figures made
  from it as incomplete.
- The app address `?view=display` belongs to the console and no longer reaches the app.
- Photos take the class of the `media` permission that names `photo`, not of the first one.
- The console documents send `Permissions-Policy: microphone=(self)`, so that the shell's own dialog
  can record. App frames and the app host keep the microphone at `'none'`. An operator's proxy that
  sets this header itself has to follow for voice input.
- Add-on: the drop folder for data files is `addon-data/papaia-studio/file-sources` in the workspace of the core
  (`PAPAIA_WORKSPACE_DIR`) by default instead of `./file-sources`, because an upgrade brings a new folder and operator data does not belong between the files the add-on ships. Whoever has files
  there moves them, see the upgrade notes in `deploy/papaia-addon/CHANGELOG.md`.
- The block runtime refuses a sum, average, minimum or maximum over a table column that holds no
  numbers, as the server check already did. The server check accepts `id` as a field of a table
  block, as the runtime already did.

### Fixed

- **Submitting an app without a purpose** stopped at the automatic checks, two steps before the dialog asks for it. The
  way now leads on to the data sheet; the audience step no longer promises a review where the rules ask for none.
- **Dark mode and language as part of the papaia platform:** the buttons in the frame did nothing, because the page's
  content security policy kept their forms from leading to My area on its own host.
- **Compose stack:** the builder MCP server calls the gateway at its address inside the stack. It called the public
  address, where nobody answers inside the networks, so no chat client could sign in.
- **Idle timeout:** a page that is merely open no longer keeps its session alive (ADR-0111). Until now its own question for
  the platform halt renewed the session every minute, so the idle timeout (1 hour by default) never came, and on a kiosk
  only the browser ended an idle session. **People are now asked to sign in again after an hour without use**, also with an
  app open. Input, also inside an app, calls of an app and the display view count as use. The question itself reads the
  session from the database only every 30 seconds.
- Emergency stop for a single permission: the example in the hint was `tool:crm.*`, which stops nothing. It is now
  `tool:crm`; a permission covers itself and everything below it.
- A colleague can decide reviews of the profiles for small organisations: `peer` was missing in the request and in
  the console, and the page "Reviews" refused people without a review role.
- A live team version that nobody reviewed is shown as "No approval needed", one a review rejected as "Not
  approved", no longer as "Reviewed". The catalog names the risk of an app instead of who reviewed it.
- A preset tier without approvers no longer opens reviews nobody can decide; the approvers of the specification apply.
- **Load:** the catalog and the other lists of apps parse the manifest of a published version once and no longer
  for every request; rights, shares, state and reviews are read each time as before. With 500 published apps a
  catalog request takes 11 ms of CPU instead of 57 ms.
- **Several gateways:** gateways that start together on an empty key volume share one first signing key, and a notice
  by mail also reaches people who are signed in through another gateway.
- **Load:** the gateway read the system's root certificates again for every connector call, about 12 ms of CPU in
  which all other requests waited. It now reads them at most once a minute. In the load test on a laptop limited
  to 4 vCPU the 95th percentile of app calls at 30 virtual users fell from 300 ms to 42 ms
  (`docs/operations/high-availability.md`). The load test has the profile `hold`, which stays at the peak.
- **Fresh sign-in:** a confirmation that needs one, for example the approval of a pending change, now shows the button
  "Sign in again". Until now it only said so, and the person had to sign out and in by hand. The button is readable
  again as well: it had the colour of a link on the navy fill.
- **Table rights:** "Storage" offers the groups of the directory the author is not in, so that dispatch can see and
  assign the entries of an app built by somebody else. `GET /apps/{id}/share-options` names the `path` of each group.
- **Guides:** installation on core 1.15.0, the steps in Keycloak's admin console, which model alias can read images and
  how to add it, where table rights are edited.
- Nobody approves code they wrote themselves by way of a version that went live without a review. Authors now count
  since the last version a review approved, the same changes the reviewer is shown, no longer since the version
  before.
- **Reviewers see every change since the last version a review approved**, a first version as a whole. The page
  showed only the last saved step, often just the audience, while a changed text stayed invisible. New
  `GET /api/v1/reviews/{id}/code-diff`. The lines of the bundled runtime files load when a file is opened.
- The reason of a review decision can be read: by everyone who may read the review, and, for a rejection or
  requested changes, by the people responsible for the app with the version, without the reviewer's name. They
  also see which approvals are missing and until when, that the works council holds a version, and why; such
  a version is no longer offered for activation (`review` and `works_council` of a release).
- The *Share* page names who opens an app through the audience chosen when submitting and can end that at once;
  it said "not shared with anybody". Where the list under *Share* decides, submitting no longer promises
  access for the chosen audience. A version requested while a share waits is reviewed, so that the share
  takes effect.
- "My data" and requests of data subjects cover rows a person wrote, and find e-mail addresses in any
  spelling of capitals. **An erasure leaves rows the person only wrote in the app, and both sides are told.** A
  request shows who asked and their note; the copy contains profile, evidence and apps; a finished erasure says
  what was deleted, when and who confirmed it.
- The audit filtered by app contains the decisions of reviews, also those recorded before this version.
- The works-council feed says what happens next: a missing approval in the review, a decision that is needed,
  a version that was rejected. Silence on a rejected version no longer counts as consent for the next one.
- *Works council* and *Data protection* are in the menu; the role `dpo` exports the records of processing.
- Voice apps: a question that holds more than a known phrase ("How many customers in Hamburg?") gives no figure
  and names the words that were not understood; before, it answered with the unfiltered total. Without speech
  recognition the app says so from the start.
- Status lists put the highest (or lowest) value first within a state and name their order; the list said
  "the most urgent first" while the order of the source hid larger ones.
- The review and the app information call the permission `media:speech` a microphone, not a camera, and the
  data sheet counts recordings as data for a model.
- Dashboards and displays over a company function load as many entries as the function gives (mostly 100,
  before 20), and the builder says that figures may cover a part. Headings of columns and names of filters
  can be set and are no longer lost when a column is taken out.
- The first field of a form built on the default table has its label again for screen readers. Wide tables
  show that they go on and can be scrolled with the keyboard.
- "New for me" lists new apps of the catalog and no longer claims there are none. Key figures say "62.7% lower"
  instead of "−62.7% lower", and name a filter without a match as the reason for "–".
- `papaia-studio admin apply` says "waiting for a second administrator" for a change that is not in force, goes on
  after a refused document (exit code 1), leaves its own open proposals alone, and no longer drops
  `document_classification`, the key of a model backend and other optional fields. The configuration examples
  can be applied; `data-sources.yaml` is new, preset and role mapping left the directory.
- `PAPAIA_STUDIO_METRICS_TOKEN` reaches gateway, app host, builder server and control plane in Compose and the
  add-on; before, the shipped availability alerts could never fire there.
- *Administration > Overview* counts every required role and ends all sessions of a person ("End a person's
  access"); the guides named a page that no longer exists, and the console links to the user page only where a manager
  has one. The chart of security events shows its columns again, and the search page no longer claims for a moment
  that no page matches. The list of data views no longer tells everyone the
  owner's subject id.
- Guides: keys and start of the add-on, secrets and database URL of the Helm chart, SCIM at the proxy, and
  one list for cutting a release.
- The documented way back works for the stand-alone stack. The restore kept tables of the newer release, which left
  the app list of the newer release beside restored rest; it now creates the database anew. The backup covers
  the Git repositories of the apps, without which drafts could not be saved after a restore, and the upgrade
  names the version variable, without which the old images went on running.
- A chat client registration proposed in 0.2 under a name of the platform can no longer be approved; it had no
  effect but was listed as switched on.
- The release build no longer builds the console under emulation. Node crashed there now and then with "Illegal
  instruction", and the whole image build failed.
- The release build of the Python images is reproducible again. The parallel compiler of uv now and then wrote
  another bytecode file for the same source, so the pin check could fail without a change.
- Signing out of Studio in the papaia stack ends the platform session. Keycloak refused the way back and the
  person stayed signed in in every module (add-on manifest, `client_addresses`).
- Groups in the papaia stack: Studio's client sends full paths, so an app shared with a subgroup reaches its
  members and two groups of the same name are told apart. The builder offers a team once and by name; it
  offered internal ids and chose one as the team of a new app. Existing installations change one mapper
  (add-on CHANGELOG).
- In the papaia stack a group `papaia-studio-q<level>` gives the level, as the add-on's README says; only the
  attribute `ty_qual` did, which first needs an entry in the realm's user profile. The claim still comes first.
- The workplace can use the builder server (ADR-0094): asked under its service name, the server names the
  platform's identity provider as the issuer of its tokens (`PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER`, set by
  the add-on). It named Studio's gateway, and the workplace then sent no token at all.
- The console's rules for headings, lists and links no longer reach the platform frame: group titles and
  entries of the navigation and the page header look as in the other modules.
- `doctor` no longer says that a module refuses Studio when only its health check is missing, and names Flow 0.1
  as a version Studio cannot reach.
- `/healthz` of the gateway answers in the form of the platform (`{"status": "ok"}`).
- The add-on passes `PAPAIA_STUDIO_FLOW_TASKS_ENABLED`, which its README names, to the gateway.
- People without a qualification level in their token can build again: the console and the builder's address
  follow the level the control plane counts (base level of the preset, training), not the token alone. In the
  papaia stack no token names a level at first, so nobody saw "New app" there.
- Chat clients can sign in at a builder server installed with the Helm chart. The chart publishes it at
  `https://<host>/mcp`, while the gateway issued tokens for `<public URL>/builder/mcp`; it now reads
  `PAPAIA_STUDIO_BUILDER_RESOURCE_URL` as the server does.
- An app can reject a papaia Flow step that shows business values. Flow names every step with a form `form`;
  the gateway refused a decision on those, so the app could only send the form, which Flow counts as the
  first outcome.
- Reviewers see their reviews in Mein Bereich, the workplace and Flow. The tokens those modules exchange name
  no qualification level, so Studio answered with an empty list; it now uses the level of the person's last
  console sign-in (migration `0035`), shown under "My data".
- The first page after a sign-in no longer fails when one of its requests is slow. All of them write the record of
  the person; the lock lasted as long as the slowest request, and the others ended with an error after 5
  seconds.
- The catalog, its filters, "My apps" and "My data" read all apps in a fixed number of queries. Before, every app
  cost three of its own.
- Names in tables stay readable on a phone, the text about an empty table stays in view, and the frame bar says
  "1 area".
- The builder MCP server reaches the gateway in the add-on, the Compose stack and the chart: the gateway was
  never given the server's secret, so every sign-in of a chat client or the workplace ended at the builder
  server.
- `tests/smoke/smoke.sh` runs with the Bash 3.2 of macOS, and a run that breaks off no longer counts as passed.
- Saving in the simple builder no longer removes the rights of a table.
- Averages, minimum, maximum and numbers of different values from papaia Data are no longer added up
  across groups; the building block says so instead of showing a wrong number. A released app gets this
  with its next release. A selection Data cannot deliver no longer reads as "Data not reachable"
  (`STUDIO-DATA-005`), and filtered figures use the query form Data accepts.
- Approved and rejected Flow requests no longer show as completed; steps that name an app by its id open;
  a request sent after a reload starts a new run.
- Connections offered by the core can be connected, also behind the platform's certificate authority. An
  entry that does not fit answers 422 instead of 500, and the reason is shown in German and English.
- The text of gateway migration 8 no longer depends on the vendored kit.
- **A person removed from a group kept its rights in a running session** when the session had used a
  connector with token exchange: Keycloak then refreshes without a new ID token, and the gateway kept
  the groups of the sign-in. It now reads them from userinfo; a provider that names no rights there
  is reported in the log.
- Shared terminals: `/kiosk` and `/kiosk/enrol` open again without a sign-in. The gateway sent the
  browser to the identity provider first, so a terminal could not be enrolled or show its start page
  (ADR-0084).
- Signing out through the console frame's menu discards the entries that wait on the device, as the
  offline guide says. The form left the page without emptying the queue.
- The Python-based images upgrade `login` and `passwd` from bookworm-security (CVE-2026-150246).
- Development realm: the identity probe's audience is `mcp-identity-probe`, a name the exchange
  accepts. Token exchange with it was refused.
- "Dark mode", "Collapse side bar" and the language choice of the console frame no longer end on a
  bare "405 Not Allowed" page.
- The builder and the server check agree on duplicate form columns, the reserved column `id`, the
  period column of checklists, view parameters of different types and names ending in a line break.
- `make speech-test` and `make mail-test` take the address of the stack from the Compose env file
  instead of ending with "No tests found". `make check-release` also checks the Compose overlays.
- `make compose-up` and `docker compose up --build` build the images again: the standalone Compose
  file passes `VERSION` and `KIT_VERSION`, which every component Dockerfile requires, and the
  console image pins busybox `1.37.0-r35`, because `r32` left the Alpine branch.
- A stop or start of an add-on and a change of its approved callers no longer count as a changed
  platform source: no trail event and no notice to connector administrators (#17).
- Lifetimes in the refusal tests of the gateway count from the test, not from the collection (#18).
- The shipped `builder-clients.yaml` did not match the schema, and the guide promised a browser connect for
  LibreChat that the gateway does not offer.

### Security

- The policy switch `builder_clients_enabled` is now enforced; before, it was shown and stored without any
  effect. **Organisations that have it off (preset `large`) lose existing connections of chat clients
  with this update.** Off means: no connection, no new, renewed or exchanged token, and no request with a
  token that already exists, per tenant and within seconds. The workplace of the platform keeps the
  reading functions `find_apps`, `list_my_apps` and `list_my_tasks`. If the policy cannot be read,
  building is refused. Not covered are the command line and the console
  (`docs/governance/presets.md`).

### Known gaps

- In the papaia add-on two of the three channels for other modules stay off: the handover of an analysis from
  papaia Data and the use of apps by papaia Assist. The third, Studio's tasks in papaia Me and papaia Flow, is on.
  #21 follows up in 0.4.0.

## 0.2.0 - 2026-11-30

Never published; released as part of 0.3.0. It contains the 0.1 foundation (the pilot scope of the
roadmap, which was never released on its own) and the release 0.2 work, up to papaia core 1.10.0,
the kit release v0.1.0 and papaia-connect.

### Added

- Model routes bounded by the platform catalog (STU-04-A3, PLT-06): the gateway reads the class
  of every model gateway alias from the block `models` of `platform/services.json`
  (`PAPAIA_STUDIO_PLATFORM_CATALOG`, the kit's reader, at most every 30 s) and bounds each
  backend by the class of the route it calls: effective class = min(backend class, catalog
  class). Studio's own setting can only lower it; a lowered class applies within 30 s without a
  restart. A missing or invalid catalog, a missing or empty `models` block, a route the block
  does not list, an entry without `max_class` and a class that is not exactly a name of the
  scale close the route: every `llm.chat`, the builder alias and the explanation of a decision
  are refused with `class_policy`, even for public data, and each refused model call writes one
  `papaia.audit/1` row (`studio.llm`, alias, request class, `error_code`
  `class_policy.<catalog class>.<backend class>`), never content. 'Verwaltung > Datenkatalog >
  Modelle' shows an alias above the catalog class as bounded by the platform and a closed one
  as blocked (`platform_bound`, `platform_max_class` on `GET /api/v1/llm-models`). Stand-alone,
  without a catalog, Studio's own LLM catalog decides as before.
- Overview at `/` as Studio's start page (S-25, S-28 Nr. 1, STU-31): one primary action "Neue
  App", "Ihre erste App" with the three steps of the reference way, and on the first visit the
  welcome block `pk-welcome` with "Führung starten" and "Überspringen", shown once per person and
  never in a kiosk session or after arriving by an app link. The tour no longer opens by itself.
  Without build right the overview names reason and next step in one sentence and offers
  "Baurecht anfragen" (STU-31-A4).
- "Für Apps ist noch keine Anbindung freigeschaltet." in the builder's data tab while no
  integration is enabled for apps (STU-31-A8 after Ä-27, S-26 `studio.build.no_connection`): the
  contact point of the installation (from the session, `contact`), the hint that own tables still
  work, and "Freischaltung anfragen". `POST /api/v1/integration-requests` takes an empty body,
  needs the build right (`403 STUDIO-BUILD-001` otherwise), keeps one request per person and day
  (migration `0032`) and writes the trail event `integration_request.created` with the
  correlation id. Platform and integration administrators see the request as the task "Anbindung
  für Apps freischalten" (`papaia.task-item/1`, link `/admin/integrations`) until an integration
  becomes active after it.
- Accessibility baseline of this way in (STU-32-A2, PLT-61-A2): axe on the overview and the
  builder notice, a keyboard-only walk from the welcome to "Neue App" and through sharing with a
  group and submitting, with focus back on "Teilen" after the dialog; the console axe run of the
  end-to-end suite covers `/` in both themes and at 320 px.
- Console addresses of S-25 (PLT-74, RE-40, UXA-P01): "Meine Apps" at `/apps`, building at
  `/build/new` and `/build/{draft_id}`, a running app also at `/run/{app_id}`, "Meine Aufgaben" at
  `/tasks`, "Not-Aus" at `/admin/emergency-stop`, "Anbindungen freischalten" at
  `/admin/integrations` (the data catalog below it at `/admin/integrations/catalog`) and
  "Datenwege" at `/admin/data-paths`. The gateway answers every old path (`/my-apps`, `/builder`,
  `/inbox`, `/admin/catalog`, `/admin/kill-switches`, `/admin/halt`, `/admin/stop`,
  `/admin/connections`, `/admin/data-flows`, `/review`) with `308` to the new one, query and
  `from` kept, and `/admin/audit` with `308` to the manager's audit log. Studio's catalog entry
  names its targets `app`, `app_run`, `draft`, `handover`, `tasks`, `task` and `admin_url`
  (`admin`); the address of an app, draft, handover or Flow task opens only when its owner
  confirms the object for the person, otherwise the kit's state "Nicht gefunden oder nicht
  erlaubt" (`403`). Links in tasks, notices, the CLI and the builder clients use the new paths.
- `/help` in the frame (oberflaeche 3.5, PLT-80): Studio's terms with the definitions of the kit
  glossary, the version and the contact point of the installation (`branding.contact`), in
  German and English. `ui/pages.yaml` lists every page of S-25 with target, title, primary action
  and kinds; the page list passes every part rule of the kit.

- The frame draws the console navigation (S-24 Nr. 3, STU-30, PLT-77, RE-78): "Übersicht", then
  "Apps" with "Suchen", "App-Katalog", "Meine Apps", "Neue App" and "Meine Aufgaben", "Prüfen",
  and "Verwaltung" with "Not-Aus" first, "Anbindungen freischalten", "Werkzeugänderungen",
  "Datenwege", "Richtlinien", "Einrichtung", "Rollen vergeben (in Manager)" and "Audit-Log (in
  Manager)". The gateway shows each entry only to a person who passes its rule and answers the
  address of every other entry with `403` and the kit's state "Nicht gefunden oder nicht
  erlaubt". The manager rows come from the catalog's manager surface, filtered on Studio
  (`?module=studio`), and are left out without a manager. Labels are catalogue keys
  (`studio.nav.*`) in glossary terms; the wording of "Verwaltung", "Not-Aus", "Anbindungen
  freischalten", "Prüfen" and the manager rows comes from the kit's administration map. A new page
  "Suchen" (`/search`) finds the console pages a person may open and hands the words to the app
  catalog.
- The platform's glossary word check runs over Studio's texts (PLT-27, STU-30-A4):
  `scripts/i18n/export.mjs` exports the console catalogues to `i18n/export/{de,en}.json` (sorted,
  byte-stable, `--check` for a stale export), `i18n/glossary-map.yaml` names the keys of the
  mandatory places, and `make check-glossary` (part of `make lint` and CI) runs the kit's stages
  W1-W5 over the export and the TSX text nodes and W1 over the gateway's messages, the mail
  templates and `docs/guides`. The 872 known findings stand in `ui/words-known.yaml` per file,
  rule and term; the check fails on a new finding and on a changed count, so the list only
  shrinks.
- The kit frame's forms work (PLT-28, STU-30-A3/A5, STUDIO-036). `POST /_kit/sidebar` keeps the
  sidebar state in the browser's `pk_sidebar` cookie (`HttpOnly`, `Secure`, `SameSite=Lax`) and
  writes one `papaia.audit/1` row that names the setting, not the value. `POST /_kit/appearance`
  and `/_kit/language` change nothing in Studio: language and appearance are the platform's
  setting, which My area changes, so they lead there (`303` to the `me` surface of the catalog;
  standalone to the overview). Every form needs the session (otherwise sign-in and back to the
  page), its `pk_csrf` (403), the own origin (403) and exactly one allowed value (400). The
  account menu's sign-out ends at the kit's page `/_kit/signed-out` with the installation's name;
  set `PAPAIA_STUDIO_OIDC_POST_LOGOUT_REDIRECT_URL` for another address. Each console document
  names its profile (`<meta name="papaia-studio-profile">`).
- Every console page has its own title, heading and breadcrumb in the first byte (UXB-P11, S-24,
  STU-30, PLT-25). The console build writes `dist/routes.json` from the router table (pattern,
  title key, breadcrumb keys, German and English texts); a page without a title key fails the
  build. The gateway image carries it (`PAPAIA_STUDIO_CONSOLE_ROUTES`, the gateway does not start
  without a valid one), matches the path as the router does and renders `h1`, `<title>`
  (`<page> – Studio – <installation>`) and the breadcrumb in the request language. The name of an
  app in a title ("<app> bearbeiten") is read from the control plane with the person's rights; the
  page of an app the person may not see stays refused (`403`) and never names it. A path no page matches answers 404 with
  "Nicht gefunden oder nicht erlaubt" in the frame. In the browser no page renders its own `h1`:
  each route change hands the title to the kit's `pkShell.update`, the breadcrumb goes above the
  frame's heading with client-side links, and a page's actions go into the frame's `.pk-actions`.
- Empty, loading and error states follow the kit's patterns 6 to 8 (STU-33, PLT-07, PLT-73,
  PLT-76): the catalog, "Meine Apps", "Meine Aufgaben", the available sources and the version
  history say in one sentence what appears there and offer one action; a load shows after 0.3 s,
  says it is slow after 10 s and ends with a message after 30 s; every error message has three
  parts (what happened, one action, "Kennung" with the correlation id the gateway logs). Studio's
  code list maps module and server codes to the kit's error classes; the fixed texts come from the
  vendored kit (`src/i18n/kit-messages.json`). The pages "Kein Zugang" and "Nicht gefunden oder
  nicht erlaubt" use the kit texts. Four admin texts that showed a path, a key word or a bare
  number were reworded. The console gives up a read (GET) that does not answer after the kit's
  abort time of 30 s; writes are not cut off. Pages that read from Flow or Data name the module
  when it is not reachable, and a failed write adds the kit's consequence sentence.
- "Meine Aufgaben" shows the tasks of Studio, Flow and Data as one list with one count, the same
  as the personal area and Flow (STU-22, PLT-81). The gateway's new `GET /gw/v1/me/tasks` merges
  them with the kit collector `papaia_kit.tasks.collect()`: Studio's own tasks from the control
  plane for the session's person, Flow and Data where the platform catalog
  (`PAPAIA_STUDIO_PLATFORM_SERVICES_FILE`) lists them, each with the person's token exchanged for
  exactly its audience. A module that does not answer is named in a hint line ("Flow ist gerade
  nicht erreichbar. Aufgaben aus Flow sind gerade nicht abrufbar."), without older items. A Flow
  step served by a Studio app opens at `/tasks/<id>`; other items open in their module over
  `https`, or name the module when the catalog gives no address. The menu count is the
  collector's and refreshes every 30 seconds.
- The console frame comes from the gateway with the kit shell (S-24 Nr. 1, STU-30, PLT-25,
  ADR-0084). The gateway renders every console document with `papaia_kit.ui.render_shell()`:
  brand, module switcher, navigation, footer and page header of the kit, language and appearance
  in the first byte (`pk_ui`, `Accept-Language`), display name and roles from the session's ID
  token, the session's CSRF token for the frame forms. The console bundle is the content of
  `main#pk-main`; its entry script and stylesheets come from the console build's Vite manifest,
  which the gateway image carries (`PAPAIA_STUDIO_CONSOLE_MANIFEST`); without it the gateway does
  not start, and the add-on action `doctor` reports a console image of another build
  (`studio_console_manifest`, `PAPAIA_STUDIO_DOCTOR_CONSOLE_ORIGIN`). A signed-out browser goes
  through the sign-in and back to the same path; `next` is dropped, `from` kept only when the
  kit resolves it. The policy of a console document names the entry script by path; nothing
  inline. `/_kit/<kit version>/…`, `/_kit/specimen` and `/_kit/brand/logo` are the gateway's;
  the frame's sign-out posts to `/auth/logout`. In the papaia add-on the gateway reads the
  platform catalog read-only (`PAPAIA_STUDIO_PLATFORM_CATALOG`): switcher, module names and
  brand; standalone and Helm show `PAPAIA_STUDIO_INSTALLATION_NAME` and no switcher entries.

- Model output is data (PLT-60, ADR-0082). After an app received an answer of a language model
  (`llm.chat`, or rows of an app with model access), no effect of that app instance runs without
  the person: a write or delete through `data.call` takes the shell's confirmation dialog (built
  from the call) and its first answer carries reason `model_output_effect`, module code
  `STUDIO-SAFE-001`; `store.update`, `store.delete`, `egress.send` and `task.complete` (a Flow
  approval decision or form step) are refused with
  `confirmation_required`, the same reason and a `confirmation` card built from the call; nothing
  reaches the target system. Breaking for apps that declare `llm`: a `store.query` followed by
  `store.update` or `store.delete` in the same frame is refused as well (the same holds after
  `export.create` with `table`), and a Flow step app that calls `llm.chat` cannot complete its
  step without the person. Model answers reach the
  app without foreign addresses ("[address removed]") and without foreign markup: a tokenizer
  reads the markup, only allowed elements and attributes on own addresses are written anew, URL
  attributes are resolved as a browser does (tab, LF and CR removed, `\` as `/`), every other
  tag stays as text that cannot open a tag; in text, addresses are removed also without `//`
  (`http:host`) or encoded (`&#47;`, `%2F`, `h&#116;tp:host`, `h&#9;ttp:host`). Studio's form of
  the kit's corpus of injected instructions (`services/gateway/tests/injection/`) and a driver for
  `papaia-kit conformance injection` run through the real gateway.
- Kit 0.1.0 in the console and the design gate (PLT-83, PLT-24, STU-30). Every console page
  carries `<meta name="papaia-kit" content="0.1.0">` and loads `/_kit/0.1.0/css/papaia-kit.css`
  before its own styles; the console serves the kit's stylesheet, fonts, symbols and scripts
  under `/_kit/0.1.0/` from the vendored wheel and the specimen page under `/_kit/specimen`.
  `ui/pages.yaml` lists the console pages by feature in the kit's form. The CI job `design` runs
  `pk-conform --design` of the vendored npm package over these pages in both themes, without a
  repository secret; `ui/design-known.yaml` lists the remaining findings with their ticket.
- Audit rows for writes with one correlation id up to the target server (STU-05, PLT-19;
  ADR-0081). The gateway accepts `X-Papaia-Correlation-Id` with the kit's rule (an invalid,
  oversized or key-shaped value is replaced by a new UUIDv7), echoes it, and sends it to every
  connector as the header and as `_meta.correlation_id`. Every writing or deleting `data.call`,
  every `egress.send`, every app store write and every refused `data.call` produces one
  `papaia.audit/1` row (`role: caller`, `sub`, `azp`, `catalog_id`, `operation`, `effect`,
  `result`, `error_code`) through the kit's `AsyncAuditWriter` into `gateway.audit_outbox`
  (gateway migration 8), delivered to `papaia-audit` over mutual TLS once
  `PAPAIA_STUDIO_AUDIT_INGEST_URL` and `PAPAIA_STUDIO_AUDIT_TLS_CERT`/`_KEY`/`_CA` are set.

- Co-authors, the deputy rule and the inventory (OPS-24, OPS-18; S-14 Nr. 2 and 4, GV-16 to
  GV-18; `docs/governance/co-authors-deputy-inventory.md`). Owners invite co-authors
  (`/api/v1/apps/{id}/co-authors`); later commits name them, so they cannot review the version
  while four eyes are on and are flagged `selbstfreigabe: true` when they approve while off.
  Submitting an app that writes, sends or deletes needs an active deputy other than the owner
  (`422 deputy_required`, `STUDIO-DEPUTY-001`, trail `release.deputy_missing`).
  `GET /internal/v1/tenants/{tenant}/inventory` serves `papaia.inventory/1`, validated against the
  kit schema. Migration 0028 adds `app_co_authors`.
- Writes into connections from apps, also without code (STU-03, PLT-72; ADR-0079). Every
  writing `data.call` waits for the shell's own confirmation dialog (connection, function,
  object; deletes say "endgültig", writes that reach others name who; focus on "Abbrechen";
  Escape and a click beside the dialog cancel). The gateway sends nothing without a single-use
  confirmation token bound to session, release and the exact arguments (60 s, envelope field
  `confirm`) and answers a confirmed write with a receipt ("Ausgeführt am <Zeit>. Kennung:
  <id>") and, for functions with a declared reversing function, "Rückgängig" for 15 s. Tokens
  and receipts never reach the app. A refusal by the source is `downstream_denied` with module
  code `STUDIO-RIGHT-001`. Connectors carry `write_actions` (effect, title, object argument,
  undo, affected); connections from the platform catalog take them from the catalog. Table
  blocks take a row `action`, which the derived manifest declares as a write or delete tool
  permission. `ui/write-actions.yaml` lists the classes of writing actions.
- Platform emergency halt and two-person lifting of kill switches (STU-12, PLT-61, OPS-20,
  KE-15; spec S-06). The gateway reads the platform's `halt.json` from the read-only folder
  `PAPAIA_STUDIO_HALT_DIR` (papaia add-on: the core's `state/` folder at `/run/papaia-halt`)
  with one `stat` before every write, send, delete, model call (apps and builder) and flow start,
  and refuses them with `killed`, reason `platform_halt`, module code `STUDIO-HALT-002`; reading
  stays possible. A file in another format, a symbolic link and a missing folder count as an
  active halt. Platform notices stay queued during the halt. `GET /gw/v1/halt` gives the console
  the flag for the fixed notice on every signed-in surface (shell, app runner, Flow task, kiosk);
  applying builder proposals and preparing assistant drafts are refused too. Lifting a kill switch now takes two people: one
  requests it with a reason (`kill.lift_requested`), a different person completes it
  (control-plane migration 0029). Refusals by an app-wide switch carry `STUDIO-HALT-001`, by a
  switch on a connection `STUDIO-SOURCE-004`.
- Notices of review results and shared apps (S-14 no. 5, 6; PLT-78, PLT-84; ADR-0080). A decided
  review queues one notice for the author ("Aufgabe: Prüfung <App>", never the reason) and one
  for the people and groups a share newly reaches ("Aufgabe: App ‚<Titel>‘ ansehen"). With
  `PAPAIA_STUDIO_SHARE_NOTICES_ENABLED` the gateway reads each person's preference from `prefs`
  as `svc-studio-notify`, sends a mail (first line "Aus Studio", sender name the installation's
  name) or a signed hint to `assist-api /hooks/studio`, falls back at once, holds named people
  back during quiet hours, and looks group members up at `papaia-people` with the deciding
  person's token (at most 50; more, or no lookup configured: task entry only; the list is never
  stored or logged). Each notice ends in one trail event `studio.share.notified` or
  `studio.review.notified` with counts and no names. "Meine Aufgaben" lists "App ansehen:
  <Titel>" for 14 days after a share took effect, until the person opens the app; an opening is
  recorded only for people who have that task, and the job `shared_app_views_purge` drops records
  after 14 days. A notice given up after five claims leaves one trail event (`given_up`). During a
  platform halt no notice is claimed; they stay queued. The
  service account's token endpoint must be https and on `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST`;
  `PAPAIA_STUDIO_ME_URL` is required while notices are on. Control-plane migration 0030
  (`studio_notices`, `shared_app_views`, `app_shares.from_manifest`).
- Flow runs and steps (STU-20, STU-21; ADR-0077, `docs/contracts/studio-flow.md` version 2).
  `studio.flow.run(target, runId)` shows the state of a run the person started (running,
  waiting, approved, rejected, completed, ended); runs of other people are `not_found`. Starts
  and signals carry an `Idempotency-Key` and the origin label `Studio / <app>` (plain ASCII of at
  most 120 characters: "Anträge" becomes "Antraege", a long name is shortened, the release id of
  a decision is kept). Run ids are Flow's integer ids. A Flow approval
  or form step can be served by a Studio app: `/tasks/{task}` in the console asks Flow as the
  person, binds the app's frame to that one task (`POST /gw/v1/frames` with `task_id`, gateway
  migration 7), and the app reads `studio.task.context()` and sends `studio.task.complete()` once;
  a second submission answers "already done", another task id is refused. Release documents
  carry the release `number` for the lowest release a step names.
- Studio as a task source of "Meine Aufgaben" (STU-22, PLT-81, ADR-0066).
  `GET /api/v1/me/tasks` answers exactly the shared format `papaia.task-item/1` (no `truncated`
  flag, at most 2000 items, one-line texts, timestamps with an offset) and the new
  `GET /api/v1/me/tasks/summary` answers `open`, `overdue` and `revision`. Both list only the
  person's own tasks and take no query parameter; a review someone else has claimed leaves
  everybody else's list. With `PAPAIA_STUDIO_TASK_SOURCE_ENABLED` the gateway accepts the person's
  exchanged token (audience `papaia-studio`) from `papaia-me`, `flow-console` and Studio's own
  gateway on these two routes only (channel `tasks`): any other route answers 403, and the control
  plane checks the channel again.
- Version history with compare, restore and export (STU-09, STU-10, ADR-0078). Any approved
  release can be restored as a new release (`POST /apps/{id}/releases/{release_id}:restore`,
  recent sign-in) with `restored_from_release_id`; with more rights than the running release it
  waits for a new review and the running release stays. Two releases can be compared
  (`GET .../compare/{other_id}`: capability changes and changed files), and a release can be
  downloaded as a ZIP archive that the import reads unchanged (`GET .../archive`). Trail events
  `release.restored` and `app.exported`. The versions page lists released versions with
  "Compare", "Download" and "Restore". A version that would hide a column of an app table gets
  the warning `store.data_hidden` before release; the data stays stored. Migration `0023` adds
  `releases.restored_from_release_id`.
- Apps read connections with the identity and rights of the acting person (STU-02, STU-04,
  PLT-45; spec S-04, security §2.6). A shared app acts as the person viewing it, never as its
  author. Connectors connected from the platform catalog read only with the person's token
  exchanged in the core realm: the gateway refuses every other mode (`unavailable`, security event
  `platform_connection_auth_refused`) and the control plane refuses such a change
  (`platform_connection_needs_exchange`), also when the request leaves the origin out. An
  exchange starts only from a session token that names the session's person
  (`PAPAIA_STUDIO_CLAIM_SUBJECT`); otherwise the call ends with `session_expired`, reason
  `person_token_mismatch`, and nothing reaches the issuer or the source. A core-realm token that
  lives longer than 300 s is not sent. Exchanged tokens are cached per session *and* person.
- Backup declaration and erasure journal (STU-37, PLT-66; core contract generations 13 and 14).
  The add-on manifest names every volume with `backup: include|exclude` and a reason (database,
  bundles, version history and STS keys in; local journal copy and key copy out) and declares the
  restore action `erasure-replay` (service `papaia-studio-lifecycle`). Owners delete an archived
  app with its data through `POST /api/v1/apps/{id}:erase` (step-up, trail event `app.erased`);
  after the commit its version history and its unshared bundles leave the volumes as well. Lines
  of a request the person filed themselves name them by the HMAC of their subject.
  That deletion and each row erased on a data subject request write one line to
  `<backup target>/erasure-journal/studio.jsonl` through `papaia_kit.erasure` before they commit;
  a journal that cannot be written refuses the deletion (503 `erasure_journal_unavailable`).
  `papaia-studio-control-plane erasure-replay` applies every line after the database's applied
  seq (table `erasure_applied`, migration 0025) again and records `subject.journal_reapplied`
  per tenant; exit 1 keeps Studio down. At start the control plane compares its database with
  the journal: behind it, every request gets 503 `PK-UPSTREAM-001`, `/readyz` reports
  `state_epoch_behind` and no job runs until the core calls `POST /internal/lifecycle` (mTLS,
  caller `papaia-lifecycle`). New settings `PAPAIA_STUDIO_CP_ERASURE_KEY_FILE`, `_TARGET_DIR`,
  `_LOCAL_DIR`, `_MIRROR_DIR` and `PAPAIA_STUDIO_CP_LIFECYCLE_CALLERS`; add-on setting
  `PAPAIA_BACKUP_DIR`.
- Sharing by identity provider group with revocation deadlines (STU-11, PLT-68). Who may open an
  app is kept in `app_shares` (migration 0026), outside the manifest: only me, named people, groups
  of the platform directory `platform/groups.json` (`PAPAIA_STUDIO_CP_PLATFORM_GROUPS_FILE`, bound
  to the group id, technical groups never offered) and the whole organisation. Widening takes effect
  with the next approved review; "only me" and revoking act at once. A share that takes effect or
  is revoked moves the policy version, so the gateway drops cached releases at its next poll; the
  release cache lives at most 15 s (`PAPAIA_STUDIO_RELEASE_CACHE_TTL`, default lowered from 30;
  higher values are refused, see Changed).
  Until the first share takes effect the manifest reach applies; it is then copied into shares
  once, and the copied team share keeps admitting the team's SCIM members. Shares by an owner who left stay in force and are marked "Eigentümer nicht mehr aktiv".
  New routes `GET/POST /api/v1/apps/{id}/shares`, `GET /api/v1/apps/{id}/share-options`,
  `POST /api/v1/apps/{id}/shares/{share_id}:revoke`; trail events `share.created`,
  `share.activated`, `share.revoked` with the correlation id. The sharing tab of "My apps" offers the
  share dialog with the fixed sentence and one line per app table.
- Single-domain mode hardened and visible (STU-25-A7/A8, S-08 Nr. 7, E-20): without a second domain
  for apps every console page shows a permanent notice with role `status` (title, risk, remedy and
  a link to `docs/operations/app-domain.md`); the console derives the mode from its own and the app
  origin (`appDomainMode` in the runtime configuration). New add-on action `doctor`
  (`papaia-studio-doctor` in the gateway image): `studio_app_domain` is `ok` with a second domain,
  `warn` with the notice text without one, and `fail` when a platform cookie carries a `Domain`
  attribute that covers the app hosts; it reads the cookies of the Studio sign-in, the identity
  provider and the catalog surfaces through the edge proxy, without credential
  (`PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN`). The gateway also refuses writes without `Origin` that the
  browser marks `Sec-Fetch-Site: same-site` (security event `app_origin_write`, kind `same_site`).
- Dashboards on papaia Data metrics (S-16). A block bound to a metric version reads it through
  the new SDK method `studio.data.metric`; the gateway answers only selections the release binds
  (`data_metrics` of the release, computed from `app.screens.json`), exchanges the viewer's session
  token for `papaia-data` and asks Data as that person, without any cache. Each block shows the
  time of the figures, the data class, the review status and "So wurde gerechnet"; "Aktualisieren"
  and an automatic refresh (off, 1, 5, 15 minutes) read again without a reload. Owners see a newer
  version of the metric. Failures map to `STUDIO-DATA-001` to `003`; exports of figures above
  `PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX` are refused with `STUDIO-DATA-004`.
- Rights per app table and role (STU-08, ADR-0076). `spec.store.tables[].grants` names who may
  `read`, `insert`, `update` and `delete` (the app's `owner` or a directory `group`) and which rows
  (`rows: all` or `own`). A table without grants is used by its owners only. The gateway checks the
  grant on every `store.*` call and every table export before the storage is touched and refuses
  with the new protocol code `forbidden_or_not_found` (module code `STUDIO-STORE-001`, reason
  `store_no_grant`). Rows carry `_owner_sub`; `rows: own` limits every statement to the caller's
  rows after the app's own filter, backed by a PostgreSQL row-level policy. Rows written before
  this change stay unassigned and are reachable only through `rows: all`. More rights in a new
  version are a capability change (`store_grant`) that needs review. The builder offers "Who may
  read" and "Who may write" as group choices and "Each person sees only their own entries".

- App sandbox on a separate origin in both operating modes (STU-25, PLT-63; S-08, security §4.1,
  E-20): `papaia_studio_core.app_origin` derives the app origin like the console, decides the
  operating mode and proves site separation where no public suffix list is needed. The app-host
  drops the `Cookie` header of every request and never sends `Set-Cookie`, and accepts loopback
  names below `localhost` for development (refused under `kritis`). The gateway refuses every write whose `Origin` is the
  app origin, a per-app host below it or `null` with `403` and the security event
  `app_origin_write`, attributed to the default tenant so it reaches the control plane's security
  view and carrying the gateway's request id (new settings `PAPAIA_STUDIO_USERCONTENT_URL`, `PAPAIA_STUDIO_CORE_APP_DOMAIN`;
  an app origin on a platform host stops the gateway at start). The exfiltration suite runs under
  the local names of both modes (`PAPAIA_STUDIO_EXFIL_ORIGIN_MODE`), with a site pre-run as setup
  project ("nicht geprüft" when the browser's verdict does not match; the suite is then skipped) and an escape test (cookies, gateway
  requests, top navigation).

- Connections from the platform catalog (STU-01, PLT-05, PLT-45, PLT-49; S-03, V-10 steps 7
  and 8). The control plane reads `platform/services.json` with the shared contract package
  (`papaia_kit.catalog`: schema, unknown fields, `content_hash`) every 30 seconds in a loop of its
  own (`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_POLL_SECONDS`, lock `papaia-studio:catalog`), so a new
  add-on is offered within 60 seconds without a restart and a removed one is marked "Nicht mehr
  vorhanden". Each entry is offered with origin `platform:<provider>/<id>@<version>` (`provider`
  may be `core:<profile>`), never active; additions, removals, returns and changed declarations
  (new `content_hash`, with a notice to connector administrators) are one trail event each.
  `papaia-studio-core` now declares `papaia-kit` as a runtime dependency, and a repository test
  checks that every image installs what its shipped code imports. The new page "Verwaltung › Anbindungen" (`/admin/connections`) lists name, provider, kind
  and every function with its effect and data class; the tab "Verfügbare Quellen" of the data
  catalog is gone. Studio's own copy of the catalog schema is removed (migration 0022 renames
  `offered_sources.addon` to `provider` and `digest` to `content_hash`).

- Signed participant list for assistant group rooms (STU-23, S-20, ISB WS-14, ADR-0072 decisions
  20 and 21). Assist sends `X-Papaia-Room-Participants`, a JWS of its gate (ES256, closed claims
  `iss`, `aud`, `qid`, `room_id`, `participants` by `sub`, `iat`, `exp` at most 60 s, `jti` once
  within 120 s, the caller listed; refusals `participants_*` as security events). Studio computes
  the rights per participant: the app list is the intersection, a query of an app one participant
  may not open is refused (`forbidden`) before any data is read, answers are abstracted as before
  when a participant may open the app but not see every row. A write through the channel is refused
  with `STUDIO-ASSIST-001` and a link to the app.

- Install and upgrade with migrations (STU-35, STU-36; `docs/operations/upgrades.md`, German
  operator guide `docs/guides/de/betrieb-installation-aktualisierung.md`). A failed migration of
  the control plane or the gateway rolls back the whole run, leaves the database at the version
  it had and refuses the start with exit status 3 and one line naming the migration, the reason
  and that version. The upgrade test migrates a 0.2.0 database (revision 0013) with an app, three
  versions and 20 trail events and checks that rows, versions and the trail's hash chain are
  unchanged and that a second run changes nothing; the 0.2.0 migration files are pinned by hash.

- Token exchange through the platform kit (PLT-11, PLT-17, PLT-29, PLT-58): `rfc8693` connectors,
  data sources and the Flow task list exchange with `papaia_kit.exchange` only, one audience per
  token (`audience=<a>`, `scope=aud-<a>`), only the gateway's own session tokens, the issued token
  checked (`aud` exactly the audience, `azp`, `sub`, `sid`, `auth_time`). A missing or configured
  `scope`, a missing, removed (`wiki-mcp`) or rule-breaking audience is refused without a request.
  A refusal of the issuer for an inactive session ends the call with `session_expired` and reason
  `identity_revoked` (security event `identity_revoked`); cached tokens are reused at most 60 seconds
  and deprovisioning also purges the kit's cache. `PAPAIA_STUDIO_OIDC_SCOPES` refuses `aud-*`
  scopes; the realm clients offer no `offline_access`, so Studio holds no delegation.

- Release images (STU-27, PLT-36, PLT-37; `docs/operations/release.md`). Every image carries the
  labels `org.opencontainers.image.version`, `org.opencontainers.image.revision` and
  `de.fidonis.papaia-kit.version` and refuses to build without them. The workflow `Images` scans
  every build with Trivy (no critical finding with a fix; exceptions with reason and end date in
  `.trivyignore.yaml`); on a published release it checks the tag against the version, builds
  amd64 and arm64, signs each digest with the release key (cosign 2.4.1, signatures in
  `ghcr.io/fidonis/papaia-signatures`), attaches the CycloneDX SBOM as a signed attestation,
  verifies both and lists every digest in the release notes. `scripts/ci/verify_signature.py`
  checks a signature without cosign.
- `make check-release` (part of `make lint` and of every pull request): one version in every
  package, lock file, manifest, Helm chart and Compose default; add-on images pinned (Studio images
  by version, all others by tag and digest); with `--tag vX.Y.Z` the release cut (dated CHANGELOG
  section, empty "Unreleased", decided ADR-0070 to ADR-0074). `make image-scan` runs the scan
  locally; the dependency scan of the `Security` workflow runs nightly instead of weekly.

- Repository checks in every pull request (job `repo-checks`, `make lint`): wording with the word
  list of the papaia contract package, licenses of every locked Python and npm dependency
  against the shared policy (`license-exceptions.toml`, ADR-0075), the static suite over the
  server code (`static-exceptions.toml`) and a register of every skipped test
  (`tests/skip-register.toml`, count per kind). The contract package (the release in `kit.lock`)
  is vendored with the SHA-256 of wheel and source tarball (`kit.lock`) in the `dev`
  group only; no dependency override is needed for it.
- Pairing tests: `@pytest.mark.pairing` and `make test-pairing` for tests that need a running
  environment. The MS SQL data view tests are pairing tests; the pull request run deselects them
  and they fail instead of skipping when their server is missing.

- Assistant group rooms by the smallest common denominator (ADR-0072, owner decisions). A group
  room's members arrive in the signed participant list (see the entry above; the context carries
  no members). The gateway looks the members up by subject once per app and call
  (`POST /internal/v1/assistant/members`, `subs`) and evaluates each like the caller
  (reach, policy, clearance and reader clauses of the real answer, claim-bound parameters): the
  room gets the full answer only when every member may see it, otherwise an abstracted answer
  from the new optional `spec.assistant.queries[].group_summary` (count and up to three columns at
  most internal, lint `manifest.assistant_summary_class`) plus a link. Larger or unlisted rooms
  stay public-only. Group answers have one shape, never name members, are audited with count and
  outcome only and have their own limit `PAPAIA_STUDIO_ASSISTANT_GROUP_RATE_PER_MINUTE` (default
  10). Upstream: ASSIST-P02, CORE-P03 (realm client `papaia-studio-assist`).
- Reviewer deputies: the longest deputy period is a customer setting (ADR-0074).
  `PAPAIA_DEPUTY_MAX_DAYS` (suite-wide, also read by papaia-flow, FLOW-P02) with the Studio
  override `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS`, default 90 days, bounds 1 to 1095 (parental leave up
  to three years); Compose, add-on (`.env.example`) and Helm (`global.deputyMaxDays`,
  `controlPlane.deputyMaxDays`). The API enforces it when a deputy is named; migration
  `0021_deputy_period_configurable` drops the fixed 90-day check, and existing entries are never
  shortened. `GET /api/v1/me` reports `deputy_max_days`; the console bounds the end date with it.
- Internal TLS from the suite PKI (ADR-0073, contract `docs/contracts/platform-pki.md`): with
  `PAPAIA_PKI_DIR` set, the papaia add-on runs TLS 1.3 on every internal link (gateway and app-host
  to the control plane with client certificates, the control plane to the gateway's new internal
  listener `PAPAIA_STUDIO_INTERNAL_LISTENER_PORT`, both to PostgreSQL with `verify-full`), each
  service mounting only its own certificate directory read-only. The control plane terminates TLS
  itself (`PAPAIA_STUDIO_CP_TLS_CERT_FILE`/`_KEY_FILE`/`_CA_FILE`) and gains the internal auth mode
  `mtls`, which admits callers by the subject CN of the verified client certificate. The Helm chart
  reads the same files from Secrets (`internalTls.*`). `scripts/dev-pki.sh` writes a throwaway set
  for development and tests (not for production); the proposal for the core component is CORE-P02.
  Without the PKI nothing changes.
- Apps as assistant capabilities (ADR-0072). Manifest `spec.assistant.queries` declares read-only
  questions over a view or an own table (bound parameters, typed inputs, selected columns, row
  limit, example phrases); new scope `assistant:<query>`, review trigger `assistant_exposed`
  (at least tier T), change kind `assistant_query`, preset field `assistant_max_class` (default
  internal, never above personal) and lint findings. Gateway channel `assistant` (off by default,
  `PAPAIA_STUDIO_ASSISTANT_*`): exchanged tokens with exactly one audience plus the signed
  `X-Papaia-Assist-Context`; `/gw/v1/assistant/mcp` with `find_apps` (`papaia.find/1`) and one
  read tool per approved query of a reviewed release, room ceiling (group rooms public only)
  checked on the real answer, decision log with channel `assistant`, rate limits and kill
  switches; `POST /gw/v1/assistant/drafts` prepares a private draft that the person creates from
  a link in the console. Control plane: `GET /internal/v1/assistant/apps`. Console: settings
  section "Für Assistenten bereitstellen", plain-language review section, opening prepared drafts.
  Guide `docs/guides/de/assistenz-verbinden.md`.
- Gateway: `GET /gw/v1/builder/status` says whether the describe builder is set up
  (`{"available": bool}`, signed-in people only). Block runtime: `neutralScreens(kind, {title,
  intro, fields, locale})`, valid starting points without example content.
- `/.well-known/security.txt` (RFC 9116) from the gateway and every front door (Caddy, add-on nginx,
  Helm ingress), naming the suite's two intakes; a test fails 30 days before `Expires` lapses.
  `SECURITY.md` names `security@fidonis.de` beside the private advisories (SUITE-P01).
- `/metrics` on the gateway, control plane, app-host and builder MCP server with route-template
  labels, latency histograms and a label guard (no person, tenant, app or path), behind
  `PAPAIA_STUDIO_METRICS_TOKEN`; burn-rate alert rules for the 99.95 % objective with runbooks
  (`deploy/monitoring/prometheus-rules.yaml`, `docs/operations/runbooks/`); W3C `traceparent`
  propagation and `trace_id` in log lines (ADR-0069).
- Control plane: at-least-once export of the governance trail to the SIEM over HTTPS with mTLS
  (`PAPAIA_STUDIO_CP_SIEM_*`) from a stored position per tenant, with the backlog on `/metrics`
  (`papaia_studio_trail_export_backlog_events`). Gateway: syslog over TLS and OTLP verify the SIEM
  with a private CA and present a client certificate (`PAPAIA_STUDIO_SIEM_TLS_*`) (ADR-0068).
- Gateway: TLS towards the language-model backends and the builder model is configurable
  (`PAPAIA_STUDIO_LLM_TLS_CA_FILE`, `_CLIENT_CERT`, `_CLIENT_KEY`, `_MIN_VERSION`); under the
  security profile `kritis` the lowest version is TLS 1.3 (ADR-0068).
- Security profile `kritis` (`PAPAIA_STUDIO_SECURITY_PROFILE`, control plane
  `PAPAIA_STUDIO_CP_SECURITY_PROFILE`, default from the platform's `PAPAIA_SECURITY_PROFILE`):
  every service refuses to start while a setting weakens it and names all of them; the catalog
  refuses `legacy_passthrough`, `context_assertion: off` and plain-HTTP endpoints. A module may
  only be stricter than the platform (ADR-0068, German guide `docs/guides/de/sicherheitsprofil.md`).
- Gateway: a global overload guard answers `429` with `Retry-After` (`rate_limited`, reason
  `overloaded`) while too many requests are in flight or wait for a database connection
  (`PAPAIA_STUDIO_OVERLOAD_*`); probes, keys and sign-out are never shed (ADR-0067).

- Gateway, control plane, app-host and builder MCP server drain on the first stop signal:
  `/readyz` answers `503 draining`, the listener closes after `PAPAIA_STUDIO_DRAIN_DELAY_S` (5 s)
  and requests in flight finish; a second signal stops at once. The builder MCP server gains
  `/readyz`; Compose sets `stop_grace_period: 30s`, Helm `terminationGracePeriodSeconds: 30`
  (ADR-0067).

- Control plane and gateway: every database session carries a `statement_timeout` and a
  `lock_timeout`; migrations wait a bounded time for their locks and are retried with jitter, then
  refuse the start naming the migration; a multi-host database URL prefers the writable host; the
  first connection is retried with backoff until `..._DATABASE_CONNECT_DEADLINE_S` (ADR-0067).

- Builder MCP: `find_apps` names the suite's shared find contract with `"format": "papaia.find/1"`
  at the top level of its answer.

- Control plane: `POST /api/v1/apps/{id}/releases/{release_id}:withdraw` withdraws a release
  request that still waits for review (owners only, never for bearer channels). The release is
  kept with status `withdrawn`, its review leaves the queue, the app returns to its live release
  or draft, and the trail records `release.withdrawn` (ADR-0062).
- Block runtime `@papaia-studio/blocks`: validates `app.screens.json`, derives the manifest's
  permissions and store from it, and renders heading, text, key figure, chart, table, form,
  checklist and custom blocks with Preact, htm and Chart.js from the vetted files, inside the app
  CSP. Includes an editor mode for the builder preview, a sample client and four starters. New
  template `block-app` (defect report) and `templates/scripts/vendor-blocks.mjs`.
- Builder: block apps are created from the `block-app` template as complete bundles and edited in
  the simple mode on the real block runtime; `app.screens.js` is written with every
  `app.screens.json`. The console image builds and vendors the runtime before bundling.
- Console: a guided tour explains the platform to new users. It starts once on the first visit of
  the catalog and can be restarted from the user menu or the command palette. Everyone sees the
  general part (catalog, running an app, data protection, my apps, "why can't I …?", help);
  builders, reviewers, the works council and administrators get extra steps for their areas.
- Builder: a "Settings" tab next to the code editor edits every setting of `papaia-studio.yaml`
  through a form (selects for every schema enum, toggles, lists; data views, connector tools,
  language models and egress targets chosen from what the signed-in author may request). Edits
  are written back node by node, so comments and ordering survive; the code view shows the same
  unsaved text. Inline notes explain the review tier, qualification and works-council effect of a
  choice; client-side schema checks and the server's check results appear next to the fields.
- Control plane: `GET /api/v1/builder/manifest-options`, the read-only option lists for that form,
  limited to the catalog entries the author holds the groups for and annotated with the
  author-ceiling decision and the review tier each choice implies.
- Gateway: `POST /gw/v1/builder/screens` turns a plain-language description into a block app
  (`app.screens.json`, ADR-0058). The answer is constrained to the screens schema, validated and
  repaired once; views the author may not request are replaced or dropped and named in the
  summary; the manifest is derived from the screens and the review tier comes from the core risk
  rules, never from the model.
- Core: `papaia_studio_core.screens` validates block apps (schema plus semantic rules) and derives
  their manifest permissions and store tables; shared fixtures in
  `packages/core/tests/fixtures/screens`.
- Control plane: manifest options carry typed view columns (type, data class) and the input
  schema of connector tools; the builder channel may read them.
- Gateway: `PAPAIA_STUDIO_BUILDER_LLM_ALIAS`, `_STRUCTURED_OUTPUT` and
  `PAPAIA_STUDIO_BUILDER_REPAIR_ROUNDS`; a builder evaluation with golden descriptions replayed
  through the pipeline (`services/gateway/tests/builder_eval`).
- Add-on: the manifest attaches `qdrant-mcp` of the core profile `rag` to the app network, and the
  opt-in connector `integration/papaia-studio-optional/rag-connector.yaml` (with seed document)
  connects it without a link relay. Without the profile the attachment is a no-op.
- Catalog: connectors carry `origin` (`platform:<add-on>/<id>@<version>`, absent when registered
  by hand) and `data_owner` (`person:<sub>` or `group:<name>`), migration 0019. Both are validated,
  changing them needs a second administrator, and the console's connector list shows them.
- Platform sources (ADR-0070): the control plane syncs the core's platform services catalogue
  (`papaia.platform-services/1`, schema and examples in `docs/contracts/`) into offered sources
  (job `platform_catalog_sync`, `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`; absent file = off).
  The console page "Verfügbare Quellen" lists them; `POST /api/v1/platform-sources/{id}:connect`
  creates a connector proposal that needs a second administrator and the data owner. Sources that
  disappear mark their connectors `source_missing` (gateway refusal, fail closed); new kill level
  `source`. Migration `0020_offered_sources` adds `offered_sources` and
  `config_changes.approvals`.
- Block apps on connectors: source kind `tool` (`{connector, tool, args?, rows?}`, fixed arguments
  only) in `screens.v1.json`, the Python and TypeScript validators and both derivations (one read
  `tool` permission per connector; read tool permissions are now derived, write and delete stay
  as written). New blocks `documents` (searchable list, https links through the shell), `page`
  and `ask` (question box), all through `studio.data.call` and the gateway. The describe
  builder offers the author's read-only tools and drops write, foreign or invented ones; the
  simple builder's data tab adds and removes tool sources, and the inspector edits the new
  blocks.
- papaia Flow (ADR-0071, `docs/contracts/studio-flow.md`): egress channel `flow`. Targets name a
  token-exchange connector, a workflow and the mode `start` or `signal`; the gateway exchanges the
  person's token (audience `flow`) and starts a run or sends the target's one signal, after the
  usual allowlist and label checks. Apps receive only the run id and state, or how many runs
  woke. SDK `studio.flow.start` / `studio.flow.signal`; block `workflow` (button with up to ten
  fields) derives its `egress` permission.
- `docs/upstream/`: draft proposals for the core (`exposes:` and the services catalogue),
  papaia-addons, the MCP servers, papaia-connect, papaia-flow and papaia-assist.
- Control plane: reviews carry a summary of the reviewed release (version number, team, data class,
  purpose, reach, the requester's display name), the display name of each earlier decider and
  `my_roles`, the approver roles the caller may act under right now (same eligibility check as claim
  and approve; never for the requester). Kill switches name their target (app name, version number,
  person's display name) and the app they stop. People are never identified by subject id
  (ADR-0065).
- Reviews before release can be sent back with "Änderungen anfordern" (`POST
  /reviews/{id}:request-changes`, comment required): same eligibility and separation of duties as a
  rejection, the review closes as `returned`, the release does not go live and gets the status
  `returned`, trail event `review.changes_requested`, the requester is notified with the comment.
  Post-release and sample reviews still need approve or reject (ADR-0065).
- Console: the review page starts with a summary (requester, team, version, purpose, data class,
  reach and audience), offers "App öffnen" for live releases, names earlier deciders, states
  permissions in words, folds informational check findings and explains when the code changes are
  not available. The queue has a "Zurückgegeben" tab. German reviewer guide
  `docs/guides/de/pruefen.md`.
- Control plane: `GET /api/v1/me/tasks` lists the caller's second-person work in the suite format
  `papaia.task-item/1`: reviews they may decide or have claimed (never their own request), overdue
  reviews of a person they stand in for, kill switches waiting for confirmation, policy,
  configuration, branding and catalog proposals of someone else, tool changes for data owners and
  data-subject requests for a second privacy coordinator. Items carry ids and a console link only,
  no change content and no deciding action (ADR-0066).
- Gateway: `GET /gw/v1/me/tasks/flow` returns the signed-in person's open items of the workflow
  module (papaia Flow) for "Meine Aufgaben". Off by default (`PAPAIA_STUDIO_FLOW_TASKS_ENABLED` plus
  URL, console URL and an RFC 8693 exchange to the audience `flow`). The person's token is
  exchanged, never passed through; the answer is reduced to the fields of `papaia.task-item/1`,
  links must be relative, no item carries a deciding action, Flow is asked at most once a minute per
  session, and any failure answers "not reachable" (ADR-0066).
- Connectors pointing at the workflow module's MCP paths (`/mcp/use`, `/mcp/admin`) are refused with
  `legacy_passthrough`, whatever the data class: by the control plane
  (`connector.passthrough_to_flow_refused`), by `papaia-studio admin apply` and by the
  config-as-code check. Such connectors use `token_exchange` to the module's audience, so no token
  for another audience reaches it (ADR-0066).
- Console: "Meine Aufgaben" (`/inbox`) lists all second-person work in one place, with the number of
  open tasks next to the menu entry. Studio items link to the page where they are decided; tasks of
  the workflow module appear in a second list when the gateway is configured for it, open in Flow
  and offer no action, and the page says "Flow ist gerade nicht erreichbar" when it does not answer.
  ADR-0066, German guide `docs/guides/de/pruefen.md`.
- Security center: events can be shown grouped by kind and app (open count, latest, most severe
  first), and several events can be acknowledged at once from the list or a group with one required
  note. New `POST /api/v1/admin/security-events:acknowledge` (platform administrators and the
  kill-switch role, at most 200 ids) skips handled events and records each acknowledgement in the
  trail on its own. Platform events such as `killswitch_applied` and sign-in refusals now have
  readable labels.
- Tool changes for data owners: "Werkzeugänderungen" (`/admin/tool-changes`) lists loosened tool
  protection waiting for a data owner, with current and proposed access, data class and groups side
  by side and the proposer's display name; data owners approve in a dialog (never their own
  proposal), catalog readers see the list read-only. New `GET /api/v1/tool-changes`; task items for
  tool changes link to this page. German guide updated.
- Control plane: `GET /api/v1/apps/catalog/suggestion?q=` returns a "did you mean …" correction
  built only from the words of apps the caller may open; the catalog shows it with search tips when
  a search finds nothing.
- Favourites and recently used apps (ADR-0063): a star on catalog cards and in the frame bar,
  "Favourites" and "Recently used" strips at the top of the catalog, kept by the control plane for
  the signed-in person only (`GET /api/v1/me/apps`, `PUT|DELETE /api/v1/me/favourites/{app_id}`,
  `DELETE /api/v1/me/recent-apps`, migration 0016). "Recently used" holds the last eight apps
  opened, without times or counts; "My data" shows both counts. The rows are deleted with the app
  and when the person leaves.
- "Report problem" now says what happens next (who receives the report, that the reporter stays
  anonymous to the owners, the security team for suspicious apps, the helpdesk for urgent cases).
  "My reports" (`/me/reports`, `GET /api/v1/me/problem-reports`) lists the caller's own reports
  with status and support code, never the message, found by the caller's existing trail pseudonym
  (ADR-0063).
- `ErrorSummary` (components/Form.tsx, ADR-0064): a failed submit lists the form's errors at the
  top as links to their fields and moves focus there, so screen-reader users hear what to fix.
  Used by "New app" and "Register legacy tool"; `TextField`, `TextArea`, `SelectField` and
  `ChoiceGroup` accept a stable `id` for the links.
- Console accessibility smoke without the Compose stack (`tests/e2e/console/`, projects
  `console-chromium` and `console-mobile-chromium`, run in the e2e workflow): the production build
  with a fixed synthetic API is audited with axe in light and dark mode, must reflow at 320 px and
  focus the error summary on a failed submit (ADR-0064). It found and fixed an unnamed search button
  on phones and two label-in-name mismatches (brand link, account button).
- Repository foundation: uv workspace (Python ≥ 3.12) and npm workspaces (Node.js ≥ 22), shared
  lint, type-check and test configuration, Makefile entry points.
- CI, security scanning, container image, end-to-end and release-drafting workflows.
- Project documents: README, security policy, contributing guide, governance, code of conduct.
- Architecture decision records 0001 to 0019.
- Shared core (`papaia_studio_core`): policy engine, data classes, qualification levels, manifest
  schema, check pipeline, plain-language messages in English and German.
- Gateway: OIDC sign-in with PKCE, encrypted server-side sessions, ES256 token service with JWKS,
  the SDK RPC endpoint, connector and LLM calls under policy, kill-switch polling with fail-closed
  behaviour, pseudonymous access log, and a proxy for the control-plane API with a signed principal
  assertion.
- Control plane: apps, releases, reviews with four eyes, policy proposals, kill switches,
  qualifications, inventory and records-of-processing exports, tamper-evident trail, SCIM, and
  data-subject requests (FastAPI, PostgreSQL, Alembic).
- App host: immutable bundles on a separate origin with a strict content security policy and a
  kill list.
- Console, SDK with the sandbox bridge, CLI, builder MCP server, demo connector with synthetic data,
  and app templates.
- Deployment: standalone Docker Compose stack with a development identity provider, Helm chart and
  papAIa add-on.
- `GET /gw/v1/session` returns UI hints (roles, IdP-asserted qualification, department) and
  `POST /gw/v1/security-events` records sandbox bridge observations from a closed list of kinds.
- SDK error codes `csrf_failed`, `confirmation_required` and `unavailable`; the fetch transport
  maps HTTP 403 and 503 to them.
- Smoke test for a running stack (`tests/smoke/smoke.sh`, `make smoke`), including a full sign-in
  round trip against the development identity provider.
- Contract tests: environment variables set by Compose and Helm must be read by a component
  (`deploy/tests/test_env_consumers.py`); console routes are compared with the control plane's
  OpenAPI document and the gateway routes (`apps/console/test/contract.test.ts`).
- Full-stack checks against the Compose stack: `tests/smoke/smoke_flows.py` (device flow, role-gated
  administration routes, runner and information-flow denials, run by `make smoke`) and the
  Playwright projects `full-stack-chromium`, `full-stack-firefox` and `full-stack-webkit`
  (`tests/e2e/full-stack/`: release with four eyes, HR versus non-HR access, labelled storage,
  kill switch within 2 s, CLI device login, axe audit of every console route in light and dark).
- Documentation screenshots of every console page in light/dark and desktop/mobile
  (`docs/screenshots/`), referenced from the README and the guides.
- ADR-0029 (integration fixes after the first full-stack run) and ADR-0052 (release 0.2 integration
  fixes).
- Release 0.2 documentation (contract `docs/architecture/backlog-0.2-contract.md`): rights-proof
  acceptance protocol, app context assertion, data-view identity modes, MS SQL, OData and
  Power BI guides, DATEV CSV pattern, Entra ID and Keycloak federation, LibreChat builder guide,
  kiosk and offline guides, outbound mail and workflow guide with an n8n verification example,
  catalog four eyes, deprovisioning, high availability, organisation profiles, knowledge-map
  responsibility split and class mapping, works-council feed, "My data", penetration-test package,
  approved-actions design note, and 0.2 sections in the user guides (English and German).
- Templates `form-capture` (photos and PDF), `shift-checklist` (kiosk and offline entry) and
  `datev-deadlines` (file-backed view with freshness).
- Prompt pack for external chat assistants (`templates/prompt-pack/`: build rules and system
  prompt in English and German, two example apps that pass the checks).
- Vetted libraries vendored byte for byte with licences (`templates/vendor-libs/`: Chart.js 4.4.4,
  uPlot 1.6.31, Preact 10.24.3 with htm 3.1.1, Pico CSS 2.0.6) and a browser test that loads each
  under the app sandbox's CSP with Trusted Types (`tests/e2e/vetted-libs.spec.ts`).
- ADR-0045 (vendored libraries stay byte for byte and count as third-party code; template names of
  release 0.2).
- Works-council mail reminder (M8, [ADR-0056](docs/adr/0056-works-council-mail-digest-through-the-gateway.md)):
  weekly or daily overviews and an immediate mail for new items with a deadline, to members'
  verified addresses inside the organisation's mail domains, de/en per member, k rule, no
  personal data, opt-out and trail events. The control plane composes into an outbox; the gateway
  delivers over its SMTP transport (`PAPAIA_STUDIO_WC_DIGEST_ENABLED`,
  `PAPAIA_STUDIO_NOTICE_MAIL_ENABLED`, `PAPAIA_STUDIO_SMTP_CA_FILE`; Helm
  `mail.worksCouncilDigest`, `mail.caConfigMap`). Console settings under "Mail reminder".
- SDK `studio.egress.send` for mail and workflow targets (S12); the bridge checks target names
  and plain-text mail payloads.
- Mail test overlay (`make mail-test-up`): Mailpit with required STARTTLS and a throw-away test
  CA, a verifying workflow webhook stub, and the full-stack suite `mail.spec.ts` (app mail,
  refusals by class and external domain, RT-02, webhook, digest).

- Photo capture in the shell (S6, [ADR-0057](docs/adr/0057-photo-capture-and-offline-queue-in-the-shell.md)):
  `studio.media.capturePhoto()` opens the console's own dialog (live camera, file chooser as
  fallback, keyboard operable, German and English); the shell scales and re-encodes the picture so
  EXIF and GPS data are gone, uploads it bound to the app's frame, and the gateway stores it with
  the join of the frame's label and the `media` class. `studio.media.read()`, the PDF `form` layout
  in `export.create` and `MediaCancelledError` in the SDK (0.2.0). The template `form-capture`
  takes its photos this way.
- Offline insert queue in the shell (C2, ADR-0057): inserts into `spec.offline.tables` are kept
  encrypted in the console origin's IndexedDB while the device is offline (only while the frame
  holds nothing above `internal`, never on kiosk devices), shown in the header and frame bar, and
  sent with their entry id and label once online. They are discarded on sign-out, for another
  person, after 72 hours, on refusal and under a kill switch. A shell service worker caches the
  static console only. The session answer carries `person_tag`; `LaunchOut` carries
  `media_class` and `offline_tables`; replayed inserts keep the queuing frame's label
  (`offline.label`).
- Shell headers: `worker-src 'self'` and `Permissions-Policy camera=(self)` on the console origin
  only; the app iframe and the app-host still deny every device feature. The exfiltration suite
  proves that the frame gets no camera even when the shell origin may use it.
- Console: preset editor (C6) under Administration → Policies → Presets → "New preset from …":
  form generated from the core field metadata with floors and bounds shown, a YAML tab, live server
  validation, a diff preview against the active preset with weakening changes marked, and proposal
  for four-eyes approval; pending proposals show their diff.
- Control plane: `GET /presets` returns `fields` (editor field metadata) and `builtin_documents`;
  `POST /presets:validate` returns the parsed `document`; new `POST /presets:diff` previews an
  unsaved preset against the active one.

### Changed

- ADR-0070 (every papaia connection is a studio source), ADR-0071 (apps start Flow workflows as
  the person), ADR-0072 (apps as assistant capabilities) and ADR-0073 (internal TLS from the
  suite PKI) are accepted (2026-11-30, platform product owner). For ADR-0072 the acceptance covers
  phases 1 and 2; phases 3 to 5 stay the proposed direction and need their own decision. The
  contract `docs/contracts/platform-pki.md` is accepted with ADR-0073.
- The catalog seed of `papaia-chat` and `integration/papaia-studio/llm-catalog.yaml` claim
  `internal`, the default class of the platform catalog, instead of `confidential`.
- The console pages are built from the kit (STUDIO-034, PLT-24-A2, STU-30-A2): every colour,
  radius, font, font size, spacing and shadow token of `apps/console/src/styles/tokens.css` takes
  its value from a `--pk-*` variable of the kit, so light and dark are the kit's themes and
  `tokens.css` has no theme blocks of its own. Text is drawn in the kit's fonts; the console's own
  font files (`src/assets/fonts/`) are removed. Callouts and badges are the kit's inline alert and
  badge (`pk-alert`, `pk-badge` with `data-pk-tone`), including the permanent single-domain notice.
  The offline page is the kit's state page and the service worker keeps the kit stylesheet for it.
  `ui/design-known.yaml` is empty: the design check passes on every page of `ui/pages.yaml`
  without an excused finding. A static test (`test/kitStatic.test.ts`) fails on any own colour,
  font or radius value in a console stylesheet.
- The page "Personen" (`/admin/users`, with the person drawer and "End all sessions") is removed:
  people and every role, Studio's build levels included, are managed in the manager (PLT-77,
  RE-78). `/admin/users` and `/people` answer `308` to the manager's user page (`?module=studio`),
  or `404` without a manager; the control plane's user API is unchanged.
- Studio's primary colour is the platform's navy: `--color-primary`, `--color-primary-hover` and
  `--color-on-primary` refer to the kit's `--pk-color-primary*` in light and dark instead of
  Studio's own gold `#94691c`; a test fails when the console sets a kit variable itself.
- The console takes language and appearance only from the kit frame (PLT-28, RE-08): no own
  theme switch, no `theme-init.js`, nothing under `papaia-theme` or `papaia-studio.locale` in the
  browser, and the identity provider's locale claim no longer sets the language. As part of the
  platform the console's tenant branding is off: name, addition and logo are the frame's, the
  colours are the kit's, `/branding` is not read and the settings offer no "Appearance" tab.

- The vendored kit is the kit release v0.1.0 (PLT-37, owner decision of 2026-11-25): the kit kept
  the version 0.1.0 until its first release and folded its later local cuts into it, so Studio
  binds the files of the kit's GitHub release v0.1.0 (tag on kit commit `b0d9d81`,
  `source_date_epoch` 1795884962), copied unchanged, and drops the earlier 0.1.0 builds. Wheel,
  npm package, `kit.lock`, `vendor/papaia-kit/js/kit-js.lock`, `uv.lock` and `package-lock.json`
  name the checksums of the release (`SHA256SUMS` of the release); the specimen page is rendered
  from it again. Visible in the console's frame: quotes are indented, the appearance switch names
  the appearance it turns on ("Dunkler Modus"/"Dark mode" while light shows, "Heller Modus"/"Light
  mode" while dark shows, also when the system setting decides), and the mobile menu button reads
  "Menü"/"Menu" with the menu symbol. The console's unused labels of its former own switch are
  removed. Against the last build before the tag, the release names the connection registry of the
  platform papaia-connect and registers the workplace module: the error codes of the registry are
  `CONNECT-*` instead of `CONNECTIONS-*` (`src/i18n/kit-messages.json`), and the console's rule for
  a module code (`src/api/http.ts`) follows the kit's list of modules, `CONNECT` and `WORK`
  included. The kit's admin map moves `/admin/connect` to `/admin/integrations`, so the gateway
  answers it with `308` there as well, next to the console's own earlier `/admin/connections`.
  The kit drift check refuses the commits and digests of the earlier builds.
- The vendored contract package is kit 0.1.0, the kit's first public release (PLT-37), under the
  MIT license and without a NOTICE file. It replaces the internal build vendored before (wheel, npm
  package, `kit.lock`, `vendor/papaia-kit/js/kit-js.lock`, the pins of the members, `uv.lock`
  and `package-lock.json`); the files are those of the kit's GitHub release v0.1.0 (commit
  `b0d9d81`), copied unchanged. The step is a renumbering: the contract is the same, the kit texts gain the error
  codes of the connection register and the platform halt (`src/i18n/kit-messages.json`), and
  numeric table cells (`.pk-num`) are end-aligned. Console pages, the specimen page and the
  image label `de.fidonis.papaia-kit.version` name 0.1.0. A repository test refuses any other
  kit version outside this changelog.
- License changed from Apache-2.0 to MIT (ADR-0083, supersedes ADR-0004; no paid tier, as before).
  `LICENSE` holds the MIT text; the project `NOTICE` is removed. Every package, the npm lock
  workspace entries, the Helm chart (`license`, `artifacthub.io/license`), the OpenAPI document and
  the `org.opencontainers.image.licenses` label of every image declare `MIT`; SPDX headers of files
  copied out of the repository read `MIT`. Third-party material keeps its own license:
  `THIRD_PARTY_LICENSES.md` lists the vendored fonts, symbols, vetted libraries and the contract
  package with their license files and required notices, and ships in every image next to
  `LICENSE` in `/usr/share/doc/papaia-studio/`. `make check-project-license` (also in the pull
  request CI) fails on any other project license, an Apache-2.0 SPDX header in a project file, or
  a vendored license file the listing does not name.
- Gateway: `GET /gw/v1/me/tasks/flow` is replaced by `GET /gw/v1/me/tasks` (one list through the
  kit collector, ADR-0066 amendment). `PAPAIA_STUDIO_FLOW_TASKS_ENABLED` and its exchange settings
  now also serve the exchange for Data's audience `papaia-data`.
- The console draws no header and no sidebar of its own and mounts into the kit frame's
  `main#pk-main`. Its navigation, the personal pages of the former user menu (my data,
  deputies) and the tour are in the command palette (Ctrl+K) until the frame navigation carries
  them (STUDIO-037); the palette's "Meine Aufgaben" entry carries the open-task count, refreshed
  every 30 seconds as before. nginx in the console image proxies every path but `/assets/`, `/healthz`,
  `/config.json`, `/sw.js`, `/manifest.webmanifest`, `/favicon.svg`, the icons and the offline
  page to the gateway; `/index.html` and `/theme-init.js` are no longer served, and the image now
  ships the icons and the offline page. `PAPAIA_STUDIO_GATEWAY_UPSTREAM` is required in every
  edition (Helm sets it, and the console's network policy allows the gateway); nginx resolves it
  through the container's DNS server. The service worker no longer caches documents.

- The contract package is vendored as wheel and as npm package `@papaia/kit`
  (`vendor/papaia-kit/js/kit-js.lock`); texts hidden for screen readers carry the kit's class
  `pk-sr-only` from `@papaia/kit`.
- In the papaia stack (`PAPAIA_STUDIO_CP_MODE=suite`, set by the add-on) the control plane
  answers the trail read, verify, export and re-identification routes with 404 and
  `GET /me` reports `ui_profile.module_audit_view: false`; the console hides its audit page.
  Audit is read in `papaia-audit` only (GV-01, ISB-P16, PLT-64-A1). A standalone Studio keeps
  the routes.
- In the papaia stack (`PAPAIA_STUDIO_MODE=suite`, gateway, set by the add-on) the decision log
  `GET /gw/v1/admin/decisions` refuses the person filters `user_sub` and `user` with 403 and
  `STUDIO-AUDIT-001` to everyone without the `auditor` role; the security center hides the
  person field there (PLT-64-A1).
- A write cut off while the target works (client gone) is audited as `error`, not `allowed`.

- A function the platform catalog declares as writing or deleting is offered in the builder
  and called by the gateway only when its pin grants that access (`write_not_enabled`);
  pins default to `read`, so deletes stay locked until the administration releases them
  (STU-03-A5). Deleting through apps, refused so far, is possible after that release and the
  shell's confirmation.

- Exchanged tokens are reused for at most 60 seconds instead of 300 (spec S-04 no. 5); a revoked
  person or a removed group stops working at the source within one minute.
- **Breaking (gateway configuration):** `PAPAIA_STUDIO_RELEASE_CACHE_TTL` above 15 s is now refused
  and the gateway does not start (a revoked share must end access within 60 s, STU-11). The default
  went from 30 to 15 s. An installation that set 30 (the old default) or more explicitly must
  lower it to 15 or less, or remove the setting, before the upgrade.

- Images: PostgreSQL `16.16-alpine` (was `16.14-alpine`) and socat `1.8.1.3` (was `1.8.0.3`, one
  critical finding), both pinned by digest; the console base `nginx-unprivileged:1.30.6-alpine`
  (was `1.29.3`) with the fixed nginx 1.30.7 package and without unused nginx modules and curl.
  Local builds are tagged `ghcr.io/fidonis/papaia-studio-<component>:<version>` instead of
  `papaia-studio-<component>:dev`.

- Data subject requests build their search, export and erasure statements over app stores as SQL
  constructs instead of text: schema, table and column names stay validated and are always quoted
  by the dialect. Migrations set their statement and lock limits with bound values.
- The add-on's PostgreSQL TLS test runs whenever Docker is reachable instead of on request.
- Security profile `kritis`: gateway and control plane refuse a database URL without
  `sslmode=verify-full` (asyncpg: `ssl=verify-full`), including one without any `sslmode`; the
  gateway refuses its internal listener without TLS (ADR-0073).
- Gateway: `PAPAIA_STUDIO_CLAIM_PERSON_ID` is the suite-wide person id (the IdP user id, CORE-P01).
  Its value is checked (1 to 255 printable characters), and a token that carries it together with
  `client_id` is refused, so a service account never counts as a person. The add-on and the
  standalone stack set it to `person_id`; their Keycloak client maps the user id into that claim.

- Reviewer deputies: a deputy period lasts at most 90 days (was 180), one limit for the suite.
  Migration `0017_deputy_period_90_days` checks new entries only; entries recorded earlier with a
  longer period keep their end and are not shortened. The console checks the limit before saving.

- Console: the block outline shows full block names; long names wrap instead of being cut off.
- Builder (simple mode): required names (column, table, page, heading, key figure label, checklist
  items, required fields of tool blocks) are checked inline. While a field is empty the last valid
  value stays in force and the field says so, so the app stays valid and keeps saving. What still
  keeps the app from being saved is listed above the preview, each entry leading to its field, and
  the traffic light turns red for the state on screen.
- Builder (simple mode): the save state, undo and redo, the code switch, the traffic light with
  "Submit for approval" and save failures sit in a bar that stays in view below the top bar while
  the panes scroll; a failed save is an assertive alert there, and the page's scroll padding keeps
  focused fields from ending up under the bar (WCAG 2.4.11).
- Builder (simple mode): "History" also lists the steps saved before the workspace was opened
  (after a reload), with a link to the versions; only this session's steps can be undone. Adding a
  block shows a toast with "Undo", marks the block as new in the outline and scrolls it into view;
  each added block is its own undo step. A new column is added to the forms that save into its
  table.
- Catalog on phones: cards are compact (two lines of description, owner and version in the
  details) and the sort order moved into the filter drawer, so results start right below the
  search.
- Starter templates translate their `<title>` with the page (`data-i18n="title"`), so German
  documents no longer carry an English title, and scrollable tables are named by their caption
  instead of repeating the section's name (axe `landmark-unique`); a core test keeps both rules.
  Code workspace: the side and centre tabs wrap in the 20-26 rem side pane (1366 px screens)
  instead of cutting off "Vorschau".
- One name for sending a version to review: the code workspace, its dialog and the upload note say
  "Zur Freigabe einreichen" / "Submit for approval" (button "Einreichen" / "Submit"), like the
  builder, instead of "Veröffentlichung anfragen" / "Request publish".
- German terms follow `docs/glossary.md` (new, aligned with papaia Flow): "Verbindung" replaces
  "Anbindung"/"Connector", "Datensicht" replaces "Datenansicht", "Qualifikation" replaces
  "Qualifizierung", "Regelwerk" replaces "Preset", "Ansprechperson des Teams" replaces "Champion",
  and the admin's "Datenflüsse" are "Datenwege" (a flow is a papaia Flow term). A console test fails
  when one of the old words returns to the German console, core or gateway texts.
- Plain language for people who build with blocks and use apps (M6): the builder's settings tab
  leaves out short name, labels, purpose category and the report and audit flags (the code view
  keeps them) and describes each audience by who checks the app instead of tiers and
  qualification levels; catalog cards, details and the review filter say who checked an app
  ("Reviewed by the team") instead of "Tier T". "Available sources" shows "Cannot be connected" in
  the interface language with the add-on's reason marked as English.
- Builder start page (`/builder`): without a describe assistant on the platform the box says so
  before anyone types and asks "What is recorded?"; the app is built from the named fields (types
  guessed from the words). Starter cards and the fallback after a failed assistant call start
  neutral, with the person's description as the first text, instead of a template's example
  content; only the template gallery carries examples. Once there is a description, the inferred
  name can be edited, and apps with a similar purpose are listed. Names drop phrases like "I would
  like a list, where we ...". The describe box has no placeholder any more; the workspace hides its
  assistant box when no assistant is set up.
- Console: leaving the block workspace with unsaved changes asks first (save and leave, leave
  without saving, or stay); a failed save keeps the person in the workspace.
- Console: block apps are submitted with one term, "Zur Freigabe einreichen" / "Submit for
  approval", for the button, the dialog and the traffic light. The dialog starts with "Who should
  use the app?" (only me, my team, my department, everyone), writes the choice into the manifest
  through the workspace's own save (no more conflicting commits from the dialog), names the
  audience on success and offers "Open app" and "Copy link". A waiting submission shows in the
  traffic light with "Withdraw submission"; "My apps" says when a live version keeps running while
  a new one waits (ADR-0062).
- Console navigation: one entry "Build an app" (`/builder`) replaces "New app", "Builder" and
  "Drafts"; the catalog's and My apps' build buttons lead there too (the catalog passes its search
  words as a first description). Drafts are a filter of My apps (`/my-apps?filter=drafts`; the old
  `/drafts` address redirects). "For developers" (`/builder/developers`) holds the code templates,
  "Start with code" and the command line with its sign-ins.
- Builder start page (`/builder`): "From a template" no longer leads to the developer page and a
  code workspace. A gallery of block templates (order overview, defect report, shift checklist,
  inventory) creates the example app and opens it in the simple mode. Code templates, "Start with
  code" and the command line are only offered under "For developers".
- Builder chat: a stable, cacheable system prompt carries the rules, a compact SDK reference and
  the block-app format; proposals use search/replace edits (whole files only for new or small
  files); files left out of the context are marked "not shown" and cannot be overwritten;
  vendored SDK files are never sent; answers are requested with a JSON Schema where the endpoint
  supports it; blocking check findings go back to the model for up to two repair rounds; the
  catalog is grounded with typed columns, parameters, tool inputs and synthetic sample rows (only
  for data up to `internal`); answers cut off at the token limit are reported as truncated. The
  default answer size is now 16384 tokens.
- Add-on: the catalog seed and the connector documents name the token endpoint as
  `${OIDC_ISSUER}/protocol/openid-connect/token`. The control plane expands it from the new
  `PAPAIA_STUDIO_CP_OIDC_ISSUER` (set to the core's `OIDC_ISSUER`) and `papaia-studio admin apply`
  from `OIDC_ISSUER`, so the placeholder host no longer needs a hand edit before the first start.
- Connector changes that name a data owner are applied only after two approvals: a catalog
  approver and the data owner, two different people (`waiting_for` on the change; first approval
  answers 202). The data owner may also reject.
- Console: the review queue names the version, team, data class and requester of each review so
  equal app names can be told apart, sorts open reviews by deadline (overdue first), labels closed
  tabs with "Abgeschlossen" and their own empty texts, searches by app, team and person, and claims
  several selected reviews at once under the caller's role. Deciding stays one by one.
- Inventory: app names link to the governance record (for roles that can open it), the list has a
  search over name, slug, team and accountable person and filters for kind, team, status, tier, data
  class and recertification due; filters live in the URL. `GET /exports/inventory` accepts the same
  filters, and the export links carry them, so a file holds what the page shows. Export links are
  shown only to roles that may export.
- Audit trail: newest events first (chain order on request), the "Concerns" column reads the event
  subject (it looked at the wrong place and was almost always empty) and names the app with a link
  for roles that can open it, rows can narrow the trail to one app or one pseudonym, a row opens a
  detail with subject, details and checksums, and filters live in the URL. `GET /api/v1/trail`
  gained `order=desc` with `before_seq` paging, `app_id` and `actor` filters, and
  `app_id`/`app_name` per event.
- People and roles: identity-provider default roles (`default-roles-*`, `offline_access`,
  `uma_authorization`) are no longer shown, the legacy `reviewer` role has a label, and the list can
  be filtered by platform role (new `role` parameter on `GET /api/v1/admin/users`).
- Console: on touch screens (coarse pointer) every control reaches 44 px, including checkbox and
  radio rows, tabs, menu items and chips; the whole catalog card opens the app (ADR-0063).
- Catalog search is word-based (ADR-0063): any word order, every word required, case, umlauts and
  hyphens folded, compound words found by their parts, small typos tolerated in longer words, name
  hits ranked first. The console searches while typing (debounced), offers "best matches" as the
  default order of a search, shows data sources in readable form and drops the free-text purpose
  filter.
- Guided tour: people who only use apps get a short tour of four steps. People with an approver
  role (team review, data owner, information security, DPO, works council, legacy `reviewer`) see
  the reviewer part right after the welcome, now including a "Meine Aufgaben" step; builders keep
  the original order. A page load that began with an app link never starts the tour, also not when the
  person goes on to the catalog. When the tour ends and nothing had focus before, focus moves to
  the page heading instead of the document body (ADR-0063).
- Runner on phones: the frame bar is a single line of about 48 px (back, app name, automated-system
  notice in short form, offline state, kiosk switch, details button); accountability, approval,
  data access and the actions open in a bottom sheet (ADR-0063).
- Offline (ADR-0063): the service worker answers a navigation without a connection and without a
  cached console with a static bilingual offline page instead of the browser's error page; catalog
  cards say "Needs a connection" while offline; the offline dialog starts with what does not work
  (apps cannot be opened or reloaded); kiosk devices without a queue still show "No connection".
  The web app manifest has PNG, maskable and apple-touch icons.
- The control plane is configured only through `PAPAIA_STUDIO_CP_*` variables in Compose and Helm.
- Gateway tokens carry `iss = PAPAIA_STUDIO_PUBLIC_URL`; the separate `PAPAIA_STUDIO_STS_ISSUER` setting is
  gone and connectors and the control plane are configured with the public URL.
- The OIDC callback is `/gw/v1/auth/callback`; the console uses `/gw/v1/...` and `/api/v1`.
- The gateway accepts plain `http` for an identity provider on a `*.localhost` name (RFC 6761), in
  addition to `localhost` and loopback addresses.
- Credential references in configuration examples use `env:PAPAIA_STUDIO_SECRET_<NAME>` or
  `file:<name>`.
- A killed app answers `423 killed` from the control plane's release resolution to people who can
  see the app (others still get `404`); the gateway reports reason code `killed` instead of
  `not_found` and does not cache it.
- The CLI channel may apply configuration (`PUT /connectors/{id}/tools`, `POST /policies`,
  `/config/...`, `GET /config-changes`); approving configuration changes, subject-request exports
  and erasures, and applying a settings preset require step-up.
- The device confirmation page sends `Referrer-Policy: same-origin` (was `no-referrer`, which made
  browsers send `Origin: null` and every confirmation fail the CSRF check).
- `/.well-known/oauth-authorization-server` is routed to the gateway in Compose, Helm and the papAIa
  add-on; the builder MCP server is reached only at `/builder/mcp`, so the console's `/builder/...`
  pages work behind the proxy.
- Development realm: synthetic users have stable ids across re-imports; `data-owner` holds Q4.
- The quiz buttons' accessible names start with their visible label (WCAG 2.5.3).
- ADR "console user and author areas" renumbered from a duplicate 0027 to 0028.
- Product name `papaia-studio` ("papaia Studio") for packages, images, the CLI, the Helm chart,
  environment variables and the app manifest (ADR-0032).
- The console's language follows the person's own choice, then the profile language, then the
  browser's preferred languages, then `PAPAIA_STUDIO_DEFAULT_LOCALE`.
- The German accessible name of a template card's "use" link starts with its visible label
  (WCAG 2.5.3).
- The information-flow register names, per data source, the connector auth mode and whom the
  downstream system sees (`downstream_identity`: the signed-in person, or a service identity for
  `service_view` data views); the console shows it as a column.
- Development profile: an `identity-probe` service and realm configuration for RFC 8693 token
  exchange, used by the end-to-end user-story suites.
- Release 0.2 integration: `POST /api/v1/apps:import`, `POST /api/v1/apps/{id}/drafts/{draft}:import`
  and `…/imports/{import_id}:apply-fixes` (M5; ZIP or folder upload with check report and guided
  fixes; job `import_purge`; ADR-0049).
- SCIM 2.0 reaches the control plane through the gateway at `/scim/v2/` (Caddy, add-on nginx and
  Helm ingress): bearer required, refused with a session cookie or from a cross-site browser
  context, 1 MiB body limit, rate-limited (M6, ADR-0050 item 5). Before, the identity provider could
  not reach SCIM at all, so a leaver never ended CLI grants.
- The identity probe verifies the app context assertion it receives on token-exchange calls
  (signature against the gateway JWKS, `ty_tok` binding, lifetime) and reports it to the identity
  suite.
- Full-stack suite `tests/e2e/full-stack/release-02.spec.ts`: ZIP upload with an automatic fix and a
  refused hostile archive, "My data", deputies and review capacity, kiosk enrolment and revocation,
  SCIM leaver ending a CLI grant, size profile with four-eyes preset activation, and the
  works-council feed with objection and withdrawal. Screenshots are written per locale
  (`docs/screenshots/en/`, `docs/screenshots/de/`); a deploy test checks every embedded image.
- Wiki connector (M3): lists `wiki_edit_page` (`access: write`) and `wiki_link_status`. Edits run as
  the person's own wiki account; the wiki MCP server must run with
  `WIKI_ATTRIBUTION=per_user_required`, which never writes through its bot account. The pinned tool
  fixture is re-captured from the server.
- SDK: `studio.export.create({..., attach: true})` keeps the file for the app's own
  `egress.send` mail instead of downloading it and returns a typed `exportId`; the bridge strips
  `attach` before the gateway, validates the returned id and never passes the download URL.
- "My data" (S10) lists the works-council mail reminder subscription (masked address, settings,
  waiting and served mails) for Art. 15 completeness.

### Fixed

- The app host presents its client certificate to the control plane under the suite PKI (#22).
  It handed the certificate to httpx as `cert=` next to the CA file as `verify=`; httpx builds its
  context from the CA file and leaves `cert=` out, so the control plane, which tells the app host
  by the subject CN of its client certificate, answered every kill-list poll with 401 and the app
  host stayed unready. The app host now loads the CA and its client certificate into one TLS
  context, as the gateway does.
- The console image is the same whatever day it is built. The busybox upgrade adds the account
  `klogd` with the day of the build as its last password change in `/etc/shadow`, so a build on
  another day than the pinned one gave another digest and the release build refused it. The
  install step now sets every such day later than `SOURCE_DATE_EPOCH` to the day of
  `SOURCE_DATE_EPOCH`.
- The healthcheck of the control plane passes with the suite PKI. It asked
  `https://localhost:8080/readyz` and verified the certificate, which names only
  `papaia-studio-control-plane`, so on an installation with the suite PKI the control plane never
  became healthy and the gateway, the app host and the builder MCP server never started. The check
  now connects to the container's own listener on 127.0.0.1 and verifies the certificate against
  `papaia-studio-control-plane`, the name the manifest asks the suite PKI for; hostname
  verification stays on.
- Console image: busybox, busybox-binsh and ssl_client `1.37.0-r32` instead of the base
  image's `1.37.0-r31`, which carries CVE-2026-140044 (high).
- The add-on requires contract generation 20 of core 1.10.1 (`requires.addon_api: [20]`,
  `papaia_compat: ">=1.10.1"`). Core 1.10.0 issues no audit client certificate for the add-on
  source `papaia-studio` before `up`, so Studio ran there without delivering an audit row; that
  core now refuses the add-on instead.
- The gateway delivers its audit rows to `papaia-audit` in the stack (#15). The add-on set none
  of the ingest settings, so every row stayed in the gateway's outbox, and `papaia-audit` takes
  only certificates of its own ingest CA. The gateway now presents the audit client certificate
  the core issues for the source `papaia-studio`, read from the folder
  `PAPAIA_STUDIO_AUDIT_CLIENT_DIR` at each delivery and again when it changes, and checks the
  server against `ca.crt` of that folder; with the folder, `PAPAIA_STUDIO_AUDIT_INGEST_URL`
  defaults to `https://papaia-audit:8443/v1/ingest`. `PAPAIA_STUDIO_AUDIT_TLS_CERT`, `_KEY` and
  `_CA` are gone. Missing or unusable files no longer stop the gateway (the kit's transport
  loaded them at the start and failed it): the rows wait in the outbox and the log names the
  cause. The add-on's one-shot `papaia-studio-audit-init` copies the core's folder
  `infra/audit/clients/papaia-studio` for the gateway's account before every start (all three
  files or none, root with `CHOWN` and `DAC_OVERRIDE`, no network; the volume
  `papaia-studio-audit-client` is never backed up), and the manifest attaches `papaia-audit`
  (ADR-0081, amendment).
- Console image: nginx `1.30.8-r1` instead of `1.30.8-r0`, which the Alpine 3.24 branch no
  longer carries (the build failed at the version pin), and OpenSSL `3.5.10-r0` (`libssl3`,
  `libcrypto3`) instead of the base image's 3.5.9 with a high finding fixed in 3.5.10.
- `PAPAIA_STUDIO_TRAIL_PSEUDONYM_KEY`, `PAPAIA_STUDIO_ATTRIBUTE_SIGNING_KEY` and
  `PAPAIA_STUDIO_DATA_ENCRYPTION_KEY` are asked at install with the pattern of their sibling
  keys (32 random bytes, base64), so a wrong value is refused there.
- `papaia-studio-migrate` runs as the account of the core's configuration directory, like
  the control plane, so it can read the control plane's folder of the suite PKI (mode
  0700); it failed with a `PermissionError` on every core whose account is not 10001.
- The realm client `papaia-studio-gateway` the add-on ships has a description of at most
  255 characters, the limit of Keycloak's column; the core's realm sync no longer fails
  when it creates the client.
- The add-on's `PAPAIA_STUDIO_PUBLIC_URL` takes its default from the core
  (`default_from_core: STUDIO_HOST`), the address the core gives the host `studio`, so an install
  without questions no longer leaves it at `CHANGE_ME`.
- The add-on passes the knowledge check of core 1.10.0 (contract generation 7,
  `lib/exposes.check_key_tools`; ADR-0044, amendment 2026-11-30). The knowledge source
  `papaia-studio.apps` names `find_apps` as its key tool, which the core accepts only as an
  operation of the module's own `exposes:`; it was a tool of the builder MCP server alone, and
  `compat.evaluate_addon` refused the add-on. The manifest now declares the builder server as the
  entry `studio.builder` (kind `mcp`, address `papaia-studio-builder-mcp:8090/mcp`, audience
  `papaia-studio-builder-mcp`, identity `person`) with every builder tool as an operation (class
  `internal` at most, ADR-0008), `addon_api` stays 14. The builder offers the standard operations
  of a person-serving entry: `describe_access` names the apps the person owns, by address, with
  `read` and `write`, and `check_access` answers for up to 100 apps whether a right holds
  (`delete` never); neither returns a title or content. Studio does not offer its own entry as a
  platform source. The deploy tests check that the key tools are operations and that the
  operations are exactly the server's tools.
- The add-on no longer ships the realm client `papaia-studio-builder-mcp`
  (`integration/infra/keycloak/papaia-studio-builder-mcp.json`). Core 1.10.0 creates and keeps
  the client of a declared audience and of every register client of a module itself, with the
  same settings (confidential, PKCE S256, no token exchange, no service account, no redirect
  URI); the shipped copy was a second description, which the papaia-addons contract check
  reports, and the core never imported it (no `client_secrets` entry). The builder signs nobody
  in at the identity provider: it authenticates at the Studio gateway.
- Release image build on linux/amd64 (PLT-36). The console and gateway images build the console
  with rolldown and lightningcss, which load their code for each platform from an optional
  dependency (`@rolldown/binding-linux-x64-musl` on Alpine for amd64). npm skips an optional
  dependency it cannot fetch or unpack without failing, and the build stopped later with "Cannot
  find native binding". Both images now check right after `npm ci` that every installed native
  package has its binding for the build platform
  (`apps/console/scripts/native-bindings.mjs`), install once more when one is missing and fail
  with the missing package named when it is still missing. A repository test holds the lockfile
  to a binding of every native package for every image platform and C library, and every image
  `npm ci` to keep optional dependencies and run the check.
- Route ceilings read strictly, the request class sent, gateway refusals read by code (STU-04-A3,
  PLT-06-A3, ADR-0086). A backend class that is not exactly a name of the scale (`bogus`, `""`,
  `Confidential`) or is missing gives its alias no route (`class_policy`), stand-alone too; before,
  it counted as the highest class. The same strict reading applies to the platform catalog, the
  gateway's backends, the control plane's stored catalog and the catalog view of config-as-code;
  the audit row names such a backend class `unknown`. Every model request (`llm.chat`, builder)
  carries `x-papaia-data-class` with the class of the call (frame label, builder `internal`),
  computed by the gateway, never by the app. Refusals of the platform's model gateway are mapped by
  their code (`x-papaia-error-code`, else the body): `class_exceeded` -> `data_class`
  (`policy.class_policy`), `invalid_data_class` -> `invalid_params`, `route_class_unknown` ->
  `unavailable`; each writes one `papaia.audit/1` row (`studio.llm`, alias, request class,
  `error_code` the code). Other answers keep their mapping; the builder no longer retries a refused
  request in another answer format.
- The German main catalogues (`apps/console/src/i18n/{de,user.de,consumer.de,release02.de}.ts`)
  use the platform glossary (S-24 Nr. 5, STU-30-A4): "Bauhilfe" for the build helper, "Assistant"
  for the module, "Not-Aus", "Audit-Log", "Vertretung", "Verwaltung", "Modell", "Funktion",
  "Anbindung", "App-Katalog", "KI-Landkarte" and "Aktivieren". Labels no longer use the restricted
  words "Prüfen", "Freigabe", "Konto", "Katalog", "Modul" and "Verbindung" outside their mapped
  place, and texts no longer show file names, keys, markup or "Token". The example domain of the
  single-domain notice and the app address preview are placeholder values, so the shown wording
  is unchanged. The 173 findings of these files are gone from `ui/words-known.yaml` (872 to
  692 in total).
- The German texts of the console features (administration, builder, tour, upload, inbox, my
  data, kiosk, works council) use the glossary terms (STU-30-A4, S-24 Nr. 5): "Not-Aus",
  "Verwaltung", "Audit-Log", "Modell", "Funktion", "Anbindungen", "Bauhilfe" for the building
  aid and "Assistant" for the module, the form of address "Sie" throughout, and no file names,
  paths, codes or markup in visible text. `ui/words-known.yaml` has no row for these catalogues
  any more.
- Texts outside the catalogues use the glossary terms too (STU-30-A4, S-24, S-26): the console's
  TSX text, the gateway's messages ("Verwaltung", "Modell", "Bauhilfe", "freigeschaltet" for
  enabling, "aktivieren" for putting a version into operation), and the user and operator guides
  under `docs/guides` in German and English ("Not-Aus" / "emergency stop", "Audit-Log",
  "Anbindung" / "integration", "Funktion" / "function", "Assistant" for the module, "Bauhilfe" /
  "build helper" for the building aid, "building block", "sign in" / "sign out"). "Freigabe" is
  only the decision of a second person; the data paths page keeps its own name and symbol, apart
  from the module Flow. The exception list `ui/words-known.yaml` and `make glossary-lower` are
  gone: `make check-glossary` fails on any finding. Code in an indented fence of a guide is no
  longer read as text.
- The console loads again in engines without regular expression modifiers (Node 22, older
  browsers): the kit's forbidden pattern `path` uses the scoped flag group `(?i:...)` of Python,
  which the console now translates into a plain group with both letter cases.
- The console pages pass the kit's design check inside `main#pk-main`: fields, legends and choice
  descriptions keep their gaps on the 0.25rem scale, tabs, the "Meine Apps" filter and the copy
  button of code blocks stand at least 8 px from other targets, running text keeps the kit's line
  length (`--pk-measure`), and a tab panel takes focus itself only while it has no focusable
  content.
- Model answers no longer reach the app with a Markdown link or image whose destination a browser
  resolves to a foreign host through a run of slashes and backslashes or a backslash escape
  (`[x](/\/host)`, `[x](//\host)`, `[x](\/\/host)`, `[x](https\://host)`); the address filter
  now treats any run of two or more slashes or backslashes before a host as a network-path
  reference and reads the text with Markdown backslash escapes undone (PLT-60-A3, ADR-0082).
- Christmas bingo template: the page title follows the interface language.
- Builder (simple mode): marking a column as personal data no longer breaks saving for team
  builders. A private draft may hold personal columns; the qualification for personal data is
  enforced when the app is shared or published (ADR-0061). A refused save says why, links to the
  qualification page and offers to take back only the latest step; other edits are kept. Below the
  needed level the "personal data" checkbox explains the consequence before it is ticked and
  cannot be ticked in a shared draft.
- Builder: the code editor shows the file again under the shell CSP. CodeMirror's style element
  carries a per-response nonce that the console's nginx writes into the `style-src` header and into
  `index.html` (`<meta name="papaia-csp-nonce">`); no `'unsafe-inline'`.
- Builder: saving without a note no longer fails. The settings save bar, the code editor and "New
  file" send a plain default note in the author's language ("Einstellungen geändert", "… geändert",
  "… angelegt"); the server still requires a note. A save refused as malformed names the cause
  instead of the generic error.
- New app from a template or an upload: the app's team is the author's department when it is one
  of their teams, as for block apps, instead of the first directory group (which could be a
  qualification group such as `papaia-studio-q3`).
- New app from a template: the purpose typed in the form is written into the manifest's
  `metadata.purpose` (with the name and description) in the first commit, so the data sheet no
  longer shows the template's example purpose.
- Runner on phones (up to 40rem): the frame bar is one line with the back link and the app name;
  accountability, approval, data classes, data access, "App info" and "Report problem" open under
  "Details", which also says when access is limited. The automated-system notice, the offline state
  and the kiosk "Switch person" stay visible. Wider screens are unchanged.
- Reviews: a reviewer of an open review can read the release under review
  (`GET apps/{id}/releases/{release_id}`) also when the app is private or the release moves it to
  another team; before, they got 404 although approving worked. Nobody else gains access; others
  still get the 404 of an unknown app.
- Console: the "Prüfungen" menu entry follows the approver roles the server lists reviews for (team
  reviewer, data owner, ISO, DPO, works council, compliance readers) and Q4 team members, instead of
  the legacy `reviewer` role only; data owners, DPOs and works-council members no longer miss their
  queue.
- Console: the review decision offers only the roles the server says the caller may act under, names
  the role on the claim button ("Als Datenverantwortliche Stelle übernehmen") and explains which
  roles a review still waits for when the caller holds none of them.
- Console: kill switches show the app name (and version) instead of an id, link to the app record
  only for people who can open it, offer "Bestätigen" and "Aufheben" only to holders of the
  kill-switch role, confirm through a dialog that repeats level, target, reason and start, and mark
  confirmations past the 48-hour window as "Frist abgelaufen".
- Control plane: the assigned reviewer of an open review can read the code diff of exactly the
  commit under review (`GET apps/{id}/commits/{sha}/diff`), by the rule of ADR-0060; other commits,
  people only in the queue and everyone after the decision keep the 404.
- Overview: the required-roles card no longer says "Ausreichend" for a role nobody holds (it says
  "Niemand"), and explains that people count once they signed in with the role; review capacity
  counts holders of the legacy `reviewer` role for tier T.
- Compliance pages show only what the role may use: "Datenschutz" offers the Art. 30 export to
  report readers, the request list to privacy coordinators and DPO readers, and the new-request
  form, approvals and downloads to privacy coordinators only; "Betriebsrat" and "Datenschutz" show a
  no-access notice to other roles instead of forms that end in 403.
- Accessibility: switching the builder between simple and code mode moves focus to the page
  heading instead of losing it (WCAG 2.4.3); the brand link, the sidebar account button and the
  data-flow matrix cells are named with their visible text first (2.5.3); meaningful text is at
  least 12 px (the smallest text token is now 12 px, sidebar headings and the brand byline use it);
  page-header actions, segmented tabs, filter fields and selects no longer widen the page at
  320 px (1.4.10).
- Builder accessibility (ADR-0064): canvas blocks are named like the outline and the selected one
  carries `aria-current`; the preview is one tab stop with arrow keys between blocks, sample
  controls stay inert until "Try out" is switched on; the screen title is an h3 below the
  "Preview" heading; blocks move to another page from a menu; undo and redo are announced and
  carry their shortcuts; phones keep the DOM order with a "Go to the preview" link; block names and
  sidebar labels are no longer cut off.
- The builder canvas follows the light or dark choice saved in the console (`data-theme`), not only
  the operating system; the code editor's content carries an explicit `tabindex` so its scroll
  region counts as focusable (ADR-0064).
- The English catalogues (`apps/console/src/i18n/*en.ts`, `apps/console/src/features/**/i18n/*en.ts`)
  use the platform glossary (S-24 Nr. 5, STU-30-A4): "Function" instead of "Tool", "Emergency stop"
  instead of "Kill switch", "Building block" instead of "Block", "Audit log" instead of "Audit
  trail", "Data path" instead of "Data flow", "Integration" instead of "Connector" or "Source",
  "Enable" instead of "Connect" for an offered integration, "App catalog", "Build helper" for the
  builder's helper, "Legacy system", "Permission" instead of "Scope" and "Activate" instead of "go
  live". Labels no longer use the restricted words "Review", "Approval", "Account", "Catalog",
  "Module", "Connection" and "Settings" outside their mapped place; the settings tabs of the
  editor, its building block labels and the app kind "Dashboard" are mapped to their glossary
  entries. Texts no longer show file names, setting names, keys, markup or "Token": examples,
  addresses and setting names that a text shows verbatim are placeholder values, and the built-in
  build rules for a chat assistant moved from the catalogues next to the instruction they belong
  to (`features/upload/prompt.ts`). Placeholders named after an outdated term are renamed in both
  languages. The 327 English findings are gone from `ui/words-known.yaml`, together with 53
  German findings that the shared placeholders and mappings removed (872 to 492 in total).
- Offline inserts (C2) are idempotent end to end: the shell sends the queue entry id with the first
  online attempt (`idempotency_key`) and reuses it for the replay; the gateway writes the receipt
  in the same transaction as the rows (migration 6) and answers a resend with the first ids, so a
  connection lost after the store no longer produces a second row (ADR-0057 amendment). The bridge
  refuses `store.insert` params other than `table` and `rows`.
- Accessibility: plain tables in the console (`.table-wrap`, for example `/inventory`) are
  focusable, named scroll regions (`TableWrap`), fixing axe `scrollable-region-focusable`.
- Console route focus no longer takes focus from a field inside the new page: it moved focus to
  the page heading 60 ms after navigation, which closed a combobox list the person had just opened
  and dropped the typed text (UI-14 deputy picker). A `#fragment` link now focuses its section.
- Policies (C6): open four-eyes proposals stayed out of the console's pending list once the tenant
  had more than 50 policy versions (the list was the first page, oldest first). `GET
  /api/v1/policies` takes `status` (for example `proposed`), and the console asks for open proposals
  by state.
- "New app" warns about an app of the same name also when the person has more apps than one list
  page: the check asks the server by name (`q`) instead of looking at the first, oldest page only
  (UI-04).
- Gateway: the short memory of "release not resolvable" (SR-09) is keyed by the person's groups as
  well, so someone just added to the group an app is shared with and signed in again is not refused
  with `not_found` for up to five seconds.
- End-to-end: sign-ins of one synthetic user are spaced across workers. Keycloak records a login
  attempt before checking the password, and parallel sign-ins of one account within a second
  disabled it for a minute (`user_temporarily_disabled`, shown as "Invalid username or password").
- End-to-end: the blocks that switch or assert tenant-wide settings (size profile, works council,
  preset proposals in `release-02`, `mail`, `ui-workscouncil`, `ui-profile`, `ui-preset-editor`)
  hold a cross-worker tenant lock. The files said "do not run in parallel" without enforcing it, and
  with three workers the profile changed under another block (flaky M8 and UI-08 runs).
- Load test (C1): `make loadtest` no longer sources the Compose env file as a shell script (an
  unquoted multi-word value broke it); `LOADTEST_PEAK_VUS` sets the peak; the README names the
  demo-connector prerequisite. A laptop measurement is recorded in high-availability.md.
- Rights-proof overlay (M2): the seed waits for Paperless and Qdrant; the wiki leg runs the wiki
  MCP server with `WIKI_ATTRIBUTION=per_user_required` against a MediaWiki with Extension:OAuth and
  a registered consumer; MediaWiki's settings link is readable by Apache; the suite looks up IdP
  groups with the env file it runs with. The suite passed steps 1–5 with all three sources.

- Console findings of the third review round ([docs/security/review-2026-11.md](docs/security/review-2026-11.md),
  "Console findings"), all texts in German and English:
  - Kiosk: taps and typing inside an app keep the session alive. The platform prelude (and the SDK
    without a prelude) reports bare input activity over the bridge port, throttled; the bridge
    hands it to the shell's idle countdown and never to the gateway, and the console refreshes the
    gateway session so its server-side idle timer sees the activity too (UI-02). Kiosk controls,
    including the idle dialog, enrolment and "Switch person", are 56 px high; the signed-out start
    page names the device and its location (`GET /gw/v1/kiosk/device`, UI-12). The kiosk admin
    form picks allowed apps by name (`GET /api/v1/admin/kiosk-devices/app-choices`) and limits idle
    time to 600 s like the API (UI-13).
  - Upload dialog: "Fix selected" keeps the created app, so further fixes and "Open in the editor"
    keep working, and the summary reads "Fixes applied" (UI-03). Closing the dialog after the
    upload created an app moves to that app's editor, and the new-app form warns about an app of
    the same name (UI-04). On phones the intro collapses after upload and the actions share one row.
  - Size profiles: labels and hints come from the shipped presets (`GET /admin/profile` returns
    `options`), the required-roles tile previews the selected profile and preset names are
    translated (UI-06). The only administrator can activate the first profile once, without a
    second person, when the target preset needs one administrator; the trail records
    `profile.bootstrap_activated` and the works council is notified
    ([ADR-0055](docs/adr/0055-first-profile-activation-by-the-only-administrator.md), UI-07).
  - Works-council feed: the app's purpose, the sources by name and purpose with their k minimum,
    labels for purpose categories, "Users of the app" instead of "People affected", the effect text
    of the preset's feed mode (`feed_mode`), the menu entry while items are still open, objected or
    awaiting a decision (`ui_profile.works_council_pending`), the profile link only for platform
    administrators, and a form to withdraw all objections by works-council resolution with a
    resolution reference (UI-08, UI-09, UI-10, UI-11, UI-16; ADR-0040 amended).
  - Deputies are chosen by name from people who hold one of the caller's review roles
    (`GET /api/v1/me/deputies/candidates`); an unknown account answers `deputy_unknown`; the
    section is linked from the review queue and the user menu (UI-14).
  - "My data" names platform roles in words and only counts the identity provider's technical
    roles; owner relations and request states are labelled (UI-15).
  - The data catalog and the confirmation of a pending change warn when a user-context source names
    the person by `preferred_username` or `email` (RT-11, console part).
  - README status: pre-release 0.2.
  - Found in the live run: the kiosk start page now gets the device's location from the control
    plane, and keeps the device name when the shell clears its cache after a `401`.
- MS SQL integration test against the real test server (`services/gateway/tests/test_mssql_integration.py`,
  marker `mssql`): k minimum, parameter from a claim, timeout, `INSERT` refused by the guard and
  by the read-only login.
- Data-subject search and export read the row-label columns the gateway's store actually writes
  (`_label`, `_readers`, ADR-0020). Before, the control plane looked for `_ty_label_class` and
  `_ty_label_readers`, so a search reported the table's class instead of a higher row label, and an
  Art. 15 copy contained the label columns. The copy also drops `_tenant` and `_created_by` now.
- The app host's internal credential may read `/internal/v1/killswitch/version`; before, the app
  host never became healthy.
- The console image contains `theme-init.js`.
- The gateway refreshes the IdP tokens of a session when the access token expires and re-reads the
  person's claims: group and role changes in the IdP reach running sessions, `token_exchange`
  connectors keep working after the first access-token lifetime, and a refused refresh (IdP session
  ended or revoked) ends the session. Before, IdP tokens were never refreshed.
- The gateway admits the team of a `reach: team` app that also lists `groups`, as the control plane
  does; before, only the listed groups could run it.
- `papaia-studio request-review` shows the server's review tier (publish preview) and falls back to
  the local estimate only when the server cannot be asked.
- The kpi-dashboard template reads the tabular result of `data.view` (`columns`/`rows`).
- Two parallel catalog changes no longer deadlock (500): both tenant counters take the trail lock
  first (ADR-0052).
- The governance trail stores a named deputy as a pseudonym, like the actor.
- Drift reports carry the tool's live definition, so `:pin` can accept it; before, it always
  answered `definition_not_observed`.
- A source that refuses a person with HTTP 401/403 is reported as `downstream_denied`, not
  `unavailable` (the MCP SDK hides the status; the gateway records it itself).
- The identity probe parses the canonical `ty_scope`; the end-to-end seeding approves catalog
  creations as a second administrator, so the suites pass on a fresh volume.
- MS SQL data sources with `encrypt=strict` are refused when they are saved, not at the first
  query: the bundled driver speaks TDS 7.4 only (ADR-0051).
- The Compose profile `mssql-test` starts: SQL Server gets `NET_BIND_SERVICE` (its binary carries
  that file capability, so `cap_drop: [ALL]` made every start fail with `EPERM`) and runs as
  `10001:10001`; `make mssql-test-up` creates a test CA and server certificate so the driver test
  validates TLS as in production. `mssql` and `mailpit` join a non-internal network `testhost`;
  before, their documented host ports were never published, because Docker publishes nothing for a
  container on internal networks only (ADR-0054).
- The MS SQL driver passes the host to python-tds as `dsn`; the deprecated `server` argument
  raised a `DeprecationWarning` that failed every connection under a strict warning filter.
- The "My data" end-to-end test accepts that an open access request is handed back instead of a
  second one (RT-09), so it passes in every engine and on a reused volume.
- Type and lint fixes found by the 0.2 integration run (control-plane tests, the k6 script,
  regenerated console API types); the context verifier package is in the CI matrix with a coverage
  floor of 90 %.

### Removed

- Backlog item C4 (one ERP vendor through OData) dropped together with every vendor-specific guide,
  example and deferred-register entry (principal propagation for that vendor). The generic read-only OData v2/v4 dialect of
  REST data views stays and is documented in `docs/connectors/odata.md` (amendments to ADR-0039
  and ADR-0051).
- `PAPAIA_STUDIO_CP_SMTP_URL` and the Helm value `mailDigest`: no component sent the
  works-council digest. The digest now goes out through the gateway outbox (ADR-0056); the
  variable stays removed.

- Variables no component read: `PAPAIA_STUDIO_STS_ISSUER`, `PAPAIA_STUDIO_ACCESS_LOG_RETENTION_DAYS`,
  `PAPAIA_STUDIO_UPLOAD_TTL_DAYS`, `PAPAIA_STUDIO_CONFIG_DIR` and `PAPAIA_STUDIO_CONFIG_SOURCE` (deployment),
  `PAPAIA_STUDIO_S3_*` and `PAPAIA_STUDIO_HTTP_PORT`. S3 bundle storage is reserved and refused by the Helm
  chart and the app host.

### Security

- The five Python based images take glibc 2.36-9+deb12u15 (CVE-2026-136270) and the util-linux
  packages 2.38.1-5+deb12u4 (CVE-2026-53613) from bookworm-security. The console image takes nginx
  1.30.9-r0, the revision the Alpine branch keeps now.
- `postgres:16.16-alpine` is pinned to the rebuilt digest `38fc304a...`, which carries the fixed
  `libxml2`, OpenSSL and busybox. The seven `libxml2` exceptions are gone; the 26 for the Go standard
  library in `gosu` run until 2026-12-29 and wait for the countersignature.
- The six images are re-pinned to the build of the tree with the kit release v0.1.0, the
  erasure journal the core binds in, the fixed zstd and zlib libraries and the builder's
  standard operations (PLT-36): the kit's wheel and npm package, `uv.lock`,
  `package-lock.json`, the console's kit texts, the control plane's journal module, the builder
  MCP server, the catalog adapter of `papaia_studio_core` and the Python images' upgrade step
  are image inputs, so every digest moves. The pins come from `make image-build` with the pinned BuildKit
  on an amd64 host (arm64 under emulation, as on the CI runner): two builds without cache in
  fresh clones gave the same six digests, and the same build of the previous pin commit gave
  exactly the pins of the CI build of the release branch. The pin check of the workflow
  "Images" on the release branch confirms them.
- Scan exceptions for the pinned `postgres:16.16-alpine` (PLT-36-A4): 33 fixable findings on
  both platforms, seven in `libxml2` 2.13.9-r2 (Alpine ships the fixes) and 26 in the Go standard
  library inside `gosu` (go1.24.6); the newest digests of the tag and of `16.16-alpine3.23` carry
  the same ones. `.trivyignore.yaml` names each for the pinned digest from 2026-11-30 to
  2026-12-14; the security officer countersigned all 33 on 2026-11-30
  (`countersignature: signed 2026-11-30`), so the scan gate of a release run accepts them.
- Fixed zstd and zlib libraries in the Python based images (PLT-36-A4). The pinned base
  `python:3.12-slim-bookworm@sha256:935c3c5b...` and the newest digest of the tag ship
  `libzstd1` 1.5.4+dfsg2-5 (CVE-2026-124851, HIGH) and `zlib1g` 1:1.2.13.dfsg-1
  (CVE-2026-85091, HIGH), both fixed in +deb12u1 in bookworm-security, and the scan gate of the
  workflow "Images" failed on them in app-host, builder-mcp, control-plane, demo-connector and
  gateway. The apt step of the pam fix in the runtime stage now upgrades these two packages as
  well, to exactly these versions; `tests/repo/test_base_image_pin.py` holds every Python based
  image to it until a base re-pin carries the fixes.
- The papaia add-on passes the erasure journal gate of core 1.10.0 (contract generation 14,
  CORE-062; ADR-0087). Its Compose file mounts nothing of the backup target any more, which the
  core refuses even with `--force`: with its profile `lifecycle` the core creates
  `erasure-journal/papaia-studio.jsonl` (mode 0600, the account of the configuration directory)
  and binds that one file into the writer services, so Studio reaches no other module's journal
  and no `epoch`. The control plane, which writes every line, is now the service of the restore
  action `erasure-replay` (run as `docker compose run` of the control plane) and therefore a
  writer service; the separate action service `papaia-studio-lifecycle` is removed. The
  journal's module is `papaia-studio` (was `studio`), the name of the add-on and of the file the
  core creates. The control plane runs as the account of the configuration directory (`UID` and
  `GID` of the core's `.env`), its PKI certificate is issued for that account, and the one-shot
  `papaia-studio-erasure-key` hands it the key copy and the control plane's volumes while the
  bundle folder stays readable for the app-host. The prompt `PAPAIA_BACKUP_DIR` is gone.
- Fixed pam packages in the Python based images (PLT-36-A4). The pinned base
  `python:3.12-slim-bookworm@sha256:935c3c5b...` ships `libpam-modules`, `libpam-modules-bin`,
  `libpam-runtime` and `libpam0g` 1.5.2-6+deb12u2 with CVE-2025-6020 (HIGH, fixed in
  1.5.2-6+deb12u3), and the scan of the workflow "Images" failed on it in app-host,
  builder-mcp, control-plane, demo-connector and gateway. The current digest of the tag still
  carries the vulnerable version, so the runtime stage of these five images upgrades exactly
  these four packages to 1.5.2-6+deb12u3 in one apt step that removes the package lists, logs
  and caches it writes; the step goes away with the next base re-pin that includes the fix. A
  repository test (`tests/repo/test_base_image_pin.py`) fails while a Python based image would
  ship the vulnerable version. The image digests in the add-on are re-pinned from the build of
  the release branch.
- Release image pins checked where they are made (PLT-36, PLT-38). The workflow "Images" now
  runs on every push to a `releases/` branch and on pull requests into one that change an image
  input, the build definition or the add-on (path filter kept complete by a test), builds the six
  images for both platforms with the pin check (`make image-build
  IMAGE_BUILD_FLAGS=--verify-pin`), scans both platforms with the gate and writes the built
  references, their state against the pin and the manifest of each platform into the step
  summary (`make image-summary`, also after a failed check); pull requests into other branches
  keep the amd64 build. The release job builds with the pin check, pushes that build by digest
  (`scripts/release_images.py push`) and writes the tag only when the pushed digest is the pin;
  it no longer pushes a separate build. The build provenance (SLSA, per platform, from the
  buildx record) is attached as a signed `slsaprovenance` attestation beside the SBOM instead
  of inside the index, and verified. `make image-pin IMAGE_DIGESTS="component=sha256:..."`
  writes the digests of the CI build; `make image-layouts` unpacks one OCI layout per image and
  platform for the scanner (docs/operations/release.md, "Pin check on release branches").
- Release images built reproducibly and pinned by digest (PLT-36-A2). New
  `scripts/release_images.py`: `check` (`make check-images`, part of `make lint` and of the job
  "Repository checks") holds every compose file of the add-on to `name:version@sha256:digest`
  for the six Studio images (the project version) and every third-party image (never `latest`,
  `dev` or a branch: a third-party tag names a version), one digest per image, and `.env.example` to the same pins; `build`
  (`make image-build`) builds the six images for linux/amd64 and linux/arm64 with BuildKit
  v0.27.1 pinned by digest, `SOURCE_DATE_EPOCH` and revision label of the last commit that
  changed an image input, rewritten layer times and no attestation inside the index, from a
  clean export of the committed inputs (git-ignored files such as the vendored SDK copies never
  reach an image), into one OCI archive per image, without pushing; `pin` (`make image-pin`) writes the digests into the
  compose file and `.env.example`, every entry of one image together; `verify-pin`
  (`make image-verify-pin`) builds again and compares; `built` prints the references. The build
  stages declare `SOURCE_DATE_EPOCH`, so the installers in them see that time; the Python images
  drop uv's `uv_cache.json` records (build time of the local packages, not read at run time) and
  their `RECORD` lines, the console drops `/var/log/apk.log`. Two cold builds of one tree on one
  host give the same six digests.
  `make build-images` stays the single-platform build for development. The add-on now pins the
  six images by digest; these pins come from a workstation build and are replaced by the
  digests of the CI build (docs/operations/release.md).
- Console image: nginx `1.30.8-r0` instead of `1.30.7-r0`, which the Alpine 3.24 branch no
  longer carries (the build failed at the version pin); brotli, musl and zlib pins unchanged.

- Image scan gate: a CRITICAL or HIGH finding with a fix fails the scan of every gated image,
  one without a fix is reported and does not (PLT-36-A4). The scanner writes the complete JSON
  report (no `--ignore-unfixed`, no severity filter); `scripts/ci/image_scan_gate.py` decides
  from it in the workflow `Images`, `make image-scan` and `make rights-proof-image-scan`. Fixable
  HIGH findings now fail too (before: printed only). Each run keeps the reports and `no-fix.txt`
  as the artifact `image-scan-<component>` for 90 days and writes the counts per image to the
  step summary; the workflow also runs monthly and on demand for the monthly review
  (docs/operations/release.md). Exceptions are only 14-day, digest-scoped entries for
  third-party images (countersignature as before); the gate refuses other entries and fails on
  expired ones. The `gosu` exception for `postgres:16.16-alpine` (fixable, no digest, longer
  term) is withdrawn. A self test on every pull request (`make check-scan-gate`) feeds seeded
  reports through the gate. The gate accepts the list of fixed versions Trivy writes for
  language packages (`1.24.13, 1.25.7`) and still refuses line breaks and `::` in it. On a
  published release it refuses exception entries whose countersignature is still pending.

- Wiki test image of the rights proof takes the fixed Debian libraries (PLT-36-A4): the base
  moves to the newest 1.44 digest (`mediawiki:1.44.6`), which still ships `libzstd1`
  1.5.7+dfsg-1 (CVE-2026-124851, high), `zlib1g` 1:1.3.dfsg+really1.3.1-1+b1 (CVE-2026-85091,
  high) and further fixable HIGH and CRITICAL Debian findings. As a test-only image,
  `deploy/compose/rights-proof/mediawiki/Dockerfile` upgrades every installed Debian package to
  the pinned snapshot.debian.org timestamp `20261125T000000Z`, signature checks on, no package
  added; user, port and volumes unchanged. New `make rights-proof-image-scan` builds the image
  and fails on any HIGH or CRITICAL finding of its Debian packages with a fix; the workflow
  "Rights proof (source level)" runs it. No scanner exception added.
- Resolved a moderate advisory in a transitive `minimatch` dependency of the lint toolchain
  (GHSA-g3hv-75wg-m249) through an npm override.
- Internal security review 2026-11 ([docs/security/review-2026-11.md](docs/security/review-2026-11.md)):
  - The gateway's `/api/v1` proxy rejects dot segments, encoded separators and control characters
    and checks the final upstream path, so a user can no longer reach `/internal/v1` through it.
  - Downstream STS tokens can no longer be minted for the control-plane audience; principal
    assertions carry their own `typ` (`ty-principal+jwt`) and the control plane refuses anything
    else. Connector audiences must be unique and may not name the control plane or the issuer.
  - Platform roles are always on the gateway's role deny-list.
  - The app-host serves HTML only into an iframe (`Sec-Fetch-Dest: iframe`) and adds a CSP
    `sandbox` directive, so a direct visit to the user-content origin runs no app code.
  - The app-host has its own internal credential, which opens only the kill list.
  - Weakening a connector tool (lower data class, wider access or fewer required groups)
    needs approval by a second data owner (`:approve-change`).
  - Catalog internals (connector URLs, view definitions, LLM backends, drift reports) and commit
    contents are visible only to the roles that manage them.
  - Presets enforce the data-class floors for third-country and non-local LLM routing.
  - `max_rows` applies to text tool results; results that cannot be cut fail closed.
  - Freezes record their reasons; lifting one reason no longer lifts another.
  - Owner kill targets and owner/delegate changes are recorded in the trail as pseudonyms with a
    break-glass mapping.
  - Logs: JSON lines with a request id across gateway, control plane and connectors; exception
    messages and server access logs are no longer written; the Caddy access log drops client
    addresses and request headers.
- GDPR subject requests reach app stores: the gateway grants the control-plane role read and delete
  access to every app schema (`PAPAIA_STUDIO_STORE_ERASURE_ROLE`).
- The gateway reports daily per-app usage to the control plane (`gateway.app_usage`,
  `PAPAIA_STUDIO_USAGE_REPORT_INTERVAL`), which feeds inactivity detection.
- Apps with an `llm` permission show an always-visible automated-system notice in the frame bar
  (LLM-06).
- CI enforces coverage floors (`scripts/coverage-floor.sh`); the E2E workflow runs all harness
  projects on every pull request and the smoke test nightly.
- Second review round ([ADR-0030](docs/adr/0030-closing-label-oracles-and-single-person-redirects.md),
  `docs/security/review-2026-11.md`): store answers carry the probe label and refuse write-down
  (`ifc_store_write_down`); tool arguments and view parameters are information-flow sinks
  (`ifc_tool_argument_label`); failing tool calls taint the frame; the console sends one frame
  per iframe and `PAPAIA_STUDIO_IFC_REQUIRE_FRAMES` defaults to `true`; protection-relevant catalog
  changes and weaker tenant settings need a second person (`202` with `pending_change_id`); the
  control plane enforces the shared channel and step-up table (`PAPAIA_STUDIO_CP_STEP_UP_MAX_AGE`);
  catalog URLs refuse link-local and metadata addresses; `PAPAIA_STUDIO_FORWARDED_ALLOW_IPS`; atomic
  device-code transitions; capped outbound answers and bounded release caches.

### Known gaps

- See [ADR-0018](docs/adr/0018-integration-contract-alignment.md): console, CLI and builder
  endpoints, generated console API types, the CLI device flow and the access path for data-subject
  requests to per-app stores (all closed).
- See [ADR-0029](docs/adr/0029-integration-fixes-after-full-stack-run.md): the exfiltration suite
  runs against the real app host with its own shell, not yet against the Compose stack.
- See [ADR-0019](docs/adr/0019-release-0-1-scope-adjustments.md): maintenance mode, circuit
  breakers, release signatures, access-log retention and break-glass, and Prometheus metrics move
  to release 0.2.
- Release 0.2 deferred register (roadmap, "Deferred from 0.2"): two-hour real-stack rights proof,
  `enforce` as the servers' default, a real Entra tenant test, badge reading, measured
  sizing, offline reads and changes, approved write actions; from the
  integration run also MS SQL `encrypt=strict` and a full-stack run of an MS SQL view with user
  context (the works-council mail digest and full-stack runs of outbound mail and webhooks
  shipped, ADR-0056; photo capture, the offline queue and the preset editor shipped, ADR-0057 and
  the ADR-0048 amendment).
- Correction: file-backed data views were described as part of 0.1 but were not implemented; they
  ship with 0.2.

[Unreleased]: https://github.com/Fidonis/papaia-studio/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Fidonis/papaia-studio/releases/tag/v0.3.0
