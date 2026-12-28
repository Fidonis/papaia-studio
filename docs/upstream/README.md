# Upstream proposals

Changes papaia Studio needs, or offers, in other repositories of the suite. Each file is a draft
for the maintainers of the target repository: target, status, dependencies, problem, proposal,
acceptance criteria (tests) and security impact. Nothing here is filed automatically.

| File | Target | Topic |
|---|---|---|
| [core-p01](core-p01-exposes-and-services-catalogue.md) | papaia core | `exposes:` and `platform/services.json` (ADR-0070) |
| [core-p02](core-p02-platform-pki.md) | papaia core | suite PKI `pki` for internal TLS (ADR-0073) |
| [core-p03](core-p03-realm-assist-client.md) | papaia core | realm client `papaia-studio-assist` and token exchange for `assist-gate` (ADR-0072) |
| [addons-p01](addons-p01-exposes-entries.md) | papaia-addons | `exposes:` entries for Paperless, Qdrant, wiki, knowledge map |
| [mcp-p01](mcp-p01-context-assertion-and-tool-classes.md) | papaia MCP servers | context assertion modes, tool access and classes |
| [connect-p01](connect-p01-studio-as-consumer.md) | papaia-connect | accounts of the registry reach Studio through a tool server; the registry brokers no calls (no client in Studio) |
| [flow-p01](flow-p01-studio-flow-channel.md) | papaia-flow | relay, audience `flow`, `flow_provider` entry (ADR-0071) |
| [flow-p02](flow-p02-deputy-max-days.md) | papaia-flow | read `PAPAIA_DEPUTY_MAX_DAYS`, one deputy period for the suite (ADR-0074; Studio side done) |
| [assist-p01](assist-p01-apps-as-assistant-capabilities.md) | papaia-assist | apps as assistant capabilities |
| [assist-p02](assist-p02-group-room-common-denominator.md) | papaia-assist | signed member list of group rooms, smallest common denominator up to 100 (ADR-0072; Studio side done) |
