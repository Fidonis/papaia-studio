# CORE-P01: `exposes:` in add-on manifests and the platform services catalogue

| | |
|---|---|
| Target | `papaia` (core) |
| Status | draft, not filed |
| IDs | Studio ADR-0070 |
| Dependencies | ADDON_API generation 7. Consumers: Studio (ready, off without the file), Flow, Assist. |
| Patch | follows when the core maintainers agree on the format |

## Problem

What an add-on or core profile offers to other modules (an MCP endpoint, a REST API, the LLM
gateway, a task feed, a Flow provider) is known only from READMEs and hand-written seed documents
in each consumer. Consumers cannot tell which audience a service expects, up to which data class
it may be used, who owns its data, or that an add-on was uninstalled.

## Proposal

1. Add-on manifests (`papaia-app.yaml`) and core profiles may declare `exposes:`, a list of
   entries with the fields of the earlier Studio draft schema (since replaced by the shared
   contract package's `platform-services.v1`, see `docs/contracts/platform-services.md`):
   `id`, `kind`, `title`, `url`, `auth`, `audience`, `token_exchange`, `context_assertion`,
   `max_class`, `data_owner_group`, `suggested_tools`, `classification_hint`, `links`,
   `consumable`, `reason`.
2. On install, upgrade, removal and profile changes the core renders
   `<PAPAIA_CONFIG_DIR>/platform/services.json` (`format: papaia.platform-services/1`) from all
   active entries, adding `addon` and `version`, atomically (write and rename).
3. Consumers mount the directory read-only. The file grants nothing; it is an offer.
4. The core validates entries against the schema and refuses an add-on whose `exposes:` is invalid
   or reuses another add-on's `id`.

## Acceptance criteria (tests)

- Rendering an installation with two add-ons yields a file that validates against the schema; ids
  are unique; `generated_at` changes, the services array is sorted by id.
- Removing an add-on removes its entries in the same render.
- An entry with `auth: own_oauth` and `consumable: true` is refused at install.
- The write is atomic: a reader never sees a partial file.

## Security impact

The file contains internal URLs and audiences but no secrets. It is mounted read-only into
consumers and widens nothing by itself: Studio turns an entry into a connector only through a
proposal approved by a second administrator and the data owner.
