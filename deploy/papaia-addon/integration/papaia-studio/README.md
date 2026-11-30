# papaia Studio catalog for papAIa

Connections do not come from this directory. The core renders every add-on's
declaration into `${PAPAIA_CONFIG_DIR}/platform/services.json`; the control plane reads it
read-only every 30 seconds and offers each entry under "Verwaltung › Anbindungen" (S-03). An
offer becomes a connector only after a second administrator and the data owner agreed.

The files here are the remaining catalog documents, applied with
`papaia-studio admin apply -f <this directory>` (a second administrator approves new and changed
entries). Edit the copy in `<papaia-config>/addons/papaia-studio/`, not the add-on source.

| File | Content |
|---|---|
| `llm-catalog.yaml` | LiteLLM of the papAIa stack as the local LLM backend |
| `role-mapping.yaml` | papAIa realm roles and groups to papaia Studio roles |
| `builder-clients.yaml` | LibreChat as registered builder client (class ceiling `internal`) |
