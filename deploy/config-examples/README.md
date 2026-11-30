# Configuration examples (config-as-code)

Starting points for the YAML configuration that administrators apply with
`papaia-studio admin apply -f <dir>` (the control-plane endpoints behind it are an open gap of
release 0.1, see [ADR-0018](../../docs/adr/0018-integration-contract-alignment.md)).
Copy the directory into your own repository, adapt it, and review changes like code:
policy-relevant kinds need a second administrator's confirmation (four eyes).

| File | Kind | Content |
|---|---|---|
| [preset.yaml](preset.yaml) | `PresetSelection` | Built-in governance preset and framework-agreement version |
| [connectors.yaml](connectors.yaml) | `Connector` | MCP connectors with per-tool and per-collection data classes, and a SQL connector for views |
| [views.yaml](views.yaml) | `View` | Data views, including an aggregating employee view with k = 5 |
| [llm-catalog.yaml](llm-catalog.yaml) | `LlmBackend` | Local and EU backends with `location` and `max_class` |
| [role-mapping.yaml](role-mapping.yaml) | `RoleMapping` | IdP groups to papaia Studio roles; qualification claim |

Field names follow the [administrator guide](../../docs/guides/admin.md); where the validated
schema of the control plane differs, the schema wins. `deploy/tests` checks these files against
`papaia_studio_core` (data classes, auth modes, LLM locations, preset names and floors, the
`legacy_passthrough` ceiling and the employee-view k).

Never put credentials in these files. A `credential_ref` is a reference the gateway resolves
locally: `env:PAPAIA_STUDIO_SECRET_<NAME>` (an environment variable of the gateway) or
`file:<path below PAPAIA_STUDIO_SECRETS_DIR>`; bare names are rejected by the control-plane API.

