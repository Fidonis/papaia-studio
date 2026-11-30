# papaia Studio and the papaia knowledge map: who owns what

The papaia knowledge map answers "where does knowledge live in this installation, and which
assistant may reach it?". papaia Studio answers "is there already a tool for this, and what may it
do with which data?". Both deal with data classes, model locations and inventories, so both could
end up holding the same fact in two places. This page fixes which product leads for each fact
(contract §7 KM-6, [ADR-0044](../adr/0044-knowledge-map-integration.md)).

## Enforce versus report

| Topic | papaia Studio | Knowledge map |
|---|---|---|
| Level | Per app and per call | Per installation: chat, assistants, retrieval |
| Effect | **Enforces**: the gateway decides each call (policy, information-flow labels, kill switches) | **Reports**: lint findings with a suggested fix |
| Data flows | Register per app: sources → targets (store, LLM, export, egress, sharing), observed flows | Checks of the wiring: assistant model against classification, embeddings, shared credentials |
| Shared credentials | Platform-identity data views (badge "Runs with platform rights", capped) | Static credentials in MCP server headers |
| Model location | LLM catalog: `location` and `max_class` per backend | Governance file: model tier per model |
| Classification | Per **tool**, view, collection (fine) | Per **source** entry (coarse) |

The two sets of checks do not contradict each other because they cover different paths: the map
does not see the platform's connectors (they are not in the chat client's configuration), and the
platform does not see the chat client's assistants. Contradictions can only arise in master data
kept twice: the model location and the classification of a source. The rule below removes them.

## One fact, one leading place

| Fact | Leads | The other product |
|---|---|---|
| Location or tier of an LLM model | **Knowledge map** (governance file, `models`). The model gateway is part of the core; the map is the installation-wide view. | The platform's LLM catalog carries the same value, translated with the table below. |
| Coarse classification of a source | **Knowledge map** (governance file, `sources`, confirmed by the operator) | Every platform tool on that source is classified **at least** at the mapped class. A connector names its map entry in `knowledge_source`, which makes this checkable. |
| Class of a tool, view or collection | **papaia Studio** (catalog, schema pinning) | No counterpart in the map |
| Enforcement per app | **papaia Studio** | None. The map points to the platform through its entry `papaia-studio.apps`. |
| Inventory of tools (apps, legacy tools) | **papaia Studio** | A reference only, never a copy |
| Inventory of assistant access paths (MCP servers, assistants, retrieval) | **Knowledge map** | The platform declares itself there (one entry, `papaia-studio.apps`) |

## Class mapping

The platform has one ordered scale of eight classes; the map has two axes, `classification` and
`personal_data`. The mapping applies in the direction platform → map and only as a
`governance_proposal`: the operator confirms it in the map. It is deliberately conservative: where
the class alone does not say whether personal data is involved, the map gets `unknown`, never
`none`.

| Platform class | Map classification | Map personal_data | Note |
|---|---|---|---|
| `public` | `public` | `none` | |
| `internal` | `internal` | `none` | |
| `partner_contact` | `internal` | `ordinary` | data subjects: customers, suppliers |
| `personal` | `confidential` | `ordinary` | the map then allows only local and EU-hosted models |
| `employee` | `confidential` | `ordinary` | data subjects: employees; works council |
| `confidential` | `confidential` | `unknown` | |
| `special` | `strictly_confidential` | `special` | Art. 9 GDPR |
| `professional_secret` | `strictly_confidential` | `unknown` | see gap 1 |

The constant `papaia_studio_core.knowledge.CLASS_MAPPING` holds the same table; a core test
(`test_class_mapping_matches_governance_doc`) fails when this page and the constant differ.

Model locations:

| Platform `location` | Map tier |
|---|---|
| `local` | `local` |
| `eu` | `eu_hosted` |
| `third_country` with a processor agreement | `third_country_contracted` |
| `third_country` without one | `third_country` |

The map distinguishes third-country models more finely than the platform. Adopting the four-tier
scale in the platform is a possible later decision, not part of 0.2.

## Known gaps

1. **Professional secrecy (§ 203 StGB).** The map has no category for professional secrets; it can
   only say `strictly_confidential` with personal data `unknown`. In installations with
   `professional_secret` sources (law, tax, medical practices), set the **map's telemetry to
   `off`**, so that request texts which may contain secrets never reach the map's usage records,
   and keep the platform as the place where professional secrets are enforced.
2. **Criminal offence data (Art. 10 GDPR).** The map has a `personal_data` value `criminal`; the
   platform has no class for it. Until a decision is taken, such data is classified `special` in
   the platform (local LLMs only, no export, K review), which is at least as strict as Art. 10
   requires. Mapping back yields `special`, so the map under-reports the category; the operator
   corrects the map entry by hand. A separate class would be a change to the class model (spec
   §5.1) and needs its own decision record.

## Legacy tools stay out of the map (amnesty)

The platform's legacy-tool register (spreadsheets, Access databases, scripts that teams report)
is visible only to the people responsible and to inventory readers. It is **never exported to the
map automatically**: through the map, the names of legacy tools would become visible to everyone,
which would break the amnesty promise that made teams report them in the first place.

An optional, manual export of legacy tools that their owner explicitly releases as knowledge
stores (as `reference` entries the operator copies into the map's overlay) is in the deferred
register.

## How the two work together

- **The platform declares itself** in the map with one entry, `papaia-studio.apps` (add-on
  manifest, `knowledge:` block), so the builder MCP server in the chat client is not reported as an
  undeclared server.
- **`find_apps`** in the builder MCP server finds existing apps for a purpose, with the person's
  own rights; the map refers to it instead of copying the app inventory. Its answer names the
  shared find contract with `"format": "papaia.find/1"`: purpose 3 to 500 characters, limit 1 to
  25, item core `name`, `purpose`, `team`, `link`, `score` (0 to 1). `legacy_tools` and `tier` are
  the platform's own fields next to the core. Changes to the core are agreed between the modules
  and raise the format version.
- **Optional knowledge-map connector** (`integration/papaia-studio-optional/knowledge-map-connector.yaml`
  in the add-on): read tools `find_knowledge_source`, `plan_lookup`, `describe_source`,
  `list_topics`, class `internal`, with the person's token exchanged for the audience
  `mcp-knowledge-map`. The map's `report_outcome` tool is deliberately left out: it would put
  people's request texts into the map's telemetry.
- **Builder hint** "Where data for this purpose lives" on the new-app page, when
  `PAPAIA_STUDIO_KNOWLEDGE_MAP_URL` is set: the map filters by the person's roles; the platform
  links hits to its connectors through `knowledge_source` and otherwise says "ask the
  administrators".

### Example: a navigator assistant template in the chat client

In the chat client, the model sees both servers, the map and the platform builder. A documented
assistant template ("app navigator") combines them; it is an example, not shipped configuration:

```yaml
# Example only. Instructions for an assistant that has the knowledge-map MCP
# server and the papaia Studio builder MCP server enabled.
name: App navigator
instructions: |
  When someone describes a task they want a tool for:
  1. Call find_apps with their purpose. If a matching app exists, give its link
     and stop unless they want something different.
  2. Call find_knowledge_source with the purpose. Say where the data lives and
     whether papaia Studio can reach it ("available as connector X", "not
     connected yet, ask the administrators", or "a file store without access").
  3. Only then call create_draft with a fitting template, and continue with the
     build rules (get_build_rules). Never invent connector or view names.
```

Each call runs with the person's own rights in both products; the template adds no access.

## Identity requirements

- Keycloak ≥ 26.2 with token exchange; audience mapper `mcp-knowledge-map` on the client
  `papaia-studio-gateway` (add-on Keycloak template).
- If the map's operator restricts authorised parties (`KM_ALLOWED_AZP`), it must contain
  `papaia-studio-gateway`.
- Re-pin the connector's tool schemas after an upgrade of the map server (`schema_drift`).
