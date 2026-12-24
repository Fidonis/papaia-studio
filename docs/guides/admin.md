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

papaia Studio has no user administration. Map IdP groups or claims to roles:

```yaml
apiVersion: papaia-studio/v1
kind: RoleMapping
spec:
  roles:
    platform_admin: { groups: [tooling-admins] }
    connector_admin: { groups: [tooling-connectors] }
    killswitch: { groups: [security-oncall] }
    iso_breakglass: { groups: [iso] }
    privacy_coordinator: { groups: [privacy-office] }
    helpdesk: { groups: [servicedesk-l1] }
    works_council_reader: { groups: [works-council] }
    dpo_reader: { groups: [dpo] }
    auditor: { groups: [internal-audit] }
  qualification:
    claim: ty_qual             # or group pattern
    group_pattern: "papaia-studio-q(?P<level>[0-4])"
```

Role names above are the defaults described in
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
  collections:                      # classes per tag set / collection
    - { selector: { tag: hr }, class: employee }
```

- Attach classes to functions (`tools`) and collections, not to the whole integration. Unknown
  means highest.
- `legacy_passthrough` is flagged red and forbidden for classes ≥ `personal`.
- Integrations must verify audience, `ty_app` and `ty_scope` (contract tests exist for the
  bundled demo integration).
- Functions used by dashboards should return `structuredContent` with an `outputSchema` (DAT-09).
- After an integration changes its version, review schema drift and re-pin.
- `data_owner` names who decides about the source's data: `person:<sub>` or `group:<name>`. The
  integration list shows "Not set" until one is named. Changing it needs a second administrator.
- `origin` records where the entry came from: `platform:<add-on>/<id>@<version>` for a source
  connected from the platform services catalogue (ADR-0070), `platform:core:<service>/<id>@<version>`
  for a service of the core itself, absent for one registered by hand.

### Integrations of the platform (ADR-0070)

**Administration → Integrations** lists what the papaia platform offers
(`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`). An offer grants nothing. **Enable** creates an
integration proposal (disabled, `pending_creation`); it applies only after a second administrator
*and* the named data owner approved it, two people other than the proposer. Pin the functions
afterwards as usual. A source that disappears from the catalogue is marked missing and every
integration made from it is refused with `source_missing` until it returns. The emergency stop level
`source` (`platform:<add-on>` or `platform:<add-on>/<id>`) stops everything connected from it.
German walkthrough: [de/verwaltung-quellen.md](de/verwaltung-quellen.md).

## Data views

```yaml
apiVersion: papaia-studio/v1
kind: View
metadata: { name: open-orders }
spec:
  connector: erp-sql
  query: |
    SELECT region, supplier, count(*) AS orders, sum(amount) AS total
    FROM purchasing.open_orders WHERE region = :region GROUP BY region, supplier
  params: { region: { type: text } }
  result_schema:
    - { name: region, type: text }
    - { name: supplier, type: text }
    - { name: orders, type: integer }
    - { name: total, type: decimal }
  class: internal
  data_owner: { groups: [purchasing-leads] }
  purpose: Purchasing overview
  min_group_size: null              # set (≥ 5) for personal / employee data
  recertify_months: 12
```

Views are read-only with fixed result schemas; apps cannot send their own SQL. For `employee` data
use aggregating queries and `min_group_size ≥ 5`.

## Model catalog

```yaml
apiVersion: papaia-studio/v1
kind: LlmBackend
metadata: { name: local-default }
spec:
  base_url: http://llm-proxy.internal/v1      # chat completions compatible
  models: { default: some-local-model }
  location: local                              # local | eu | third_country
  max_class: professional_secret
  training_use: none
  budgets: { per_app_month_eur: 50, warn_at: 0.8 }
```

The gateway routes each request to a backend whose `max_class` covers the highest class in the
request context; if none qualifies, the call is denied.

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
| Add a program, switch on, raise the data class | After a second administrator approved it (Policies → Pending changes) |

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
agreement version if applicable, and adjust policy files. Changes need a second administrator (four
eyes).

## What is new in release 0.2

| Task | Where | Guide |
|---|---|---|
| Approve new integrations, data sources and models (second person) | Data directory → pending entries | [catalog-changes.md](../operations/catalog-changes.md) |
| End someone's sessions and sign-ins at once | Users → user → "End all sessions and sign-ins" | [deprovisioning.md](../operations/deprovisioning.md) |
| Register MS SQL, file (DATEV), OData and Power BI sources | Data catalog → Sources | [data-views-mssql.md](../connectors/data-views-mssql.md), [datev-csv-pattern.md](datev-csv-pattern.md), [odata.md](../connectors/odata.md), [power-bi.md](../connectors/power-bi.md) |
| Choose who the source sees (platform or person) | Source → identity | [data-views-identity.md](../connectors/data-views-identity.md) |
| Mail and workflow targets | Data catalog → Outbound targets | [outbound-mail-and-workflows.md](outbound-mail-and-workflows.md) |
| Kiosk devices | Kiosk devices | [kiosk.md](kiosk.md) |
| Reviewer deputies and fallback | Reviews → capacity | [presets.md](../governance/presets.md) (`review_fallback`) |
| Mark an app audit-relevant | App → manage → "Review every change" | – |
| Works-council feed | Compliance → Works council | [works-council.md](../compliance/works-council.md) |
| Requests from "My data" | Privacy → requests marked "from the person" | [gdpr.md](../compliance/gdpr.md) |
| Rights proof before go-live | – | [rights-proof-acceptance.md](../operations/rights-proof-acceptance.md) |

## My area and data-subject requests

- **Mail reminder of the works council.** My area offers this group of settings only while
  the reminder is switched on for the installation. When you switch it off, the choices people made are
  kept and still appear in their data export.
- **Started workflows.** Studio remembers for 90 days which workflows a person started from apps, so
  that apps can show what became of a request. People see, export and delete this list in
  My area. Deleting it does not end a workflow in Flow. The deletion has a receipt and is applied again
  with the deletion journal after a restore.
- **Corrections** (Art. 16 GDPR) reach the privacy coordinators as a task; make sure at least two people
  hold this role, because nobody closes their own request.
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
