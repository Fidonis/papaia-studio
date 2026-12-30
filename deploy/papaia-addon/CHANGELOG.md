# Changelog

All notable changes to the `papaia-studio` add-on are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [0.3.0] - 2026-12-29

First published version of the add-on. Version 0.2.0 below was never published; 0.3.0 contains its changes.

### Added
- A third model need, `papaia-documents`, for reading documents (ADR-0110): Studio's own key now opens a model the
  operator gives this name in the model gateway. The core ships no such alias; without one Studio works as before, and
  `papaia-ctl addon start` and `doctor` warn that the need has no route. The start after the update replaces
  Studio's key once. Models are added and tested in the console; see README, "Reading documents".
- Flow, Data, Me and the workplace without settings (ADR-0091): the gateway finds Flow and Data in the
  platform catalog and follows it without a restart; the new entry `studio.api` (audience
  `papaia-studio`) offers Studio's tasks to Me and Flow and the person's apps to Flow;
  three widgets for the workplace. The task source is on. The gateway joins Flow's network while Flow
  is there and offers the internal network `…-papaia-studio-modules`.
- The roles `studio-member`, `studio-author`, `studio-reviewer` and `studio-admin`, created by the
  realm sync and translated by the gateway.
- `doctor` prints one line each for Flow, Data and the task source.
- Voice input for apps, **off by default**: `PAPAIA_STUDIO_SPEECH_MODEL` (alias of the model catalog),
  `PAPAIA_STUDIO_SPEECH_MAX_BYTES` (default 1 MiB) and `PAPAIA_STUDIO_SPEECH_TIMEOUT` (default 60 s)
  of the gateway. With an alias set, recordings of people's voices go to the backend behind it; read
  [Setting up voice input](https://github.com/Fidonis/papaia-studio/blob/main/docs/guides/voice.md)
  before switching it on. A reverse proxy that sets `Permissions-Policy` itself has to allow
  `microphone=(self)` for the console.
- Apps can read photographed documents and PDFs (ADR-0103). It works once a backend of the model catalog is
  marked `images: true`; the pages then go to that backend. `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` (default
  8192) and `PAPAIA_STUDIO_DOCUMENT_TIMEOUT` (default 120 s) bound a reading. Read
  [Reading documents](https://github.com/Fidonis/papaia-studio/blob/main/docs/guides/documents.md) first.
- Platform updates: `/run/papaia-halt` also carries the core's `write-lock.json`. While it is active Studio
  refuses writes with `STUDIO-HALT-003` (ADR-0100); no new mount or variable.
- `PAPAIA_STUDIO_METRICS_TOKEN` in `.env` reaches gateway, app host, builder server and control plane. Empty, the
  first three answer 404 on `/metrics` as before, and the availability alerts have no data.
- Restore without the core profile `lifecycle` (core 1.14.0): the control plane carries the label
  `de.fidonis.erasure.local-copy: "1"`, and `erasure-replay` with `PAPAIA_ERASURE_TARGET=none`
  applies the local copy of the erasure journal instead of refusing (#28).

### Changed
- **The model gateway is addressed as `model-gateway`** (contract generation 32, Fidonis/papaia#1009): the add-on
  attaches it under that name, and the model catalog document and the seeded model entries point at
  `http://model-gateway:4000/v1`. Requires papaia 1.16.0 or later (`addon_api` 32).
- The install generates the six keys as `PAPAIA_STUDIO_*_COOKIE_SECRET` (ADR-0107, #19). `PAPAIA_STUDIO_*_KEY` is empty
  in `.env.example` and takes keys of your own, which win over the generated ones.
- `papaia-studio-migrate` and the control plane refuse to start with a key that does not fit the stored data and name it;
  `PAPAIA_STUDIO_ALLOW_CHANGED_KEYS` starts anyway when the key is lost.
- Approvals follow the platform setting `approvals.four_eyes` without exceptions (ADR-0106).
- `papaia-studio-postgres` runs the image `ghcr.io/fidonis/papaia-studio-postgres` instead of the official
  `postgres:16.16-alpine`: the same PostgreSQL without the helper `gosu` (ADR-0101).
- papaia-kit 0.6.0, the visual line of suite 1.16. No new environment variable.
- The drop folder for data files (`PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR`) is `addon-data/papaia-studio/file-sources`
  in the workspace of the core (`PAPAIA_WORKSPACE_DIR`) by default instead of `./file-sources`: operator data does not
  belong between the files the add-on ships, because an upgrade brings a new folder.
- `integration/papaia-studio/builder-clients.yaml` fits the schema and is switched off: LibreChat needs a
  browser authorization, which the gateway does not offer (ADR-0099).

### Upgrade notes
- **Upgrade the core to 1.16.0 first.** An older core refuses this version and names the missing generation. The
  upgrade of the core from 1.15.0 stops while Studio 0.2.0 is active: take a backup, stop and remove Studio, upgrade the
  core, then install this version. Commands, and the order with Flow and the assistant:
  [Upgrades](https://github.com/Fidonis/papaia-studio/blob/main/docs/operations/upgrades.md#install-and-upgrade-as-a-papaia-add-on).
- Model entries that exist keep `http://litellm:4000/v1`: the seed only creates entries that are missing. That
  address answers only while LiteLLM is the active model gateway. If `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` is set and
  lists `litellm`, add `model-gateway` first.
- To follow the gateway, change the address of the backends of the existing entries in the console; the change needs
  the usual approval. Do this before adding a model: a new entry starts with the address of an existing one.
- For `papaia-chat` and `papaia-structured` entries that nobody has changed,
  `papaia-studio admin apply -f integration/papaia-studio/llm-catalog.yaml` does the same; run it with `--dry-run`
  first and read the plan. It overwrites both entries with what the document says: one backend, class `internal`, no
  required groups, switched on. Change a modified entry in the console instead.
- **Never empty or change a `PAPAIA_STUDIO_*_KEY` that is in use.** The update keeps these keys and adds six generated
  values that stay unused beside them. Without its key an installation cannot read its data, pseudonyms and trail.
- `approvals.four_eyes` is `off` by default in the platform. After the update whoever submitted a role mapping, policy,
  outgoing target, chat client, branding, emergency stop or privacy request may then approve it alone. Set it to `on`
  in the core before the update to keep a second person.
- Files in the drop folder `./file-sources`: an `.env` that names this folder keeps it, but the files stay in the folder of
  the old version. Move them to the new default folder and empty `PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR`, or set it to the
  absolute path of another folder outside the add-on (README, "Data files").
- PostgreSQL: nothing to do. The new image opens the existing volume; version and sort order are the same, no
  reindex is needed. A value of your own in `PAPAIA_STUDIO_POSTGRES_IMAGE` stays in force: remove it, or mirror the
  new image. The image starts only as `70:70`, as the add-on sets it.
- Confirm the pairings in the README ("Pairings"). Until then Me names Studio as not reachable in its task
  list. Flow 0.3 joins `…-papaia-studio-modules` and reaches Studio; Flow 0.1 does not.
- Whoever holds the older role `reviewer` in the papaia realm can approve releases of every team; check its
  holders before the upgrade.
- Under `PAPAIA_SECURITY_PROFILE=kritis` the gateway refuses to start with a `PAPAIA_STUDIO_FLOW_URL` or
  `PAPAIA_STUDIO_DATA_URL` without `https`, and uses no listed module without it.
- Every platform administrator (`papaia-admin`) becomes a Studio administrator through `studio-admin`.
- Once the realm sync manages the roles of `papaia-studio-gateway`, it takes the duty roles
  (`killswitch`, `dpo`, `iso`, `works_council` and the others) out of its token scope at every run. Map
  them again after each sync; until then nobody can trigger the emergency stop in Studio (README,
  "Roles").
- The control plane migrates its schema to `0038` (one table for started workflows, one for requests to
  enable a workflow, the level of a person's last sign-in, answer and lists of a privacy request, and the approval rules); the gateway has no new migration. Take the usual restore point first.
- Behaviour that changes with this version stands in one list in
  [Upgrades](https://github.com/Fidonis/papaia-studio/blob/main/docs/operations/upgrades.md#before-the-upgrade-to-03).
  Read it first; the items here are those of the add-on.
- With the preset `large` existing connections of chat clients end: its switch for them is off and is now
  enforced.
- The person reads the reason a privacy coordinator gives for a rejection. Requests rejected before show none.
- Registered chat clients now take effect. Look through *Administration › Settings › External programs*
  after the upgrade.
- An existing client `papaia-studio-gateway` keeps sending group names. Switch "Full group path" on in its mapper
  `groups` in Keycloak (README, Keycloak checklist, item 5).
- Flow 0.1 is not reachable for Studio; update Flow to 0.3.
- The install needs no `--accept-unlisted-images` on core 1.16.0: its bill of materials lists the images (README,
  "Images and certificates").
- After installing Flow run `papaia-ctl addon start papaia-studio` once.

### Fixed
- Signing out in Studio ends the platform session. The realm sync admitted only the sign-in callback as the way
  back, so Keycloak showed "Invalid redirect uri" and the person stayed signed in; the manifest now declares the
  addresses (`client_addresses`).
- The workplace can use Studio's builder server: the add-on names the platform's issuer to it
  (`PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER`).
- Groups `papaia-studio-q<level>` give the qualification level, as documented.
- The client `papaia-studio-gateway` sends full group paths, so sharing with a subgroup works.
- `PAPAIA_STUDIO_FLOW_TASKS_ENABLED=false` reaches the gateway.
- A stopped or started add-on and a changed list of approved callers no longer notify the
  connector administrators of a changed source (#17).

### Known gaps
- The handover of an analysis from papaia Data and the channel for papaia Assist (audience
  `papaia-studio-assist`) are neither declared nor switched on; #21 follows up in 0.4.0.

## [0.2.0] - 2026-11-30

Never published; released as part of 0.3.0.

### Added
- `exposes:` entry `studio.builder` (kind `mcp`): the builder MCP server with its nine tools and
  the standard operations `describe_access` and `check_access` as operations, audience
  `papaia-studio-builder-mcp`, identity `person`. Core 1.10.0 accepts the knowledge source's key
  tool `find_apps` only as an operation of the add-on's own `exposes:` (ADR-0044).
- Console frame from the gateway (ADR-0084): the gateway mounts the platform folder read-only at
  `/run/papaia/platform` (`PAPAIA_STUDIO_PLATFORM_CATALOG`) for the module switcher, module names
  and brand of the kit frame; the console passes every document to the gateway. The action
  `doctor` gains `studio_console_manifest`: it reports `fail` when the console image does not
  serve the entry script the gateway image's console manifest names (images of different builds).
- Action `doctor` (`papaia-ctl addon run papaia-studio doctor`, service `papaia-studio-doctor`,
  profile `actions`): `studio_app_domain` reports `ok` with a second domain for apps, `warn` without
  one and `fail` when a platform cookie covers the app hosts. Read-only, no credential; it reaches
  the platform hosts through the edge proxy (`PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN`, default
  `https://nginx-proxy-manager:443`) and reads the platform catalog mounted read-only.
- Platform emergency halt: the gateway mounts the core's `${PAPAIA_CONFIG_DIR}/state` folder
  read-only at `/run/papaia-halt` (`PAPAIA_STUDIO_HALT_DIR`; Compose does not create it, the core
  does before `up`). While `papaia-ctl halt set` holds, Studio refuses every write, send, delete,
  model call and flow start and shows the fixed notice on every signed-in console surface
  (shell, app runner, Flow task, kiosk).
- Model needs in the manifest (`exposes:` entry `papaia-studio`, contract generation 7):
  `papaia-chat` and `papaia-structured`. The core makes Studio's own model key for exactly these
  aliases (`PAPAIA_MODEL_KEY`); the catalog seed creates both aliases at the first start
  (`seed/default/llm-models/`), and the builder "from description" uses `papaia-structured`.
- Upgrade and reinstall documented (`docs/operations/upgrades.md`): Data is upgraded before
  Studio, `papaia-studio-migrate` and the gateway refuse the start with exit status 3 when a
  migration fails and leave the database unchanged, and `addon remove` (not `uninstall`) keeps the
  secrets that open the kept volumes.
- Realm client `papaia-studio-builder-mcp`: Studio's register client and the audience of the
  `exposes` entry `studio.builder`, which the core's realm sync creates and keeps (confidential,
  PKCE S256, no token exchange, no `offline_access`, no service account, no redirect URI). The
  add-on ships no definition of it: core 1.10.0 manages the client of a declared audience itself.
- Internal TLS from the suite PKI (ADR-0073): with `PAPAIA_PKI_DIR` set, gateway and app-host reach
  the control plane over TLS 1.3 with client certificates, the control plane fetches the STS keys
  from the gateway's internal listener (`:8081`) over TLS, and PostgreSQL accepts only TLS with
  `verify-full` clients. The manifest asks the PKI for the certificates (`pki:`). Unset, nothing
  changes.
- `PAPAIA_DEPUTY_MAX_DAYS` (suite-wide, default 90, 1 to 1095) sets the longest reviewer deputy
  period (ADR-0074); `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS` overrides it for Studio only. Leave both
  unset to keep 90 days.
- Catalog seed: `integration/papaia-studio/seed/` (`default/connectors/*.yaml`)
  is mounted read-only into the control plane
  (`PAPAIA_STUDIO_CP_CATALOG_SEED_DIR`) and creates missing connectors at
  start-up; tools are pinned afterwards, and new connectors added later need a
  second administrator (ADR-0035, ADR-0050). Optional seed documents for the
  wiki and knowledge-map connectors are in `papaia-studio-optional/seed/`.
- Token-endpoint and outbound-host allowlists, grant refresh, kiosk `acr_values`,
  file-source mount, outbound mail and SCIM token variables.
- Knowledge map: `knowledge:` declaration of the source `papaia-studio.apps`
  (generation marker `@UNDECIDED@`, `requires.addon_api` stays 2), optional
  connector and link `papaia-studio-link-knowledge-map` (profile
  `knowledge-map`), audience mapper `mcp-knowledge-map`.
- Audience mapper `wiki-mcp` and back-channel logout on the gateway client.

### Changed
- Erasure journal per the core's contract (contract generation 14, ADR-0087): the Compose file
  mounts nothing of the backup target; the core binds `erasure-journal/papaia-studio.jsonl` into
  the writer services. The control plane is the service of `erasure-replay` and runs as the
  account of the configuration directory (`${UID:-1000}:${GID:-1000}`); its PKI entry has no
  `uid`. `papaia-studio-erasure-key` hands that account the key copy and the volumes
  `papaia-studio-bundles`, `papaia-studio-git` and `papaia-erasure`.
- The six Studio images are pinned as `name:0.2.0@sha256:<digest>` in the compose file and in
  `.env.example`; every entry of one image names the same digest (`scripts/release_images.py
  check`). The digests are those of the build with the kit release v0.1.0, the erasure journal
  the core binds in, the fixed zstd and zlib libraries and the builder's standard operations.
- Apps on a separate origin in both operating modes (S-08, security §4.1): the app-host drops
  incoming cookies and never sets one; the gateway receives `PAPAIA_STUDIO_CORE_APP_DOMAIN`
  (`INGRESS_APP_DOMAIN`), derives the same app origin as the console and refuses writes from it
  (security event `app_origin_write`).
- The control plane mounts `${PAPAIA_CONFIG_DIR}/platform` read-only at `/run/papaia/platform`
  and reads `services.json` every 30 seconds. The catalog seed
  (`PAPAIA_STUDIO_CP_CATALOG_SEED_DIR`) now holds the model aliases only.
- Contract generation 14: `requires.addon_api: [14]` (papaia >= 1.10.0, which serves 1 to 19):
  `integration.nginx` (12), `volumes` (13) and the reserved action `erasure-replay` (14) are the
  newest keys the manifest uses; a core with an older generation refuses the install. Data is declared as optional neighbour
  (`requires.addons: [{id: papaia-data, optional: true}]`).
- Hosts through add-on ingress (`integration.nginx`): the core creates the proxy hosts `studio`
  (console, which passes the gateway's and the builder MCP server's paths on) and `apps`
  (app-host, on the second domain when one is configured, otherwise under the base domain). The
  reference file `integration/infra/nginx/papaia-studio.conf` is gone.
- A second domain for apps is optional: `PAPAIA_STUDIO_USERCONTENT_URL` empty means the core's
  `apps` host (`INGRESS_APP_DOMAIN` from the core's root `.env`, locally
  `<env>.papaia-apps.localhost`, otherwise `https://apps.<base domain>`); a set value that differs
  from the core's is refused at start. An app host equal to the Studio host or to the base
  domain above it is refused.
- The console resolves the gateway and the builder MCP server per request (Docker DNS), so it
  starts before them and follows a recreated container.
- The gateway and the builder MCP server believe `X-Forwarded-For` only from the app network's
  subnet (`PAPAIA_STUDIO_NET_SUBNET`), never from any peer. No service publishes a host port.
- Client `papaia-studio-gateway`: `fullScopeAllowed: false`, no fixed audience mappers, explicit
  default scopes and no optional scope (no `offline_access`). The `aud-*` scopes it exchanges for
  come from the confirmed pairings of the core's realm sync; the Studio realm roles are mapped
  into its token scope (`scopeMappings` in `papaia-studio-realm-roles.json`).
- A refused exchange for an ended session answers with message key `gateway.session_expired` and
  reason code `identity_revoked`.
- Wiki connector audience `mcp-wiki` instead of `wiki-mcp`.
- PostgreSQL `16.16-alpine`, pinned by digest in `docker-compose.yml`
  and `.env.example`; the manifest no longer marks PostgreSQL as floating.
- The gateway reads `person_id` (`PAPAIA_STUDIO_CLAIM_PERSON_ID=person_id`), the Keycloak user id
  that the suite uses for separation of duties (CORE-P01). The client template gains the property
  mapper `person_id`.
- All papaia Studio images (gateway, control plane, console, app host, builder
  MCP server, demo connector) move to 0.2.0.
- Wiki connector: tool names of the OIDC wiki MCP server (`wiki_*`), audience
  `wiki-mcp`, read tools only (the server writes through one bot account).
- Paperless and Qdrant connectors carry their `token_exchange` block and a
  `knowledge_source` id.

### Removed
- The service `papaia-studio-lifecycle` (the restore action runs in the control plane) and the
  prompt `PAPAIA_BACKUP_DIR` (the core binds the journal itself).
- The network `papaia-studio-egress` and the `extra_hosts` entries: no service of the add-on has
  a route off the host. The gateway reaches Keycloak on its internal origin (`keycloak` attached,
  `PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN`), the builder MCP server the gateway on the app network
  (`PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN`).
- `PAPAIA_STUDIO_LITELLM_API_KEY`: the platform's main key of the model gateway is no longer asked
  for.
- Hand-written connections (S-03, V-10 step 7): `integration/papaia-studio/connectors.yaml`, the
  seed documents `integration/papaia-studio/seed/default/connectors/*.yaml`, the opt-in directory
  `integration/papaia-studio-optional/` and the placeholder `integration/papaia-studio-platform/`.
  Connections now come only from the core's platform catalog.
- The relay containers `papaia-studio-link-*` (socat), their Compose profiles and the variables
  `PAPAIA_STUDIO_*_NETWORK`, `PAPAIA_STUDIO_*_MCP_TARGET`, `PAPAIA_STUDIO_LINK_IMAGE` and
  `PAPAIA_STUDIO_FORWARDED_ALLOW_IPS`. Connectors call the MCP servers at their service names;
  `knowledge-map-mcp` is attached like `qdrant-mcp`.
- `collections` on the Paperless connector: it never restricted anything and is
  now refused. Use `document_classification` (commented example).

### Fixed
- The app host presents its client certificate `papaia-studio-app-host` to the control plane under
  the suite PKI (#22). It did not, so the control plane refused every kill-list poll (401) and the
  app host never became ready.
- The control plane's healthcheck verifies the suite PKI certificate against
  `papaia-studio-control-plane`, the name `pki.services` asks for, on the container's own listener
  (127.0.0.1:8080). It checked `localhost`, which the certificate does not name, so with the suite
  PKI the control plane never became healthy and the gateway, the app host and the builder MCP
  server never started.
- The add-on requires contract generation 20 (`addon_api: [20]`, `papaia_compat: ">=1.10.1"`):
  core 1.10.1 issues the audit client certificate of `papaia-studio` before the add-on starts;
  core 1.10.0 lacks it and refuses the add-on instead of running it without.
- The gateway delivers its audit rows to `papaia-audit`: the one-shot `papaia-studio-audit-init`
  copies the audit client certificate the core issues for `papaia-studio`
  (`$PAPAIA_CONFIG_DIR/infra/audit/clients/papaia-studio`) into the new volume
  `papaia-studio-audit-client` for the gateway before every start, the gateway reads it from
  `PAPAIA_STUDIO_AUDIT_CLIENT_DIR`, and the manifest attaches `papaia-audit`. Without the
  certificate Studio starts and the rows wait in the gateway's outbox. The volume is never
  backed up.
- `PAPAIA_STUDIO_PUBLIC_URL` takes its default from the core (`default_from_core: STUDIO_HOST`),
  the address the core gives the host `studio`: an install without questions no longer leaves it
  at `CHANGE_ME`. A value already set in the add-on `.env` stays.

### Upgrade notes
- Remove `PAPAIA_BACKUP_DIR` from the add-on `.env`. The control plane now runs as the account of
  the configuration directory; the first start hands it the volumes. Under the security profile
  `kritis` renew the certificates (`papaia-ctl certs renew`) so that the control plane's key
  belongs to that account. A journal `studio.jsonl` of an earlier test installation is no longer
  read: the journal is `papaia-studio.jsonl`, created by the core.
- Delete `PAPAIA_STUDIO_LITELLM_API_KEY` from the add-on `.env`; `papaia-ctl addon start` writes
  `PAPAIA_MODEL_KEY` (papaia with per-module model keys). Model aliases created by hand before
  (`default` -> `local-default`) stay; point apps at `papaia-chat`, or delete them.
- `PAPAIA_STUDIO_SSL_CERT_FILE` empty now means `/certs/local-ca.crt` (Keycloak's internal
  certificate).
- `auth_provider=external_oidc` is not supported by this release: the identity provider would be
  outside the platform.
- Remove `PAPAIA_STUDIO_PLATFORM_DIR` from the add-on environment. Connectors created earlier from
  the seed stay as they are; the platform entries appear under "Verwaltung › Anbindungen" and can be
  connected again with a proposal.
- Delete the two hand-made proxy hosts of the previous release in nginx-proxy-manager before
  starting; the core creates `studio` and `apps` itself. Set `PAPAIA_STUDIO_PUBLIC_URL` to the
  `studio` host (`papaia-ctl proxy list`).
- Remove `COMPOSE_PROFILES` and the link variables from the add-on `.env`. Connectors created from
  the earlier seed keep their `papaia-studio-link-*` URL; change it to the server's service name
  (`papaia-studio admin apply`).
- If `10.252.17.0/24` overlaps a network on the host, set `PAPAIA_STUDIO_NET_SUBNET` before the
  first start of this release.
- The gateway opens a second, internal listener on port 8081 (STS keys and probes only), and
  PostgreSQL starts with `config_file=/etc/papaia-studio/postgres/postgresql.conf`, which includes
  the existing configuration unchanged.
- Under `PAPAIA_SECURITY_PROFILE=kritis` set `PAPAIA_PKI_DIR`: a database URL without
  `verify-full` is now refused.
- On cores that do not manage the client, add the protocol mapper `person_id`
  (`oidc-usermodel-property-mapper`, property `id`) to `papaia-studio-gateway`. Without it the
  gateway falls back to the subject, as before.
- Token exchange needs the `aud-*` scopes of the confirmed pairings at `papaia-studio-gateway`
  (core realm sync). On cores without it, create `aud-mcp-paperless`, `aud-mcp-qdrant`,
  `aud-mcp-wiki` and `aud-mcp-knowledge-map` with one audience mapper each, add them as optional
  scopes and remove the old audience mappers from the client.
- Run the wiki MCP server with `OIDC_AUDIENCE=mcp-wiki`.
- Before upgrading, map every Studio realm role (`scopeMappings` in
  `integration/infra/keycloak/papaia-studio-realm-roles.json`) into the token scope of
  `papaia-studio-gateway` (README, Keycloak checklist item 3). With `fullScopeAllowed: false` the
  `roles` claim otherwise stays empty, and approvals, platform administration and the kill switch
  are refused for everyone. Check the mappings again after each `papaia-ctl realm sync`.
- If you pinned images with the `PAPAIA_STUDIO_*_IMAGE` variables, move them to
  the 0.2.0 tags; the one-shot `papaia-studio-migrate` service applies the
  schema migrations before the control plane starts.
- Replace the placeholder `token_endpoint` in `integration/papaia-studio/connectors.yaml`
  with `<OIDC_ISSUER>/protocol/openid-connect/token`.
- Existing installations keep their connectors (the seed never changes them);
  remove `collections` from your own copies, otherwise `admin apply` refuses them.
- On cores that do not apply client attributes from the template, set the
  back-channel logout URL of `papaia-studio-gateway` by hand (README, step 6).

## [0.1.0] - 2026-11-14

### Added
- First release: papaia Studio console, gateway, control plane, app host, builder
  MCP server and demo connector (0.1.0) with a dedicated PostgreSQL
  (16.14-alpine).
- Managed Keycloak client `papaia-studio-gateway` (Authorization Code + PKCE,
  device code, standard token exchange) and resource-server client
  `papaia-studio-builder`; audience mapper on the LibreChat client.
- LibreChat registration of the builder MCP server.
- Nginx Proxy Manager reference for the shell and user-content hosts.
- Catalog: papAIa Paperless and Qdrant MCP servers (`token_exchange`), demo
  connector, LiteLLM as local LLM backend, role mapping, LibreChat as builder
  client with class ceiling `internal`.

### Upgrade notes
- New installation: set `PAPAIA_STUDIO_PUBLIC_URL`, `PAPAIA_STUDIO_USERCONTENT_URL`
  (different registrable domains), the three base64 keys and
  `PAPAIA_STUDIO_LITELLM_API_KEY`; create the realm roles from
  `integration/infra/keycloak/papaia-studio-realm-roles.json`.
