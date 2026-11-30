---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: design review (RF-02, RF-04)
---

# Data views are a first-class data path, not a fallback to MCP

## Context and problem statement

Apps need company data. MCP servers are one way to reach it, but MCP tools are designed for LLM
consumption: results are often free text, `outputSchema`/`structuredContent` are rarely
implemented, pagination and typed results for dashboards are missing, and third-party servers
usually expect IdP tokens rather than the gateway's tokens. At the same time, most business data
lives in SQL databases, ERP systems and document libraries that have no MCP server. Without real
data the first release offers little value, and users fall back to uploading exports
([spec §5.2](../architecture/spec.md), [review-resolution.md](../requirements/review-resolution.md)).

## Decision drivers

- Real data must be available in the first release (adoption).
- No credentials in apps or with builders.
- Typed, paginated results for dashboards and forms.
- Employee data only as server-side aggregates.
- Honest statement of which connectors are supported.

## Considered options

1. MCP as the only data path; wrap every source in an MCP server
2. Data views (named, parameterised, read-only queries with fixed result schema) as an equal path
   next to MCP tools
3. Let apps send queries (SQL, OData) through the gateway with row-level filtering

## Decision outcome

Chosen option: **2**.

- `kind: view` permissions and `studio.data.view()` are part of the 0.1 SDK and gateway.
- Views are curated by administrators with a data owner, class, purpose, result schema, optional
  k-minimum and recertification; credentials stay in the connector configuration
  (`auth_mode: service_view`).
- 0.1 ships PostgreSQL and file-backed views; MS SQL, Graph/SharePoint and REST follow in 0.2.
- MCP tools used for structured UI must return `structuredContent` with an `outputSchema`
  (DAT-09); free-text tools remain usable for LLM context.
- Supported MCP servers are stated honestly: servers that accept the gateway issuer, and
  token-exchange-capable downstreams (DAT-06).

### Consequences

- Good, because a pilot can use real data from day one without writing an MCP server.
- Good, because aggregation and k-minimum are enforced where the data is, not in the browser.
- Good, because the fixed result schema makes views reviewable and their class explicit.
- Bad, because administrators must author and maintain views; a view catalog becomes an
  operational artefact.
- Neutral, because views and MCP tools share the same permission, logging and kill-switch model.

### Confirmation

Gateway tests: view parameters validated against the declared schema; free-form query strings
rejected; k-minimum enforced; view kill switch effective. Threat model entries for TB5.

## More information

Requirements DAT-03, DAT-04, DAT-06, DAT-09. Revisit when MCP structured output and authorization
practices mature across common servers.
