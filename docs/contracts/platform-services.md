# Contract: platform catalog (`papaia.platform-services/1`)

The core renders the catalog; every papaia module reads it. The contract, the schema, the checks
and the entry hash belong to the shared contract package (`papaia_kit.catalog`, documents
`contract/platform-services.md` and `contract/catalog-reader.md` in the package). Studio keeps no
copy of the schema (V-10 step 8); `papaia_studio_core.platform_services` is an adapter on the
package's reader. Decision: [ADR-0070](../adr/0070-every-papaia-connection-is-a-studio-source.md).

## File

- Path in the core: `<PAPAIA_CONFIG_DIR>/platform/services.json`; the add-on mounts the folder
  read-only into the control plane only, at `/run/papaia/platform`.
- Example as Studio reads it (Paperless with read, write and delete functions, the core `rag`
  profile, a Flow REST API and a user interface):
  [examples/platform-services.example.json](examples/platform-services.example.json).

## Rules for papaia Studio

| Situation | Behaviour |
|---|---|
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE` unset or file absent | Stand-alone operation; no platform connections |
| File invalid (schema, unknown field, `content_hash` mismatch, size > 1 MiB, unreadable) | Nothing changes; the error is logged once |
| Entry new | Stored as offered connection (`offered`) with origin `platform:<provider>/<id>@<version>`; no connector; trail event `platform.sources_changed` |
| Entry gone from a valid file | `missing` ("Nicht mehr vorhanden"); connectors with that origin refuse calls with `source_missing`; trail event and a notification to connector administrators |
| Entry back | `offered` again; connectors work again |
| Entry with another `state` or `azp` only (add-on stopped or started, callers approved) | Stored as declared now; no trail event, no notification. A stopped entry cannot be connected |
| Entry whose declaration changed (`approval_hash`: the entry hash without `content_hash`, `state` and `azp`) | Stored as declared now; trail event `platform.sources_changed` lists it under `changed`; a notification `platform.source_changed` to connector administrators. Existing approvals are not bound to the hash yet (follow-up for hash-bound approvals) |
| "Verbinden" (connect) | Connector proposal for a running `mcp` entry that accepts a person token; applied only after a second administrator and the data owner approve |

The control plane reads the file every `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_POLL_SECONDS` (30 s), in
a loop of its own, so a new entry is offered within 60 s without a restart. Only `kind: mcp`
entries become connectors; `rest`, `ui` and `me` entries are listed with the reason, and so are
Studio's own entries (provider `papaia-studio`, among them the builder server `studio.builder`),
which describe Studio and are no source for its apps. Each function
is shown with its `effect` and `data_class_max`. Studio never activates a connector from this file,
never pins tools from it and never lowers a data class because of it.

In the papaia stack the catalog is the only source of connections: the add-on ships no connector
documents, no seed per connector and no relay. The stand-alone stack under `deploy/compose/`
keeps its own connector documents.
