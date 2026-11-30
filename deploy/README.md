# Deployment

Everything needed to run papaia Studio outside a development checkout. All variants run the same
images with the same hardening and the same network segmentation (spec section 13).

| Directory | Use it for |
|---|---|
| [compose/](compose/) | Single host: pilots, small installations, local development (`make compose-up`) and the end-to-end suite. Caddy in front, bundled PostgreSQL, optional development Keycloak with synthetic Q0 to Q4 users |
| [helm/papaia-studio/](helm/papaia-studio/) | Kubernetes 1.28+: restricted Pod Security, default-deny NetworkPolicies, HPA, PodDisruptionBudgets, migration hook, optional backup CronJob; external PostgreSQL |
| [papaia-addon/](papaia-addon/) | Add-on for an existing papAIa stack: its Keycloak for sign-in, LiteLLM as LLM backend, LibreChat as builder client, Paperless and Qdrant MCP servers as connectors |
| [config-examples/](config-examples/) | Config-as-code starting points (preset, connector catalog, data views, LLM catalog, role mapping) for `papaia-studio admin apply` or the control-plane config mount |
| [scripts/validate.sh](scripts/validate.sh) | Offline validation of all of the above |
| [tests/](tests/) | Policy tests over the deployment files (hardening, segmentation, secrets, dev realm, config-as-code) |

## Components and ports

| Component | Port | Health | Reachable from |
|---|---|---|---|
| console | 8080 | `/healthz` | reverse proxy |
| gateway | 8080 | `/healthz`, `/readyz` | reverse proxy, builder MCP server, demo connector (JWKS) |
| control-plane | 8080 | `/healthz`, `/readyz` | gateway; app-host for the kill list only (ADR-0012) |
| app-host | 8080 | `/healthz`, `/readyz` (fails closed without a fresh kill list) | reverse proxy (user-content host) |
| demo-connector | 8090 | `/healthz` | gateway |
| builder-mcp | 8090 | `/healthz` | reverse proxy |

Every papaia Studio image runs as uid/gid 10001 with a read-only root filesystem, no capabilities and
`no-new-privileges`; writable paths are volumes or a size-limited `/tmp`.

## Origins

The shell (console, `/gw`, `/api`) and the user-content origin (app bundles under `/a/`) never
share an origin. A second registrable domain for user content is recommended; `apps.<base domain>`
is allowed (E-20). The Compose stack uses `papaia-studio.localhost` and
`papaia-studio-apps.localhost` locally; the Helm chart refuses equal hosts; in the add-on the app
domain is optional (empty = the core's `apps` host: its `INGRESS_APP_DOMAIN`, locally
`<env>.papaia-apps.localhost`, without a second domain `https://apps.<base domain>`).

## Validation

```bash
deploy/scripts/validate.sh            # everything
deploy/scripts/validate.sh helm yaml  # selected checks
PAPAIA_ADDONS_DIR=../papaia-addons deploy/scripts/validate.sh addon
```

Needs Docker (Compose v2, `alpine/helm` and `kubeconform` images), `shellcheck` and `uv`. No
check starts the stack or needs network access beyond pulling the pinned tool images.

## Licence

MIT. Copyright Fidonis GmbH and contributors.
