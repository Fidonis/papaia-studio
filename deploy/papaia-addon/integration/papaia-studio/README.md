# papaia Studio catalog for papAIa

Connections do not come from this directory. The core renders every add-on's
declaration into `${PAPAIA_CONFIG_DIR}/platform/services.json`; the control plane reads it
read-only every 30 seconds and offers each entry under "Verwaltung › Anbindungen" (S-03). An
offer becomes a connector only after an administrator and the data owner agreed.

The files here are the remaining catalog documents. They stay unchanged, because an upgrade brings a
new folder: to adapt one, copy it to a folder of your own and use the copy. That holds for `seed/` as
well; add models in the console or with `admin apply`. Send the model catalog with
`papaia-studio admin apply -f llm-catalog.yaml` (an administrator approves new and changed
entries, a second one while four eyes are on). Name the file, not the directory: `admin apply` refuses a directory that also holds a
`RoleMapping` or a `BuilderClient`.

| File | Content |
|---|---|
| `llm-catalog.yaml` | The model gateway of the papAIa stack as the local LLM backend |
| `role-mapping.yaml` | papAIa realm roles and groups to papaia Studio roles; not sent by `admin apply` |
| `builder-clients.yaml` | Example registration of a chat client, switched off; not sent by `admin apply`, register it in the console |
