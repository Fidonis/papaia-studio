# ADDONS-P01: `exposes:` entries for the document, search, wiki and knowledge-map add-ons

| | |
|---|---|
| Target | `papaia-addons` |
| Status | draft, not filed |
| IDs | Studio ADR-0070 |
| Dependencies | CORE-P01 (`exposes:`, generation 7) |
| Patch | follows CORE-P01 |

## Problem

Studio ships hand-wired connector documents and link relays for Paperless, Qdrant, the wiki and
the knowledge map. Each new add-on needs Studio-specific steps, and Studio cannot see when an
add-on is gone.

## Proposal

Each add-on declares its MCP endpoint once:

```yaml
exposes:
  - id: paperless.docs
    kind: mcp
    title: {de: Dokumente, en: Documents}
    url: http://paperless-mcp:8000/mcp
    auth: oidc_bearer
    audience: mcp-paperless
    token_exchange: true
    context_assertion: [log, enforce]
    max_class: confidential
    data_owner_group: paperless-admin
    suggested_tools:
      - {name: search_documents, access: read, class: internal}
    consumable: true
```

The ids equal the knowledge-map source ids. Services that only accept their own OAuth login are
listed with `consumable: false` and a `reason`.

## Acceptance criteria (tests)

- Each manifest validates against the platform services schema.
- The ids equal the knowledge-map source ids of the same add-on.
- `suggested_tools` lists only tools the deployed MCP server version offers (contract test against
  its tool listing).

## Security impact

None by itself. `max_class` and `data_owner_group` are suggestions; Studio's administrators and
data owners decide.
