# Administrator guide

For platform administrators. Installation and operation are in [operations/](../operations/);
this guide covers the governance configuration. Everything here is config-as-code and can be
applied with `papaia-studio admin apply`.

The administration area of the console covers the same tasks interactively; screenshots of every
page are in [docs/screenshots/en/](../screenshots/en/) (`admin-*`).

![Administration overview](../screenshots/en/admin-overview-light-desktop.png)

![Access simulation](../screenshots/en/admin-access-light-desktop.png)

> The YAML examples below illustrate the content of each configuration kind. The validated schemas
> are defined in `packages/core` and the control plane; where field names differ, the schema wins.

## Role mapping

papaia Studio has no user administration. It reads the roles from a claim of the sign-in token
(`PAPAIA_STUDIO_CLAIM_ROLES`, default `roles`) and the groups from another
(`PAPAIA_STUDIO_CLAIM_GROUPS`). Create these roles at your identity provider and assign them to groups there:

| Role | For example given to |
|---|---|
| `platform_admin`, `connector_admin` | administrators of the platform and of integrations |
| `killswitch` | the on-call team for security |
| `iso_breakglass` | the information security officer |
| `privacy_coordinator`, `dpo`, `dpo_reader` | the data protection office |
| `works_council`, `works_council_reader` | the works council |
| `team_reviewer`, `data_owner`, `iso` | the people who approve apps |
| `helpdesk`, `auditor` | support, internal revision |

The qualification level comes from the claim `ty_qual` or from a group
(`PAPAIA_STUDIO_CLAIM_QUALIFICATION`, for example `group:^papaia-studio-q(\d)$`). In the papaia stack the roles
`studio-reviewer`, `studio-admin` and `papaia-auditor` are translated
([ADR-0091](../adr/0091-suite-connections-and-roles-from-the-catalog.md)).

The page **Administration → Role mapping** (`/admin/role-mapping`) shows the running mapping read-only:
the claim names, where the qualification level comes from, the platform role names the gateway translates,
the group mappings and how many active accounts hold each role. Changes are made at the identity provider
or in the manager.

`iso` and `dpo` decide on apps in a review; they do not read the audit log, the inventory or the
emergency stops. Give the officers `dpo_reader` (data protection) or `auditor` as well when they
should read those, and `iso_breakglass` to the information security officer who resolves pseudonyms.

The roles are described in
[security-model.md](../security/security-model.md#7-administrative-roles). Keep at least two
`platform_admin` and two `killswitch` holders. Do not combine `iso_breakglass` with
`platform_admin` in co-determined organisations.

## Integrations

An integration is registered as a resource of kind `Connector`:

```yaml
apiVersion: papaia-studio/v1
kind: Connector
metadata: { name: paperless }
spec:
  url: https://paperless-mcp.internal/mcp
  transport: streamable_http
  auth_mode: gateway_sts            # gateway_sts | token_exchange | service_view | legacy_passthrough
  audience: paperless
  processor_agreement: true
  location: local
  tools:
    - { name: search_documents, access: read, class: internal }
    - { name: get_document, access: read, class: confidential }
```

- Attach classes to functions (`tools`), not to the whole integration. Unknown means highest. Classes of
  single documents come from their labels (`document_classification`,
  [example](../../deploy/config-examples/connectors.yaml)).
- `legacy_passthrough` is flagged red and forbidden for classes ≥ `personal`.
- Integrations must verify audience, `ty_app` and `ty_scope` (contract tests exist for the
  bundled demo integration).
- Functions used by dashboards should return `structuredContent` with an `outputSchema` (DAT-09).
- After an integration changes its version, review schema drift and re-pin.
- `data_owner` names who decides about the source's data: `person:<sub>` or `group:<name>`. The
  integration list shows "Not set" until one is named. Changing it needs an approval.
- `origin` records where the entry came from: `platform:<add-on>/<id>@<version>` for a source
  connected from the platform services catalogue (ADR-0070), `platform:core:<service>/<id>@<version>`
  for a service of the core itself, absent for one registered by hand.

### Integrations of the platform (ADR-0070)

**Administration → Integrations** lists what the papaia platform offers
(`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`). An offer grants nothing. **Enable** creates an
integration proposal (disabled, `pending_creation`); it applies only after an administrator
*and* the named data owner approved it: two people other than the proposer while four eyes are on. Pin the functions
afterwards as usual. A source that disappears from the catalogue is marked missing and every
integration made from it is refused with `source_missing` until it returns. The emergency stop level
`source` (`platform:<add-on>` or `platform:<add-on>/<id>`) stops everything connected from it.
German walkthrough: [de/verwaltung-quellen.md](de/verwaltung-quellen.md).

## Data views

```yaml
apiVersion: papaia-studio/v1
kind: DataSource
metadata: { name: erp }
spec: { kind: postgres, dsn_ref: "env:PAPAIA_STUDIO_SECRET_ERP_DSN" }
---
apiVersion: papaia-studio/v1
kind: View
metadata: { name: open-orders }
spec:
  source: erp
  query: |
    SELECT region, supplier, count(*) AS orders, sum(amount) AS total
    FROM purchasing.open_orders WHERE region = :region GROUP BY region, supplier
  params: { region: { type: string, required: true } }
  columns: [region, supplier, orders, total]
  data_class: internal
  owner: <subject id of the data owner>
  purpose: Purchasing overview
  # For employee data also: aggregating: true, k_min: 5, k_column: <column with the number of people>
```

Views are read-only with fixed columns; apps cannot send their own SQL. For `employee` data
use aggregating queries and `k_min ≥ 5`.

## Model catalog

**Administration → Data catalog → Language models** adds, changes, switches off and tests models. Switching off and on applies at
once and withdraws a change that still waits; everything else needs an approval, by a second administrator while four eyes are on (Policies → Pending changes).
The form asks where the gateway finds the key, never for the key. **Test** works for models in force and says in one
sentence what is wrong ([ADR-0110](../adr/0110-models-set-up-and-tested-in-the-console.md)). An entry with several
addresses is created as a document and can then be changed in the console. The same as a document:

```yaml
apiVersion: papaia-studio/v1
kind: LlmBackend
metadata: { name: local-default }
spec:
  base_url: http://llm-proxy.internal/v1      # chat completions compatible
  models: { default: some-local-model }
  location: local                              # local | eu | third_country
  max_class: professional_secret
  api_key_ref: env:PAPAIA_STUDIO_SECRET_LLM_LOCAL
  # images: true                               # the model reads pictures: apps may send it documents
```

The gateway routes each request to a backend whose `max_class` covers the highest class in the
request context; if none qualifies, the call is denied.

## Storage budgets

**Administration → Settings → Quotas** lists, besides the monthly model budgets, how much each app
keeps: **Stored entries** and **Photos and files**, against the limit that applies
([ADR-0118](../adr/0118-storage-budgets-per-app.md)). Every app gets 1,000,000 entries and 1 GB of
photos and files unless you set another default (**Every app (default)**) or a limit for one app.
**Reset to default** removes an app's own limit. A full app takes no new entries or files; people
see that the app has reached its storage, and nothing is half saved. Lowering a limit deletes
nothing. The numbers follow within a minute of a change; the limits apply within a minute.

## Reading documents

Apps can have a model read photographed documents and PDFs. Off until a backend is marked
`images: true` in the model catalog. **From then on the pages go to that backend, with everything on
them.** Settings, checklist and measuring a model: [documents.md](documents.md).

## Voice input

Off until the gateway setting `PAPAIA_STUDIO_SPEECH_MODEL` names an alias of the model catalog that
turns speech into text. **From then on recordings of people's voices are sent to that backend.**
Settings, checklist and causes of errors: [voice.md](voice.md).

## Screens in halls and offices

Apps marked as display apps only show data; the address `/a/<short name>?view=display` hides the console.
Decide which account signs in there: everyone in front of the screen sees what that person may see.
See [display.md](display.md).

## Builder clients

**Administration → Settings → External programs** lists the programs outside papaia Studio that may build
apps through the builder MCP server, each with a switch and a highest data class (`public` or
`internal`, never more, see [ADR-0008](../adr/0008-builder-clients-data-ceiling.md)).

| Change | Applies |
|---|---|
| Switch off, lower the data class, rename | At once, also to running connections |
| Add a program, switch on, raise the data class | After an approval, by a second administrator while four eyes are on (Policies → Pending changes) |

A change that applies at once withdraws one that still waits for the same program. The built-in client
`papaia-studio-builder` works without a registration and can be switched off here as well. The switch for all
programs is `builder_clients_enabled` in the preset
([presets.md](../governance/presets.md#what-builder_clients_enabled-covers)). Which programs work and how
people sign in: [builder-chat-clients.md](builder-chat-clients.md).

## Organisation profile, presets and policies

Start with the **organisation profile** (Administration → Settings → Organisation profile): small,
professional practice, mid-sized (with or without works council) or large. It selects a preset and
hides administration areas small organisations do not need ([size-profiles.md](../governance/size-profiles.md)).
For finer changes, edit the preset ([presets.md](../governance/presets.md)), record the framework
agreement version if applicable, and adjust policy files. Changes need an approval, by a second
administrator while the platform's four-eyes setting is on ([four-eyes.md](../governance/four-eyes.md)).

## Clearances

Administration → Clearances. A clearance says up to which data class members of identity-provider
groups may see data, whatever an app asks for ([ADR-0020](../adr/0020-information-flow-labels.md)).
For scripts it is the document `PUT /api/v1/config/clearances/{name}` with
`{"spec": {"groups": ["hr-team"], "max_class": "employee"}}`; `papaia-studio admin apply` has no kind
for it yet.

- Without any clearance the gateway derives it from the catalog: whoever may use a data source also
  sees data of its class. With at least one, everybody else has the baseline
  (`PAPAIA_STUDIO_IFC_BASELINE_CLEARANCE`, default `internal`) and each clearance of one of their
  groups raises it.
- Adding, changing and removing a clearance takes effect only after an approval, by a second
  administrator while the platform's four-eyes setting is on. The page lists what waits and lets
  another administrator approve or reject it; Policies → Pending changes shows the same changes.
- Removing the last clearance switches back to clearances derived from the catalog, which can let
  more people see more. The API call is `DELETE /api/v1/config/clearances/{name}`; it only
  proposes the removal.

## App catalogs

Administration → App catalogs. People take ready-made apps over from catalogs as private drafts
([ADR-0116](../adr/0116-app-catalogs-pinned-bundles-taken-over-as-drafts.md)). The catalog "Fidonis
Mikro-Apps" ships with Studio, is trusted through the image and is always available. Further catalogs
are signed by their publisher ([ADR-0119](../adr/0119-signed-remote-app-catalogs-fetched-by-the-gateway.md)).
They are documents of the collection `app-catalogs`: `PUT /api/v1/config/app-catalogs/{name}` with

```json
{"spec": {"url": "https://apps.example.com/index.json", "title": "Example apps",
          "publisher": "Example GmbH", "keys": [{"public_key": "<base64>", "not_after": "2027-12-31"}]}}
```

- `publisher` and one to eight Ed25519 `keys` are required; take them from the publisher through a
  second channel and compare the key id. `url` is optional (`https`, an `index.json`, no credentials);
  without it the catalog is filled by import only. `license_key_ref` (`env:PAPAIA_STUDIO_SECRET_*` or
  `file:`) names a licence key the gateway sends as bearer token to that address only.
  `private_network: true` allows an address in the internal network.
- Adding, changing and removing a source, and so every key change, takes effect only after an
  approval, by a second administrator while the four-eyes setting is on; removal is
  `DELETE /api/v1/config/app-catalogs/{name}` and only proposes it. Apps already taken over stay.
- The gateway fetches each source every 6 hours (after a failure every 30 minutes), "Jetzt abrufen"
  (`POST /api/v1/app-catalog/sources/{name}:refresh`) at its next run. People see a catalog only after
  its signature verified with one of the keys and every bundle matches its hash. A failed fetch keeps
  the last verified copy and shows the problem; an older index than the one in force is refused.
- Without a route to the address, "Katalogdatei einspielen" takes the publisher's catalog file
  (`POST /api/v1/app-catalog/sources/{name}:import`, multipart `file`, recent sign-in required).
  It runs the same checks; the file brings no trust of its own.
- Removing or expiring a key withdraws every copy signed with it at once.
- Nothing of a catalog runs before the checks: a bundle must match the SHA-256 its index pins,
  stay within the upload limits (10 MiB compressed, 25 MiB unpacked, 500 files) and ask for no more
  than its card shows. It then becomes a private draft through the normal upload, and the review
  decides as for every app. The trail events `app_catalog.updated` (catalog, serial, key, channel)
  and `draft.imported` (catalog, app, version, hash) record both steps.

Publishers find the steps in [Publishing an app catalog](app-catalogs.md) ([Deutsch](de/app-kataloge.md)).

## Approval rules

Administration → Approvals. Who approves a version comes from the organisation profile until you say otherwise
([ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md)). For apps of a team you choose "no approval",
"live first, check within N days" or "before use"; for personal or confidential data, sending and writing into other
systems "live first" or "before use". Harmless apps never need an approval, and specially protected data always needs
the data owner and data protection. Name people, groups or roles: any one of them decides, so a stand-in is a second name.
Further rules add people for a connection, a data source, a target or a team.

- The rules count from the next version. Running versions keep running; those below the rules are listed. A version that
  was accepted but does not run yet, or comes back by a rollback, is checked against today's rules: if they ask for more
  than it has, a review opens and the running version stays.
- After a rejection every new version is reviewed before use until one is approved, whatever the rule says.
- Who approves a share follows from the audience it reaches. A group nobody of which has signed in yet counts as large.
- Uploaded files are approved even where the rule says "no approval".
- When a group was deleted or a person left, versions wait and you get a task. Change the rule, then choose
  **Reassign** on the review.
- "Simple" and "Balanced" fill in the form. Before saving, a summary says what changes, from the next version on.
- "Nobody of this group has signed in yet" means that Studio does not know its members. They are known after their
  first sign-in.
- As configuration as code: `kind: ApprovalRules`; `papaia-studio admin apply` only proposes, you confirm on the page.
- Fields and calls for scripts: [approval-rules.md](../architecture/approval-rules.md).

## What is new in release 0.2

| Task | Where | Guide |
|---|---|---|
| Approve new integrations, data sources and models (second person while four eyes are on) | Data directory → pending entries | [catalog-changes.md](../operations/catalog-changes.md) |
| End someone's sessions and sign-ins at once | Administration > Overview, card "End a person's access" | [deprovisioning.md](../operations/deprovisioning.md#end-access-at-once) |
| Register MS SQL, file (DATEV), OData and Power BI sources | Data catalog → Sources | [data-views-mssql.md](../connectors/data-views-mssql.md), [datev-csv-pattern.md](datev-csv-pattern.md), [odata.md](../connectors/odata.md), [power-bi.md](../connectors/power-bi.md) |
| Choose who the source sees (platform or person) | Source → identity | [data-views-identity.md](../connectors/data-views-identity.md) |
| Mail and workflow targets | Data catalog → Outbound targets | [outbound-mail-and-workflows.md](outbound-mail-and-workflows.md) |
| Kiosk devices | Kiosk devices | [kiosk.md](kiosk.md) |
| Reviewer deputies and fallback | Reviews → capacity | [presets.md](../governance/presets.md) (`review_fallback`) |
| Mark an app audit-relevant | App → manage → "Review every change" | – |
| Works-council feed | Review → Works council (menu) | [works-council.md](../compliance/works-council.md) |
| Requests from "My data" | Review → Data protection (menu): requests with the name of the person who asked | [gdpr.md](../compliance/gdpr.md) |
| Rights proof before go-live | – | [rights-proof-acceptance.md](../operations/rights-proof-acceptance.md) |

## My area and data-subject requests

- **Mail reminder of the works council.** My area offers this group of settings only while
  the reminder is switched on for the installation. When you switch it off, the choices people made are
  kept and still appear in their data export.
- **Started workflows.** Studio remembers for 90 days which workflows a person started from apps, so
  that apps can show what became of a request. People see, export and delete this list in
  My area. Deleting it does not end a workflow in Flow. The deletion has a receipt and is applied again
  with the deletion journal after a restore.
- **Corrections** (Art. 16 GDPR) reach the privacy coordinators as a task; while four eyes
  are on, make sure at least two people hold this role, because nobody then closes their own request.
- **Requests to enable a workflow for apps** appear in the task list of platform administrators and open
  the target administration of the data catalog. Integration administrators see them there. A declined
  request tells the person why; one nobody answers ends after 90 days.

## Inventory and legacy applications

Import existing applications into the legacy register (CSV import or API) with owner, location, class
and target date. Start an amnesty campaign: reporting is sanction-free. Exports in CSV/JSON feed
your CMDB.

## Routine tasks

| Frequency | Task |
|---|---|
| Daily | Check SIEM for kill, break-glass and deny-burst events; trail anchor present |
| Weekly | Review queue SLA, reviewer capacity, unconfirmed kills |
| Monthly | Integration drift, model budgets, handover tasks overdue |
| Quarterly | Restore test, role mapping review, recertification coverage |
| Yearly | TOMs and framework agreement review, preset review |
