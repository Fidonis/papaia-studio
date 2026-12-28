---
status: accepted
date: 2026-11-30
decision-makers: platform product owner (Marko Boehm), papaia Studio maintainers
consulted: ADR-0034 (app context assertion), ADR-0035 (four eyes for new endpoints), ADR-0044 (knowledge map), papaia core add-on contract (ADDON_API generation 6)
informed: papaia core, papaia-addons, papaia-flow and papaia-assist maintainers
---

# Every papaia connection is a studio source

## Context and problem statement

papaia add-ons and core profiles offer services to other modules: documents (Paperless), vector
search (the `rag` profile and the Qdrant add-on), the wiki, the knowledge map, Flow, Data and the
LLM gateway. Studio can use most of them through `token_exchange` connectors, but everything is
wired by hand: link relays, Compose profiles, audience mappers and seed documents. Nothing says
machine-readably what an add-on offers, under which audience, with which tools, up to which data
class and who decides about its data.

The owner's goal is "every connection to papaia is a connection to studio": what the platform
offers should appear in studio without hand wiring, but never become usable without the people who
are accountable for the data.

## Decision drivers

- Nothing may become active automatically. Discovery widens what *could* be connected, never what
  apps can reach (ADR-0035: new endpoints need a second person).
- The data owner of a source decides about its data, not only a second administrator.
- An add-on that disappears must stop every app path to it at once (fail closed), and an
  administrator must be able to stop everything that touches one source with one switch.
- Studio stays decoupled: without the core catalogue, studio works exactly as before.
- One contract for the suite: Flow, Data and Assist read the same catalogue.

## Considered options

1. Keep hand wiring; document it better.
2. Studio queries each add-on (tool listing) and creates connectors from the answers.
3. The core renders a platform services catalogue (`platform/services.json`) from add-on manifests;
   studio syncs it into *offered sources* and connecting one is a four-eyes proposal.

## Decision outcome

Chosen option: 3, because it is the only option that gives one machine-readable source of truth for
the whole suite while keeping studio's governance (proposal, four eyes, data owner, pinned tools,
kill switches) in charge.

1. **Contract.** The file follows `docs/contracts/platform-services.v1.schema.json`
   (`format: papaia.platform-services/1`). One entry per exposure: stable `id`, `addon`, `version`,
   `kind` (`mcp`, `rest`, `llm_api`, `task_feed`, `flow_provider`), `title` (de/en), internal `url`,
   `auth` (`oidc_bearer`, `own_oauth`, `none`), `audience`, `token_exchange`,
   `context_assertion` modes, `max_class`, `data_owner_group`, `suggested_tools`,
   `classification_hint`, `links`, and `consumable` with a `reason` when it is not. The core
   produces it (upstream proposal `docs/upstream/core-p01-exposes-and-services-catalogue.md`).
2. **Sync.** The control plane reads the file named by `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`
   in the scheduler loop (job `platform_catalog_sync`). Unset or absent file: the feature is off
   and nothing changes. An invalid file changes nothing and is logged. Entries are stored in the
   new table `offered_sources` for the configured tenant
   (`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_TENANT`, default the default tenant). An entry that
   disappears from a valid file becomes `missing`; it returns to `offered` when it reappears.
3. **Offer, not connector.** Offered sources are listed on the administration page "Verfügbare
   Quellen" (`GET /api/v1/platform-sources`). They grant nothing.
4. **Connect = proposal.** `POST /api/v1/platform-sources/{id}:connect` builds a connector from the
   entry (URL, `token_exchange` with `<issuer>/protocol/openid-connect/token`, audience, context
   assertion, knowledge source, `origin = platform:<addon>/<id>@<version>`, `data_owner`) and
   submits it through the normal connector route. A creation always waits as a proposal
   (`pending_creation`); the seed path is never used. Tools are not part of the proposal: they are
   pinned afterwards with their classes, as today. Entries with `consumable: false` cannot be
   connected.
5. **Second administrator *and* data owner.** A connector change whose proposal names a
   `data_owner` (or whose connector in force has one) is applied only after two approvals by two
   different people, neither of them the proposer: one catalog approver (platform administrator or
   data owner role) and the named data owner (`person:<sub>` matches the person, `group:<name>`
   a member of the group). The first approval is recorded on the change; the response names what
   is still missing. A rejection by either ends the proposal.
6. **`source_missing`.** The policy bundle marks connectors whose origin points to a `missing`
   offered source. The gateway refuses calls to them with the reason `source_missing` before any
   token exchange. Nothing is deleted; the connector works again once the source returns.
7. **Kill level `source`.** A kill switch with level `source` and target `platform:<addon>` or
   `platform:<addon>/<id>` stops every connector whose origin lies below that target, in the
   gateway's normal kill-switch check. Impact previews list the affected apps.

### Consequences

- Good, because new platform services appear in studio without hand wiring and still cannot reach
  an app without a second administrator, the data owner and a reviewed release.
- Good, because uninstalling an add-on fails closed, and one switch stops everything that touches a
  source.
- Good, because Flow, Data and Assist can read the same catalogue.
- Bad, because the core must implement the catalogue first (`exposes:`, generation 7); until then
  the feature stays off and the hand-wired documents remain the way to connect.
- Bad, because proposals that name a data owner need two approvers; small installations with one
  administrator keep the seed path of ADR-0035 for the shipped connectors.
- Neutral, because the catalogue lists suggested tools only; studio still pins tools and classes.

### Confirmation

- Core tests: contract parsing, proposal building, kill matching on `source`, the bundle flag and
  the `source_missing` refusal.
- Control-plane tests: sync (off, invalid, offered, missing, returned), connect creates a pending
  connector only, two-person approval with the data owner, negative tests for the proposer, one
  person approving twice and a non-owner.
- `docs/contracts/` carries the schema and examples that a test validates.

## Pros and cons of the options

### Option 1: hand wiring

- Good, because nothing new is needed.
- Bad, because every add-on needs studio-specific steps, and studio cannot tell when an add-on is
  gone.

### Option 2: studio probes add-ons

- Good, because no core change is needed.
- Bad, because studio would have to join other networks and guess audiences; tools listed by a
  server say nothing about who owns the data.

### Option 3: rendered catalogue plus proposals

- Good, because it is declarative, shared by the suite and reviewed in one place (add-on manifest).
- Bad, because it depends on a core generation that is not released yet.

## More information

- Superseded in part by the shared contract (S-03, V-10 steps 7 and 8): the file follows the
  schema of the shared contract package (`provider`, `address`, `operations` with `effect` and
  `data_class_max`, `content_hash` per entry) instead of the draft fields in point 1; Studio reads
  it with the package's reader and keeps no schema of its own. The catalog is read every 30 seconds
  in its own loop, the page is "Verwaltung › Anbindungen", and the add-on ships no connector
  documents any more.
- Contract: [docs/contracts/platform-services.md](../contracts/platform-services.md).
- Registry accounts (`person_account`) and per-app account consent are a later step; see the
  integration analysis in the upstream proposals.
- Follow-ups: data-class ceiling from `max_class` when pinning tools; works-council feed entry "new
  platform source connected".

## Amendment 2026-12-24: sources of the core, reasons and trust

- **Sources of the core.** A profile of the core offers its entries under the provider
  `core:<profile>`, for example `platform:core:rag/qdrant.collections@0.5.0`. Such an origin is
  accepted everywhere an add-on's is: in the connector, in the console, for `source_missing` and as
  target of the kill level `source` (`platform:core:rag`). A test keeps the pattern of the API and
  the one of the catalog adapter equal.
- **An entry that does not fit.** The catalog may hold what a connector does not take. Connecting it
  answers 422 `not_connectable` with the names of the fields, never a server error.
- **Reasons.** Why an entry cannot be connected is a code (`reason_code`) next to the English
  sentence; the console shows it in German and English.
- **Trust.** The core offers its search at `https://qdrant-mcp-tls:8443` with a certificate of the
  suite PKI. Calls to a connector with a platform origin trust the platform CA in addition to the
  usual roots. A connector registered by hand trusts the usual roots only: the platform CA never
  vouches for a server outside the platform. Names in certificates are always checked. Without a
  CA file nothing changes. See
  [platform-pki.md](../contracts/platform-pki.md#connections-from-the-platform-catalog).
- **Network.** Nothing has to be attached for the search: the core joins `qdrant-mcp-tls` to the
  add-on's network once the pairing of Studio's client with the audience `mcp-qdrant` is confirmed,
  and takes it out again when the pairing ends.
- **Accounts of the connection registry.** The registry brokers no calls; it hands a sealed
  credential to the service that uses it. Studio has no client for it. See
  [the proposal](../upstream/connect-p01-studio-as-consumer.md).
