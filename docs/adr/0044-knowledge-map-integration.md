---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: maintainers of the papaia core and of the knowledge-map server; integration analysis 2026-11-15
informed: operators of the papaia add-on
---

# Integration with the papaia knowledge map: one declared entry, live delegation, no shared data model

## Context and problem statement

The papaia knowledge map describes where knowledge lives and through which route chat clients and
assistants reach it; it reports and does not block. papaia Studio enforces rights per app and call.
Without a declaration, every installation with both shows a high finding for an undeclared MCP
server (the builder server in LibreChat). Both products fight tool sprawl at different levels and
must not contradict each other.

## Decision drivers

- Visibility of apps must match the platform's rights exactly.
- No entity-level entries in the map (one entry per app would not scale and would leak names).
- One leading place per fact.
- The knowledge-map repositories and their open pull requests stay untouched.

## Considered options

1. One static declaration (`papaia-studio.apps`) in the add-on manifest delegating to a read-only
   builder tool `find_apps` that runs with the person's rights; the map as an optional
   `token_exchange` connector; `knowledge_source` on connectors as the link key; a builder hint
   that asks the map where data for a purpose lives.
2. One map entry per app, exported by the platform.
3. Merge the products.

## Decision outcome

Chosen option 1. `find_apps` answers from `/apps/similar`, which compares only apps the person may
open, and returns no owner names. The map connector offers its read tools only, never
`report_outcome` (request texts must not reach the map's telemetry). Legacy-tool names are never
exported automatically (amnesty promise). A class mapping table (platform class → map
classification and personal-data axis) is kept as a constant with a contract test. The add-on API
generation that introduces the `knowledge:` key is undecided between the core maintainers; the
add-on keeps `addon_api: 2` with a marked placeholder comment until it is decided.

### Consequences

- Good, because visibility parity needs no extra code and no copies.
- Good, because the map can point people to existing apps before they build a new one.
- Bad, because the builder hint depends on token exchange and the map server being reachable.
- Neutral, because cores that do not read the `knowledge:` key ignore it.

### Confirmation

Deploy tests for the declaration and the placeholder; builder MCP tests for `find_apps`; core
test for the class mapping.

## More information

Contract §7. Revisit when the generation number is decided.

## Amendment 2026-11-30: the builder MCP server is an exposes entry

Core 1.10.0 checks a knowledge source's `key_tools` against the module's own `exposes:` (contract
generation 7, `lib/exposes.check_key_tools`): every name must be an operation of an entry, or the
add-on is refused. `find_apps` was only a tool of the builder MCP server, so the add-on declares
that server as the entry `studio.builder` (kind `mcp`, `addon_api` stays 14):

- address `papaia-studio-builder-mcp:8090/mcp`, audience `papaia-studio-builder-mcp`, the
  registered resource server of the builder (realm client of the same name); persons still sign in
  once at the Studio gateway from the chat client, whose tokens name the resource
  `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp`. A platform consumer that exchanges a realm token for
  the audience is not served: the builder accepts the gateway's tokens only;
- identity `person`; every one of the nine tools is an operation (`via: tools`, class `internal`
  at most, ADR-0008, `rights_check: server`), so `tools/list` and the declaration name the same
  set;
- the standard operations of a person-serving entry, `describe_access` and `check_access`, which
  the builder now offers: the apps the person owns, by address, with `read` and `write`; `delete`
  is never allowed; no title and no content (V-05);
- Studio does not offer its own entry as a platform source: the entry describes Studio, it is no
  connection for Studio's apps.

`deploy/tests/test_addon_knowledge.py` checks that the key tools are operations of the entry and
that the operations are exactly the tools of the snapshot; the core's `compat.evaluate_addon`
accepts the manifest.

## Amendment 2026-12-24: what `find_apps` names, and a second kind of caller

`find_apps` returns, in the builder server and in the assistant channel, three further fields per
app: `id`, `target` (`app_run`, the named target of the surface `studio`) and `features` (`display`,
`voice`; empty when none is known). `link` is now `<PAPAIA_STUDIO_PUBLIC_URL>/run/<id>`, which keeps
working when an app gets another address; `/a/<slug>` keeps working too. The id is no secret: it is
part of that link, and every request for an app checks the person's rights. The format stays
`papaia.find/1`, because fields are only added.

The amendment of 2026-11-30 said that a consumer with a token of the platform's realm is not
served. This changed for the workplace: see
[ADR-0094](0094-platform-person-token-for-the-builder-server.md).
