# papaia Studio add-on for papAIa

Runs [papaia Studio](https://github.com/Fidonis/papaia-studio) on a [papAIa](https://github.com/Fidonis/papaia)
stack: employees build, share and run small internal apps under central governance, and the apps
reach company data only through the papaia Studio gateway. The add-on reuses the stack's Keycloak for
sign-in, its model gateway for language models, and the MCP servers of
the platform (Paperless, Qdrant; optionally the wiki and the knowledge map) as connectors.

**Requires papaia >= 1.16.0** (`addon_api` 32: the core gives its model gateway the neutral name
`model-gateway`, accepts Studio's widgets, puts the roles into every exchanged token and joins the
gateway to Flow's network while Flow is there; it includes the audit client certificate of 20, see "Audit rows", and the backup items and the restore
action `erasure-replay` of 13 and 14). A core with an older contract generation refuses the install
with a message naming the missing generations. Data (`papaia-data`) and Flow (`papaia-flow`) are
optional neighbours: without them Studio runs and says so quietly where it matters; installed,
`upgrade` updates them first. See "Working with Flow, Data, Me and the workplace".

Install, upgrade, the way back after a failed migration and taking Studio out without losing
its data: [docs/operations/upgrades.md](../../docs/operations/upgrades.md).

The add-on directory follows the papaia-addons contract (manifest `papaia-app.yaml`,
`docker-compose.yml`, `.env.example`, `CHANGELOG.md`, `integration/`). In a catalog checkout it
lives under the directory name `papaia-studio`, which must equal `name` in the manifest.

---

## Services

| Service | Port | Description |
|---|---|---|
| `papaia-studio-console` | internal (studio host via the proxy) | Shell: catalog, app runner, builder, reviews, admin; passes the gateway's and the builder MCP server's paths on |
| `papaia-studio-gateway` | internal (through the console, `/gw`) | Sessions, token service, SDK RPC, policy, LLM routing |
| `papaia-studio-control-plane` | internal | Registry, reviews, governance trail, config-as-code |
| `papaia-studio-migrate` | one-shot | Database migration before the control plane starts |
| `papaia-studio-app-host` | internal (apps host via the proxy) | Immutable app bundles with strict headers |
| `papaia-studio-builder-mcp` | internal | Builder MCP server for LibreChat |
| `papaia-studio-demo-connector` | internal | Synthetic data for previews and training |
| `papaia-studio-postgres` | internal | Dedicated PostgreSQL 16 with least-privilege roles, runs as `70:70` only |
| `papaia-studio-audit-init` | one-shot, no network | Copies the core's audit client certificate of `papaia-studio` for the gateway before every start (see "Audit rows") |

## Components

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [papaia Studio gateway](https://github.com/Fidonis/papaia-studio) | `0.3.0` | primary | `PAPAIA_STUDIO_GATEWAY_IMAGE` |
| [papaia Studio control plane](https://github.com/Fidonis/papaia-studio) | `0.3.0` | primary | `PAPAIA_STUDIO_CONTROL_PLANE_IMAGE` |
| [papaia Studio console](https://github.com/Fidonis/papaia-studio) | `0.3.0` | primary | `PAPAIA_STUDIO_CONSOLE_IMAGE` |
| [papaia Studio app host](https://github.com/Fidonis/papaia-studio) | `0.3.0` | primary | `PAPAIA_STUDIO_APP_HOST_IMAGE` |
| [papaia Studio builder MCP server](https://github.com/Fidonis/papaia-studio) | `0.3.0` | sidecar | `PAPAIA_STUDIO_BUILDER_MCP_IMAGE` |
| [papaia Studio demo connector](https://github.com/Fidonis/papaia-studio) | `0.3.0` | sidecar | `PAPAIA_STUDIO_DEMO_CONNECTOR_IMAGE` |
| [papaia Studio PostgreSQL](https://github.com/Fidonis/papaia-studio) | `0.3.0` | sidecar | `PAPAIA_STUDIO_POSTGRES_IMAGE` |
<!-- components:end -->

## Networks

| Network | Internal | Members |
|---|---|---|
| `${PAPAIA_PROJECT:-papaia}-papaia-studio-net` (app network, subnet `PAPAIA_STUDIO_NET_SUBNET`) | yes | console, gateway, app-host, builder MCP; attached: nginx-proxy-manager, keycloak, librechat, model-gateway, qdrant-mcp, knowledge-map-mcp, papaia-audit, me-web; the workplace and Me by their confirmed pairings |
| `…-papaia-studio-backend` | yes | gateway, control plane, migration, PostgreSQL |
| `…-papaia-studio-killlist` | yes | app-host, control plane (kill list, ADR-0012) |
| `…-papaia-studio-connectors` | yes | gateway, demo connector |
| `${PAPAIA_PROJECT:-papaia}-papaia-studio-modules` | yes | gateway; other add-ons that join it to reach `studio.api` |
| `${PAPAIA_PROJECT:-papaia}-papaia-flow-modules` (Flow's) | yes | the gateway joins it while Flow is installed and running |

Every network is internal: no service of the add-on has a route off the host (STU-13). What
Studio needs of the platform the core attaches to the app network instead:

- **Keycloak.** The issuer stays the browser-facing `OIDC_ISSUER`; the gateway's discovery, token,
  key and exchange calls to the issuer's origin connect to Keycloak's internal origin
  (`PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN`, default `https://keycloak:8443`) with path and `Host`
  header unchanged. See "TLS trust".
- **Model gateway** (`model-gateway`), see "Language models".
- **Audit store** (`papaia-audit`): the gateway delivers its audit rows to
  `https://papaia-audit:8443/v1/ingest`, see "Audit rows".
- The builder MCP server calls the Studio URL on the gateway's internal origin
  (`PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN=http://papaia-studio-gateway:8080`), path and `Host`
  unchanged; it is on the app network only.

The gateway does not join Data's app network, which has a route off the host. Until Data offers an
internal network of its own, Data's figures and tasks stay unreachable for Studio.

The app-host reaches only the control plane's kill-list endpoint. With `auth_provider=external_oidc`
the identity provider is outside the platform and the gateway cannot reach it: that operating mode
is not supported by this add-on release.

No service publishes a port on the host. The gateway and the builder MCP server believe
`X-Forwarded-For` only from the app network's subnet (`PAPAIA_STUDIO_NET_SUBNET`, default
`10.252.17.0/24`), never from any peer. Every member of the app network is inside that subnet,
the attached core services included, so the client address the gateway uses for its sign-in
rate limits is only as trustworthy as those members.

The subnet is fixed per deployment: give every Studio deployment on the same Docker host
(`PAPAIA_PROJECT`) a subnet of its own, and pick one no other network on the host uses
(`docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' $(docker network ls -q)`).
Otherwise creating the app network fails at `addon start`.

### Working with Flow, Data, Me and the workplace

Studio needs no address and no setting for its neighbours (ADR-0091). It reads the platform catalog:
a Flow or Data that is installed and running is used within 30 seconds, one that is stopped or
removed is no longer used, both without a restart of Studio. Only two things are left to do.

1. **Confirm the pairings** below, once per neighbour, then run `papaia-ctl realm sync`.
2. **Start Studio again after installing Flow** (`papaia-ctl addon start papaia-studio`), so that the
   gateway joins Flow's network. The same is needed after everything that creates the networks anew, a `restore` or
   `stop --clean-up --addons` with `start`: core 1.15.0 starts Studio before Flow, and the gateway stays outside.
   Apps then keep entries as "saved, not handed over yet", and `doctor` of the add-on says that Flow does not answer.

Flow has to be 0.3 or later. Flow 0.1 answers other modules over TLS while the catalog lists it with
`http`; Studio and Me then both say that Flow is not reachable, and no setting changes that.

#### Pairings

| Client | Audience | Effect | What it opens |
|---|---|---|---|
| `papaia-me` | `papaia-studio` | read | Studio's tasks in the personal area |
| `flow-console` | `papaia-studio` | read | Studio's tasks in Flow, and the choice of an app for an approval step |
| `papaia-work` | `papaia-studio` | read | Nothing yet: for a later release of the workplace that reads task lists; leave it open until then |
| `flow-engine` | `papaia-studio` | write | A step of a workflow run that assigns an entry of an app or takes it back, as the person the run belongs to (ADR-0113); confirm it once Flow calls REST operations of the catalog |
| `papaia-me` | `papaia-studio-me` | read, write, delete | Studio's settings and data in the personal area |
| `papaia-work` | `papaia-studio-builder-mcp` | read and write | Studio's tools in the workplace, creating and changing drafts included, once an administrator approves the server "Studio-Builder" there; later the widgets "Meine Apps", "Zuletzt genutzte Apps" and "Offene Aufgaben in Studio" |
| `papaia-studio-gateway` | `flow` | read and write | Flow's tasks in Studio; apps start workflows and serve steps |

`papaia-ctl pairing list` shows the confirmed pairings; core 1.14.0 does not name the open ones of an add-on.
Confirm each one, then let the realm sync assign them:

```bash
papaia-ctl pairing approve --client=papaia-me --audience=papaia-studio --effects=r
papaia-ctl pairing approve --client=flow-console --audience=papaia-studio --effects=r
papaia-ctl pairing approve --client=flow-engine --audience=papaia-studio --effects=w
papaia-ctl pairing approve --client=papaia-me --audience=papaia-studio-me --effects=rwd
papaia-ctl pairing approve --client=papaia-work --audience=papaia-studio-builder-mcp --effects=rw
papaia-ctl pairing approve --client=papaia-studio-gateway --audience=flow --effects=rw
papaia-ctl realm sync
```

A pairing that writes needs a second person only while the platform setting `approvals.four_eyes` is on.
Without the pairing for `flow` Studio behaves as if Flow were not
installed; `doctor` names it. The other direction is the neighbour's: until its pairing is confirmed, Me
tells people with a Studio role that Studio is not reachable.

Each caller reaches the routes it needs and nothing else: the task routes, and for `flow-console` the
list of the person's apps with id, name and description; `flow-engine` reaches only the assignment of
an entry, with groups in its token. Everything else answers 403 and is recorded.
Flow reaches Studio from release 0.3.0 on, which joins `…-papaia-studio-modules`. An older Flow says
that Studio's apps cannot be fetched, and its task list says to everyone that Studio is not reachable,
with or without the pairing. Nothing in Studio can switch that line off.

An exchanged token of Me or the workplace names no groups. Studio then uses the groups of the person's
last sign-in in Studio; somebody who never opened Studio sees there only apps shared with everyone or
with them by name.

Under `PAPAIA_SECURITY_PROFILE=kritis` tokens of people travel over TLS only. The core lists Studio with
an `http` address, so Me leaves Studio's tasks out and says that Studio is not reachable. In the other
direction Studio uses Flow (`https` in this profile) and no module that is listed with `http`, which today
includes Data; `doctor` says "Adresse ohne TLS".

`papaia-ctl addon run papaia-studio doctor` prints one line each for Flow, Data and the task source:
reachable, off, not connected (with the reason) or refused.

`PAPAIA_STUDIO_FLOW_TASKS_ENABLED=false` in the add-on `.env` keeps a listed Flow unused. The add-on passes
no other setting about Flow or Data to the gateway; addresses come from the catalog.

#### Roles

The core's realm sync creates four roles of Studio. The gateway translates them into Studio's own
roles; assign people the names in the first column.

| Role | In Studio | For |
|---|---|---|
| `studio-member` | no administrative role | people who use apps |
| `studio-author` | no administrative role | people who build apps |
| `studio-reviewer` | `team_reviewer` | people who review their team's apps |
| `reviewer` | `team_reviewer` | older name of the same role, accepted in the papaia stack only, and only while it is mapped into the token scope (the realm sync takes it out); assign `studio-reviewer` instead |
| `studio-admin` | `platform_admin`, `connector_admin`, `inventory_admin` | people who set up Studio, connections and the app directory |
| `papaia-auditor` | `auditor` | people who read the audit; maps only when the role is in the gateway's token scope |

**Every platform administrator becomes a Studio administrator:** the core puts `studio-admin` into
`papaia-admin`. Administering Studio carries no duty: neither the emergency stop nor resolving a
pseudonym nor an approval as data protection officer, information security officer, works council or
data owner.

> **Warning: the duty roles are still a step by hand, and every realm sync undoes part of it.**
> `killswitch`, `iso`, `iso_breakglass`, `dpo`, `works_council`, `privacy_coordinator`, `data_owner`
> and the others in `integration/infra/keycloak/papaia-studio-realm-roles.json` are not in the suite's
> register yet. Create them, assign them (at least two holders of `killswitch`) and map them into the
> token scope of `papaia-studio-gateway` (Keycloak checklist, item 3). `papaia-ctl realm sync` takes
> this mapping out again, and so does every `papaia-ctl addon start`, which ends with a realm sync. Repeat it
> after each of them and check that a holder can open
> "Verwaltung › Notstopp". While the mapping is missing, nobody can trigger the emergency stop in
> Studio; the platform halt (`papaia-ctl halt set`) still works.
>
> The same holds for approvals: with the default preset `midsize`, an app that hands its entries to a workflow of
> papaia Flow needs `data_owner` **and** `iso`, held by two people. Without the two roles nobody finds the request in
> their list and the app cannot be released.

### Platform halt

The gateway mounts the core's `${PAPAIA_CONFIG_DIR}/state` folder read-only at `/run/papaia-halt`
(the folder, not `halt.json`, because the core replaces the file by a rename). While
`papaia-ctl halt set` holds, Studio refuses every write, send, delete, model call and flow start
(`STUDIO-HALT-002`), keeps reading possible and shows the fixed notice on every signed-in console surface (shell, app runner, Flow task, kiosk). A
missing folder counts as an active halt, so the core must create `state/` before `up`.

The folder also carries `write-lock.json`, which the core sets during `papaia-ctl upgrade`. While it is
active Studio refuses writes with `STUDIO-HALT-003` and says that the platform is being updated; reading,
signing in and model calls go on (ADR-0100). No further mount or variable is needed.

### Connections

Connections come only from the core's platform catalog (S-03). The core renders every add-on's
declaration into `${PAPAIA_CONFIG_DIR}/platform/services.json`; the add-on mounts that folder
read-only into the control plane at `/run/papaia/platform`, and the control plane reads it every
30 seconds. Every entry appears under "Verwaltung › Anbindungen" within 60 seconds, without a
restart and without a file per server; a removed add-on is marked "Nicht mehr vorhanden" and its
connectors refuse calls. An entry is an offer: "Verbinden" creates a connector proposal that an
administrator and the data owner approve (neither may be the proposer while four eyes are on), then its tools are pinned. The add-on ships no
connector documents and no relay containers. `qdrant-mcp` (core profile `rag`) and
`knowledge-map-mcp` (core profile `knowledge-map`) are attached to the app network
(`networks.attach`); the servers of other add-ons are reached on the path the platform provides.

---

## Connector conformance and versions

The papaia MCP servers (Paperless, Qdrant, wiki, knowledge map) are registered with
`token_exchange` and validate the **papaia Keycloak issuer**: the gateway exchanges the signed-in
person's session for a short-lived Keycloak token with the server's audience (Keycloak standard
token exchange, Keycloak 26.2 or later), and the server applies that person's own rights. Do not
reconfigure these servers to another issuer. Only connectors registered with `gateway_sts` (the
demo connector and third-party servers that implement
[conformance.md](../../docs/connectors/conformance.md)) accept the **papaia Studio gateway as token
issuer** (issuer `<PAPAIA_STUDIO_PUBLIC_URL>`, JWKS at
`<PAPAIA_STUDIO_PUBLIC_URL>/.well-known/jwks.json`) and check `aud`, `ty_app` and `ty_scope`. With
`token_exchange` the gateway enforces the app scope; servers that want to know which app called
them can verify the optional app context assertion
([context-assertion.md](../../docs/connectors/context-assertion.md)).

| MCP server | Version in papAIa add-on | `token_exchange` audience |
|---|---|---|
| paperless-mcp-rbac | 0.1.1 (`paperless`, `paperless-connect` 2.0.0) | `mcp-paperless` |
| qdrant-mcp-rbac | 0.3.0 (`qdrant`, `qdrant-connect` 2.0.0); also 0.4.x | `mcp-qdrant` |
| mediawiki-mcp-rbac (OIDC wiki MCP server) | 0.1.0 for reads; writes need per-person attribution (`WIKI_ATTRIBUTION=per_user_required`) | `mcp-wiki` |
| papaia knowledge map | 0.1.x | `mcp-knowledge-map` |

Each server appears as a connection once its add-on or core profile is in the platform catalog.
The MCP server of the papAIa `mediawiki` add-on itself (own OAuth flow against the wiki) accepts no
externally issued token and cannot be connected; use the OIDC wiki MCP server.

Tool names and data classes in the catalog are starting points: the control plane pins each
server's published tool schema per release, reports drift, and treats unknown tools as the
highest class.

## Voice input (off by default)

Apps can take spoken commands and dictation (ADR-0090). It works only after `PAPAIA_STUDIO_SPEECH_MODEL`
names an alias of the model catalog whose backend turns speech into text; `PAPAIA_STUDIO_SPEECH_MAX_BYTES`
(1 MiB) and `PAPAIA_STUDIO_SPEECH_TIMEOUT` (60 s) bound a recording. With an alias set, recordings of
people's voices go to that backend. Read [Setting up voice input](../../docs/guides/voice.md) first; it
also names what a reverse proxy has to allow.

## Reading documents (needs a model that reads images)

Apps can read photographed documents and PDFs into fields (ADR-0103). No model of the add-on's seed is
marked as able to do so. Read [Reading documents](../../docs/guides/documents.md) first, then:

1. **In the platform (operator, once).** Give a model that reads images the name `papaia-documents` in the model
   gateway and name the highest data class it may receive:

   ```yaml
   # $PAPAIA_CONFIG_DIR/overlay/ai/litellm/config.yaml
   model_list:
     - model_name: papaia-documents
       litellm_params:
         model: hosted_vllm/my-model-that-reads-images
         api_base: http://localai:8080/v1
         api_key: os.environ/LOCALAI_API_KEY
       model_info:
         papaia_max_class: personal   # without it: internal
   ```

   ```bash
   papaia-ctl start
   ```

   Studio's model key opens `papaia-chat`, `papaia-structured` and `papaia-documents` only: any other name of the
   platform is refused with `403 key_model_access_denied`, also when Studio's catalog holds it. The core ships no
   alias `papaia-documents`. Until the operator adds one, `papaia-ctl addon start` prints that this model need has
   no route in the gateway, and `papaia-ctl doctor` shows the same as a warning. Studio runs without it. After an update from a version that did not declare the
   name, `papaia-ctl addon start papaia-studio` replaces Studio's key once.
2. **In Studio (administrator).** "Verwaltung > Datenkatalog > Modelle > Modell hinzufügen": address, key and
   name are filled in. It is approved under "Regelwerk > Offene Änderungen", by a
   second person while four eyes are on.
3. **Test.** The button "Testen" shows the model a made-up picture and says in plain words what is missing.

If `papaia-chat` itself reads images, skip step 1 and enter `papaia-chat` as the model name in step 2. The class of
the route bounds what may be read either way: delivery notes with names need `personal` in both places.

Instead of the form in step 2, a platform administrator can send the entry as a document with the
[command line](../../docs/guides/developer.md#cli). Keep it in a folder of your own:

```yaml
# papaia-documents.yaml
apiVersion: papaia-studio/v1
kind: LlmModel
metadata: { name: papaia-documents }
spec:
  backends:
    - id: main
      base_url: http://model-gateway:4000/v1
      model: papaia-documents
      api_key_ref: env:PAPAIA_STUDIO_SECRET_LITELLM
      location: local
      max_class: internal
      images: true
```

```bash
papaia-studio login --server <PAPAIA_STUDIO_PUBLIC_URL>
papaia-studio admin apply -f papaia-documents.yaml --dry-run   # shows the plan, changes nothing
papaia-studio admin apply -f papaia-documents.yaml
```

The command answers `waiting for approval`: the new entry is off until a platform administrator or a data owner
approves it under "Regelwerk > Offene Änderungen", as in step 2. While four eyes are on, that is a person other than
the one who sent it. A later change of the entry waits for the same approval; switching it on or off does not.

Do not add the entry to `integration/papaia-studio/seed/`. The files the add-on ships stay unchanged, because an
upgrade brings a new folder.

## Data files

Data sources of `kind: file` (for example a DATEV CSV export,
[guide](../../docs/guides/datev-csv-pattern.md)) read from one folder of
the host, `PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR` in the add-on `.env`. The gateway mounts it read-only at
`/var/lib/papaia-studio/file-sources`; paths in data sources are relative to it, absolute paths and `..` are refused.

While the variable is empty, the folder is `addon-data/papaia-studio/file-sources` in the workspace of the core
(`PAPAIA_WORKSPACE_DIR` in `$PAPAIA_CONFIG_DIR/.env`, the folder that holds the `papaia` checkout). It lies outside the
add-on, because an upgrade brings a new folder. Create it before the first start:

```bash
sudo install -d -o "$(id -un)" -m 0755 <PAPAIA_WORKSPACE_DIR>/addon-data/papaia-studio/file-sources
papaia-ctl addon start papaia-studio
```

For another place set an absolute path in `$PAPAIA_CONFIG_DIR/addons/papaia-studio/.env`, for example
`PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR=/srv/studio-files`, and create that folder the same way.

- **These files are yours to back up and to delete.** `papaia-ctl backup` leaves them out, because Studio only reads
  them. `addon remove`, `addon uninstall` (with `--purge-data` as well) and `addon forget` do not touch the default folder:
  delete exports with personal data yourself when they are no longer needed.
- **A folder that does not exist** is created by Docker at the start, empty and owned by root. Studio runs with it, but
  only root can put files in. Create the folder yourself as above, or hand it over afterwards:
  `sudo chown "$(id -un)" <folder>`.
- **Rights.** The gateway reads as user 10001: the folder needs `0755` and the files `0644`, or a group or ACL that lets
  10001 read.
- **`PAPAIA_WORKSPACE_DIR` was never set.** `papaia-ctl setup` fills it in when the folder of the checkout is named
  `papaia`, and warns otherwise. Until then the core's placeholder `/srv/papaia/workspace` applies, also when the value
  is empty, and Docker creates the folder there. Docker Desktop on a Mac shares no `/srv` by default and refuses the
  start: set `PAPAIA_WORKSPACE_DIR` or the variable above.

## Language models

Studio calls language models only through the platform's model gateway, by alias, with a key of
its own (PLT-41, STU-13):

- The manifest declares its needs (`exposes[].models.needs`): `papaia-chat` (apps' `llm.chat`,
  at most `confidential` if the platform allows it), `papaia-structured` (the builder "from description", structured
  output, context up to `internal`) and `papaia-documents` (reading documents; optional, set up by the operator). `papaia-ctl addon start` makes Studio's key for exactly these
  aliases and writes it to the add-on `.env` as `PAPAIA_MODEL_KEY`; the gateway reads it as
  `PAPAIA_STUDIO_SECRET_LITELLM`. The platform's main key is never asked for.
- The catalog seed (`integration/papaia-studio/seed/default/llm-models/`) creates `papaia-chat` and `papaia-structured` at
  the first start, pointing at the gateway alias of the same name (`http://model-gateway:4000/v1`).
  `integration/papaia-studio/llm-catalog.yaml` is the same content for `papaia-studio admin apply`. Entries that exist
  already keep their address (see the changelog).
- Which model answers behind an alias is decided in the platform (`PAPAIA_DEFAULT_MODEL`, or the
  overlay of the model gateway); Studio is not reconfigured when it changes.
- The data class a route may receive comes from the platform catalog only (block `models` of
  `platform/services.json`, `max_class` per alias, `internal` unless the operator decides
  otherwise). The gateway reads it with the kit's reader (`PAPAIA_STUDIO_PLATFORM_CATALOG`, at
  most every 30 s) and bounds every backend: effective class = min(backend class, catalog class
  of the route the backend calls). Studio's own setting can only lower it, so the manifest's
  `confidential` for `papaia-chat` is what Studio could use, not what it gets; the seed claims
  `internal`. A lowered class applies within 30 s, without a restart.
- Fail closed: a missing or invalid catalog, a missing or empty `models` block, a route the
  block does not list, an entry without `max_class` or with a class that is not exactly a name
  of the scale closes the route. Every call to it is refused with `class_policy`, even with
  public data, and writes one `papaia.audit/1` row (`catalog_id` `studio.llm`, `object_ref`
  `model_alias`/`<alias>`, `data_class` the request class, `error_code`
  `class_policy.<catalog class>.<backend class>`, `none` for a closed route); never content.
  'Verwaltung > Datenkatalog > Modelle' shows an alias whose backend is above the catalog class as
  bounded by the platform, and a closed one as blocked. Studio's own backend class is read the
  same strict way: missing, unknown, empty or wrongly cased closes the alias, stand-alone too
  (`error_code` `class_policy.<catalog class>.unknown`).
- Every model request names its class in `x-papaia-data-class` (an app call: the class of what
  the app has read in it; the builder: `internal`). The model gateway refuses a request above
  the class of its route; Studio reads the refusal by its code (`x-papaia-error-code`):
  `class_exceeded` is answered to the app like Studio's own class refusal, `invalid_data_class`
  as invalid input, `route_class_unknown` as an unavailable model. Each writes one
  `papaia.audit/1` row with the code as `error_code`.
- An app whose reviewed manifest sets `company_memory: true` on its `llm` permission sends
  `x-papaia-memory: company`: the model gateway of a core with the memory adds the company's
  entries up to the class of the request. Studio neither sees nor stores them. The operator
  switches it off for all apps with `papaia-ctl settings set memory.modules_off papaia-studio`.
- Without a model behind `papaia-structured` the builder says "Kein Sprachmodell eingerichtet" and
  points to the administration; building with blocks and templates works as before. An answer
  that is no valid app is not saved ("Das hat nicht geklappt").

---

## Installation via papaia-ctl

```bash
# 1. Make the add-on available under the directory name `papaia-studio`
cp -r deploy/papaia-addon addons/papaia-studio

# 2. Install: seeds .env in the config bundle, registers in deployment.yaml, renders config.
#    The images are checked against the bill of materials of the core; see "Images and
#    certificates" below.
papaia-ctl addon install papaia-studio --path=addons/papaia-studio

# 3. Nothing to fill in. The install generated the passwords and the six keys
#    (`PAPAIA_STUDIO_*_COOKIE_SECRET`) in
#    $PAPAIA_CONFIG_DIR/addons/papaia-studio/.env. Keep that file with your backups:
#    without the keys stored data, pseudonyms and trail cannot be read again.
#    The Studio URL takes the core's
#    host `studio` (STUDIO_HOST) unless you enter another, also in an install
#    without questions. The model key is made by the core. Leave
#    PAPAIA_STUDIO_USERCONTENT_URL empty: the console takes the core's `apps`
#    host (INGRESS_APP_DOMAIN of the core, locally <env>.papaia-apps.localhost).
#    If set, it must be the `apps` URL that `papaia-ctl proxy list` prints.

# 4. Not as root? Hand the certificates over once, before the first start.
sudo papaia-ctl pki renew

# 5. Start
papaia-ctl addon start papaia-studio
```

### The six keys

The install generates six separate keys of 32 random bytes as `PAPAIA_STUDIO_<name>_COOKIE_SECRET`; papaia-ctl
makes that form only for this ending (ADR-0107). A key in `PAPAIA_STUDIO_<name>_KEY` wins over the generated one.

- **Your own keys:** set all six `PAPAIA_STUDIO_*_KEY` before the first start, each from `openssl rand -base64 32`.
- **Installations from before 0.3** keep their `PAPAIA_STUDIO_*_KEY`. The upgrade adds generated values that are not
  used. Never empty or change a key that is in use: it could not read what is stored. The control plane refuses
  to start with such a key and names it; for the two keys of the gateway people sign in again and the access log goes
  on under new pseudonyms ([When a key does not fit](https://github.com/Fidonis/papaia-studio/blob/main/docs/operations/backup-restore.md#when-a-key-does-not-fit)). A key that still says `CHANGE_ME` has never been used; empty it.
- **Backup:** core backups that include the configuration directory contain them; a restore needs the `.env` of the
  same installation.

### Images and certificates

- **Images.** The bill of materials of core 1.16.0 lists the images of Studio 0.3.0; the install needs no option.
  Where the bill of a core lists none of Studio's images, `addon install` stops, names them with their digests and
  installs nothing. Compare the digests with the release notes and repeat the command with
  `--accept-unlisted-images`: it accepts exactly these digests for Studio and writes an audit row; `addon start` and
  `start` need no option afterwards. `--insecure-images` is never needed: it checks neither digest nor signature.
- **Certificates.** The core issues certificates of the suite PKI. When `papaia-ctl` does not run as root, gateway,
  app host and database cannot read their keys until the files are handed over once. From core 1.15.0 on
  `sudo papaia-ctl pki renew` does that; until then `start` stops and names the command.
- **Core 1.14.0.** `pki renew` changes nothing there while the certificates are valid. Hand the three folders over by hand, then
  start again:

  ```bash
  cd "$PAPAIA_CONFIG_DIR/pki/papaia-studio"
  sudo chown -R 10001 papaia-studio-gateway papaia-studio-app-host
  sudo chown -R 70 papaia-studio-postgres
  sudo chmod 0711 papaia-studio-gateway papaia-studio-app-host papaia-studio-postgres
  ```

### Keycloak checklist

Persons and the roles `studio-*` are managed on the *Users* page of papaia-manager. Groups, the duty roles and
the token scope need Keycloak's own admin console, which the edge serves only in a window: set
`KEYCLOAK_CONSOLE_WINDOW_MAX_MINUTES` in the core's `.env`, then
`papaia-ctl keycloak-console open --minutes=30 --reason=...` (core README, "Keycloak admin console window"). A person
with `papaia-admin` can create groups and roles there; only the account `admin` of the realm `master` may change the
token scope of a client (item 3), everybody else gets 403.

1. Client `papaia-studio-gateway` is created automatically by cores with managed add-on clients
   (secret from `PAPAIA_STUDIO_OIDC_CLIENT_SECRET`, root URL from `PAPAIA_STUDIO_PUBLIC_URL`). On older
   cores, import `integration/infra/keycloak/papaia-studio-gateway.json`, set its root URL and copy
   the secret from `.env` into the client's credentials.
2. The builder MCP server signs chat clients in at the papaia Studio gateway, its OAuth
   authorization server, and authenticates there as confidential client
   `papaia-studio-builder-mcp` with `PAPAIA_STUDIO_BUILDER_CLIENT_SECRET`. The realm client of the
   same name is not shipped with the add-on: it is Studio's register client and the audience of
   the `exposes` entry `studio.builder`, so the core's realm sync creates and keeps it after its
   client table (confidential, PKCE S256, no token exchange, no `offline_access`, no service
   account, no redirect URI, so Keycloak signs nobody in with it). Chat clients sign in by device
   sign-in (RFC 8628). `papaia-studio-builder` works without a registration; other ids are registered in
   the console (*Administration › Settings › External programs*). LibreChat needs a browser
   authorization, which the gateway does not offer; its example registration
   [integration/papaia-studio/builder-clients.yaml](integration/papaia-studio/builder-clients.yaml) is
   switched off.
3. The realm sync creates `studio-member`, `studio-author`, `studio-reviewer` and `studio-admin`
   (see "Roles"). Create the duty roles from
   `integration/infra/keycloak/papaia-studio-realm-roles.json` and assign them; at least two holders
   each of `killswitch` and of `studio-admin` (or `platform_admin`). Then map every duty role into the token scope of `papaia-studio-gateway`, as listed under `scopeMappings` in the
   same file (Clients -> `papaia-studio-gateway` -> Client scopes ->
   `papaia-studio-gateway-dedicated` -> Scope -> Assign role). The client has
   `fullScopeAllowed: false`, so its `roles` mapper only emits roles in its token scope: without
   the mappings the `roles` claim is empty, and approvals, platform administration and the kill
   switch are refused for everyone.
4. Give users a `papaia-studio-q<level>` group (0 to 4) or the `ty_qual` attribute, which wins over the group
   and first needs an entry in the realm's user profile. Without either a person has level 1 and builds apps
   for themselves only; sharing with a team needs level 2. The groups need no setting. Make `ty_qual`,
   `ty_special_categories` and `ty_professional_secret` admin-editable only in the realm's user
   profile, otherwise users could raise their own qualification.
5. The mapper `groups` of the client sends full paths. A client created by an earlier release sends names:
   switch "Full group path" on in its mapper `groups`, otherwise an app shared with a subgroup stays invisible
   to its members.
6. The gateway reads the suite-wide `person_id` claim (CORE-P01): the Keycloak user id, put into
   tokens by the client template's property mapper `person_id` (property `id`) or by the core's
   `person-id` client scope. Never fill `person_id` from a user attribute; and never give the
   mapper to a client with a service account: the gateway refuses tokens that carry `person_id`
   and `client_id` together. On older cores, add the mapper to the client by hand.
7. Keycloak 26.2 or later is needed for standard token exchange (`token_exchange` connectors).
   The gateway exchanges through the platform kit: one audience per token (`audience=<a>`,
   `scope=aud-<a>`), only its own session tokens, never `offline_access`. The client template
   carries no audience mapper and `fullScopeAllowed: false` (hence the role scope of item 3); the
   `aud-*` scopes it may request
   (`aud-mcp-paperless`, `aud-mcp-qdrant`, `aud-mcp-wiki`, `aud-mcp-knowledge-map`) are assigned
   by the core's realm sync from the confirmed pairings. On cores without realm sync, create
   each scope with one audience mapper and add it to the client as an optional scope. The wiki
   server's audience is `mcp-wiki` (run it with `OIDC_AUDIENCE=mcp-wiki`; `wiki-mcp` is no
   longer accepted). Where the core's `papaia-ctl realm sync` manages the client, it sets the
   token scope to the four roles Studio declares under `exposes` and takes every other one out:
   map the duty roles of item 3 again after each sync.
8. Back-channel logout: the client template sets the back-channel logout URL
   `/gw/v1/auth/backchannel-logout` (resolved against the client's root URL) with
   "session required", so ending a Keycloak session ends the papaia Studio session and its
   grants (ADR-0036). A refused exchange (`identity_revoked`) ends the call with a sign-in
   request; cached exchanged tokens are reused for at most 60 seconds. On older cores that do not apply the template's attributes, set it in the
   client's settings to `<PAPAIA_STUDIO_PUBLIC_URL>/gw/v1/auth/backchannel-logout`.
9. Deprovisioning: the control plane serves SCIM 2.0 under `/scim/v2` with the bearer tokens
   in `PAPAIA_STUDIO_SCIM_TOKENS` (`tenant=token`); deactivating or deleting a person, or
   changing group memberships, revokes sessions and CLI or builder grants within one poll cycle
   (ADR-0036). The identity provider reaches it at `<PAPAIA_STUDIO_PUBLIC_URL>/scim/v2`: the
   reverse proxy sends that path to the gateway, which passes it to the control plane without
   adding any identity (the control plane checks the SCIM token; requests with a browser session
   are refused). Without SCIM, deprovisioning relies on back-channel logout and the grant refresh
   (`PAPAIA_STUDIO_GRANT_REFRESH_SECONDS`), which drops grants of deactivated people.

### Hosts and proxy

The manifest declares two web interfaces (`integration.nginx`, generation 12); the core names the
hosts and creates the proxy hosts, nothing is added by hand:

| Host key | Host | Upstream |
|---|---|---|
| `studio` | `studio.<domain>` | `papaia-studio-console:8080`, which passes `/gw/`, `/api/`, `/scim/v2/`, the gateway's `/.well-known/` documents to `papaia-studio-gateway:8080` and `/builder/mcp` to `papaia-studio-builder-mcp:8090` |
| `apps` | the core's second domain `INGRESS_APP_DOMAIN` (recommended; locally `<env>.papaia-apps.localhost`), otherwise `apps.<domain>` on cores that serve apps under the base domain | `papaia-studio-app-host:8080` |

A second domain only for apps keeps them on a site of their own, so the platform's cookies never
reach them. Without one, apps run under the base domain: sandbox, CSP, the checked bridge and the
review pipeline apply unchanged, but apps are separated from sign-in and administration less
strongly. In both modes the app host drops every incoming cookie and sets none, and the gateway
refuses writes whose `Origin` is the app host, a host below it or a sandboxed frame (`null`) and
counts them as the security event `app_origin_write`, as well as writes without `Origin` that the
browser marks `Sec-Fetch-Site: same-site`. Without a second domain every console page shows a
permanent notice with risk and remedy, and the action `doctor`
(`papaia-ctl addon run papaia-studio doctor`) reports `studio_app_domain` as `warn`, or `fail`
when a platform cookie carries a `Domain` that covers the app hosts
([docs/operations/app-domain.md](../../docs/operations/app-domain.md)). The console and the gateway read the core's
`INGRESS_APP_DOMAIN` from the root `.env` and use the same app origin; the console frames apps
exactly there; a different `PAPAIA_STUDIO_USERCONTENT_URL` stops it at start with the URL
to use. The app host never equals the Studio host or the base domain above it. With `external_proxy`,
`papaia-ctl proxy list` prints the forwards to set up. Do not add a Content-Security-Policy on the
apps host; the app-host sets it.

## Knowledge map

The manifest declares one knowledge source, `papaia-studio.apps`, for the papaia knowledge map:
which internal apps exist is answered live by the builder MCP server's `find_apps` tool, with the
asking person's own rights, never as one map entry per app. The declaration names no owners
(`personal_data: none`).

The `knowledge:` key belongs to contract generation 6, which every core serving generation 12
serves as well. Since generation 7 a source's `key_tools` must be operations of the module's own
`exposes:` (core 1.10.0 refuses the add-on otherwise), so the manifest declares the builder MCP
server as the entry `studio.builder`: kind `mcp`, address `papaia-studio-builder-mcp:8090/mcp`,
audience `papaia-studio-builder-mcp` (the registered resource server of the builder; persons sign
in at the Studio gateway, see the Keycloak checklist), identity `person`, every builder tool as an
operation of class `internal` at most, and the standard operations `describe_access` and
`check_access` (the apps the person owns, by address, with `read` and `write`; never `delete`).
Studio does not offer its own entry as a platform source (ADR-0044).

**Builder hints from the map.** With the core profile `knowledge-map`, the map's routing tools are
offered under "Verwaltung › Anbindungen" like every catalog entry. Setting
`PAPAIA_STUDIO_KNOWLEDGE_MAP_URL` to the map server's REST base additionally shows builders where
data for their purpose lives. If the map server restricts token clients with `OIDC_ALLOWED_AZP`,
the list must contain `papaia-studio-gateway`.

## LibreChat

**LibreChat cannot connect to the builder server yet.** It signs people in through a browser
authorization, and the gateway offers the device sign-in only (ADR-0099). The LibreChat fragment
`librechat.yaml` under `integration/` (merged into the core's LibreChat configuration by path) holds the
entry of the builder MCP server with per-user OAuth sign-in (`requiresOAuth`). To prepare it, replace the placeholder host
with your `PAPAIA_STUDIO_PUBLIC_URL` host in the customer overlay, in `url` and `allowedDomains`; the
URL must be `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp`, because the token audience is checked against
it.

## TLS trust

The gateway reaches Keycloak on its internal origin `https://keycloak:8443`, whose certificate the
core's local CA signs. `PAPAIA_STUDIO_SSL_CERT_FILE` empty therefore means `/certs/local-ca.crt`
(the core's certificate directory, mounted read-only); set another file only for another internal
CA. With `auth_provider=external_oidc`, papaia-ctl clears it (`local_ca_env`). The builder MCP
server speaks plain HTTP to the gateway on the internal app network and needs no CA.

## Internal TLS (suite PKI)

The add-on does not issue certificates. With `PAPAIA_PKI_DIR` set (core `.env`, or this add-on's
`.env`) it reads them from the suite PKI ([contract](../../docs/contracts/platform-pki.md),
ADR-0073), one read-only directory per service under `<PAPAIA_PKI_DIR>/papaia-studio/`, as
requested in the `pki:` block of `papaia-app.yaml`:

| Link | Without `PAPAIA_PKI_DIR` | With it |
|---|---|---|
| gateway, app-host → control plane | HTTP, shared secrets | TLS 1.3, client certificates (CN `papaia-studio-gateway` / `papaia-studio-app-host`, auth mode `mtls`) |
| control plane → gateway STS keys | HTTP on the internal listener `:8081` | TLS 1.3 on `:8081` |
| gateway, control plane → PostgreSQL | plain | TLS 1.3 only (`hostssl`), `verify-full` against the CA bundle |

The switch is the variable alone; nothing else changes in `.env`. Under `PAPAIA_SECURITY_PROFILE=kritis`
the add-on starts only with it. The certificates are read at start: after a renewal the PKI restarts
the add-on (or run `papaia-ctl addon stop papaia-studio` and `papaia-ctl addon start papaia-studio`). The proxy hop from
nginx-proxy-manager to the console and app-host, and from the console to the gateway and the
builder MCP server, stays inside the internal app network and
is not covered here. For a local test set, `scripts/dev-pki.sh` in the repository issues a throwaway
PKI (development only).

## Audit rows

The gateway writes one `papaia.audit/1` row per write, send, delete and refused connection call
into its outbox (`gateway.audit_outbox`, ADR-0081) and delivers the outbox to the core's
`papaia-audit` over mutual TLS. `papaia-audit` takes only certificates of its own ingest CA,
never one of the suite PKI, and stores a row only when its writer names the source of the
certificate: every row names `papaia-studio/gateway`.

- **Certificate.** The core writes `client.crt`, `client.key` (mode 0600) and `ca.crt` (its
  ingest CA) for the source `papaia-studio` to `$PAPAIA_CONFIG_DIR/infra/audit/clients/papaia-studio`,
  owned by root or by the account of the configuration directory, whichever ran `papaia-ctl`.
  Before every start the one-shot `papaia-studio-audit-init` copies the three files into the
  volume `papaia-studio-audit-client` for the gateway's account (10001): all three or none, never
  through a link, staged and renamed into place, the folder 0700 and the key 0600. It mounts that
  one folder read-only (never the folders of the other sources; Compose creates it when it is
  missing), runs as root with `CHOWN` and `DAC_OVERRIDE` only and without network, and always
  exits 0.
- **Delivery.** The gateway reads the copy from `PAPAIA_STUDIO_AUDIT_CLIENT_DIR`
  (`/run/papaia-studio/audit/client`) and sends to `PAPAIA_STUDIO_AUDIT_INGEST_URL`
  (`https://papaia-audit:8443/v1/ingest`, the default with the folder; the core attaches
  `papaia-audit` to the app network). It checks the server against `ca.crt` of the folder and
  reads the files again whenever one of them changes.
- **Without the certificate.** Missing or unusable files never stop the gateway: the rows wait,
  complete, in the outbox, the gateway's log names the missing files at its start, and the kit's
  log names `audit_client_missing` or `audit_client_unusable` at every attempt. A certificate the
  core issues or replaces (`papaia-ctl audit cert papaia-studio`) is taken at the next
  `papaia-ctl addon start papaia-studio`.

## Backup and restore

`papaia-ctl backup` and `papaia-ctl restore` of the core cover Studio; no extra step is needed.
Only the files in the drop folder are yours to back up ([Data files](#data-files)).
The manifest declares what goes into a backup (`volumes:`, contract generation 13):

| Volume | Backup | Holds |
|---|---|---|
| `papaia-studio-pgdata` | yes | database: apps, versions, reviews, trail, app data |
| `papaia-studio-bundles` | yes | release bundles |
| `papaia-studio-git` | yes | internal version history of every app |
| `papaia-studio-sts-keys` | yes | signing keys of the gateway STS (the backup is encrypted) |
| `papaia-erasure` | no | local copy of the erasure journal |
| `papaia-studio-erasure-key` | no | copy of the installation key `erasure-hmac` (the backup holds it in the config directory) |
| `papaia-studio-audit-client` | no | the gateway's copy of the audit client certificate (copied anew from the core's folder at every start) |

### Erasure journal

Each deletion of an app (owners delete an archived app with `POST /api/v1/apps/{id}:erase`) and
each row erased on a data subject request writes one line to
`$PAPAIA_BACKUP_DIR/erasure-journal/papaia-studio.jsonl` before it commits: the reference of the object
(`app:<tenant>:<id>`, `row:<tenant>:<app>:<table>:<id>`), the HMAC of the person under the
installation key `erasure-hmac`, time and a reason code, never content. Once an app's deletion
has committed, its version history (`papaia-studio-git`) and every bundle of it that no other app
uses (`papaia-studio-bundles`) are removed as well, so later backups hold none of it; replaying
the line after a restore removes the copies the backup brought back. A data subject request
erases rows of the app data, which live in the database only.

The add-on mounts nothing of the backup target (contract generation 14, ADR-0087): with its
`lifecycle` profile the core creates `erasure-journal/papaia-studio.jsonl` (mode 0600, owned by
the account of the configuration directory) and binds that one file into the writer services at
`/var/lib/papaia-backup/erasure-journal/`: the control plane, which writes every line and is the
service of the restore action `erasure-replay`, and the gateway behind the personal area, which
never opens it. The control plane therefore runs as that account (`UID` and `GID` of the core's
`.env`); the one-shot `papaia-studio-erasure-key` copies the key
`$PAPAIA_CONFIG_DIR/security/erasure-hmac` for it and hands it the control plane's volumes, the
bundle folder staying readable for the app-host. Without the key the project does not start;
without the journal at the target (profile `lifecycle` off) deletions go to the local copy with
a provisional sequence number and the control plane's health reports the target as unreachable.

### Restore

`papaia-ctl restore` and `rollback` run the reserved action `erasure-replay` (contract generation
14) with the database up and before any Studio service starts. It migrates the restored database
and applies every journal line after the last one the database knows, so an app or a row deleted
after the restore point stays deleted. A journal that cannot be read in full keeps Studio down;
the core runs the action again on the next start. The governance trail records
"Löschungen nach Wiederherstellung erneut angewendet" per tenant.

Without the core profile `lifecycle` there is no journal at the target. Core 1.14.0 then runs the
action with `PAPAIA_ERASURE_TARGET=none`, because the control plane carries the label
`de.fidonis.erasure.local-copy: "1"`: Studio applies its local copy and reports it as `complete`,
`behind` or `missing`; the last two start Studio with a warning of the core
([backup-restore.md](../../docs/operations/backup-restore.md)). An older core refuses the step as
before.

If a database comes back without `restore` (a VM or volume backup played back), the control
plane compares it with the journal at start, answers every request with 503 and runs no job until
the core start gate replays the journal over `POST /internal/lifecycle` (mTLS, caller
`papaia-lifecycle`). See [docs/operations/backup-restore.md](../../docs/operations/backup-restore.md).

## Validation

```bash
deploy/scripts/validate.sh addon
```

checks the Compose file, YAML and JSON, and runs the papaia-addons contract checker
(`tools/components.py check`) against a copy named `papaia-studio` when a papaia-addons checkout is
given in `PAPAIA_ADDONS_DIR`.

## Licence

MIT. Copyright Fidonis GmbH and contributors.
