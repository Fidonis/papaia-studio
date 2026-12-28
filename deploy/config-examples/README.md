# Configuration examples (config-as-code)

Starting points for the YAML configuration that administrators apply with
`papaia-studio admin apply -f <dir>`. Copy the directory into your own repository, replace the
addresses, groups and subject ids, and review changes like code. `--dry-run` shows the plan and
writes nothing.

| File | Kind | Content |
|---|---|---|
| [connectors.yaml](connectors.yaml) | `Connector` | MCP connectors with the data class of each function and of labelled documents |
| [data-sources.yaml](data-sources.yaml) | `DataSource` | Database behind the data views, by secret reference |
| [views.yaml](views.yaml) | `View` | Data views, including an aggregating employee view with k = 5 |
| [llm-catalog.yaml](llm-catalog.yaml) | `LlmBackend` | Local and EU backends with `location` and `max_class` |

**New entries wait for an administrator's approval**, of a second one while four eyes are on. A first run therefore takes two rounds:

1. `admin apply` proposes data sources, connectors and models and says `waiting for
   approval`. A view whose data source is still waiting is `not applied`.
2. An administrator approves the entries in the console. Run the same command again: it adds the
   functions of the connectors and proposes the views. What is in force already stays `unchanged`.

Not part of a directory for `admin apply`:

- **Preset**: choose the size profile in *Administration > Setup*, or set `PAPAIA_STUDIO_PRESET`
  before the first start ([size-profiles.md](../../docs/governance/size-profiles.md)). `admin export
  -k Preset` writes the preset in force as a file; changed and applied, it is a proposal for a second
  administrator.
- **Role mapping**: a setting of the gateway, `PAPAIA_STUDIO_OIDC_ROLE_MAPPING`
  ([admin.md](../../docs/guides/admin.md#role-mapping)).
- **Chat clients**: registered in the console
  ([admin.md](../../docs/guides/admin.md#builder-clients)).

`deploy/tests` builds the requests the command sends from these files and checks them against the
schema of the control plane.

Never put credentials in these files. A reference is resolved by the gateway: `env:PAPAIA_STUDIO_SECRET_<NAME>`
(an environment variable of the gateway) or `file:<path below PAPAIA_STUDIO_SECRETS_DIR>`; bare names are
refused.
