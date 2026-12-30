# papaia Studio Helm chart

Installs papaia Studio on Kubernetes 1.28+: console, gateway (with HPA), control plane, app-host,
demo connector, and optionally the builder MCP server, a Valkey instance for shared rate limits
and a `pg_dump` backup CronJob. PostgreSQL is external (managed service or operator).

```bash
helm install papaia-studio deploy/helm/papaia-studio -n papaia-studio --create-namespace -f my-values.yaml
```

## Prerequisites

| Item | Why |
|---|---|
| Namespace labelled `pod-security.kubernetes.io/enforce=restricted` | Every pod satisfies the restricted Pod Security Standard; enforce it |
| PostgreSQL 15+ with two login roles and schemas | Same layout as the Compose stack: `papaia_studio_control_plane` owns `control_plane`, `papaia_studio_gateway` owns `gateway` and may `CREATE` on the database (per-app store schemas). See [../../compose/postgres/initdb/10-papaia-studio-schemas.sh](../../compose/postgres/initdb/10-papaia-studio-schemas.sh) |
| Secret `existingSecret` | Database URLs, keys, OIDC client secret (keys below) |
| Secret `sts.keysSecret` | ES256 signing keys shared by all gateway replicas |
| Two DNS names with TLS: shell and user content; a second domain of its own for user content is recommended, `apps.<base domain>` is allowed | Shell and user-content origins (E-20) |
| A CNI that enforces NetworkPolicies | The isolation of the app-host and connectors depends on them |
| `ReadWriteMany` storage | Bundle store shared by control plane (write) and app-host (read) |

### Secrets

```bash
kubectl -n papaia-studio create secret generic papaia-studio-secrets \
  --from-literal=database-url-control-plane='postgresql+asyncpg://papaia_studio_control_plane:...@db:5432/papaia_studio' \
  --from-literal=database-url-gateway='postgresql://papaia_studio_gateway:...@db:5432/papaia_studio' \
  --from-literal=internal-secret="$(openssl rand -hex 32)" \
  --from-literal=app-host-internal-secret="$(openssl rand -hex 32)" \
  --from-literal=oidc-client-secret='<from the IdP>' \
  --from-literal=session-encryption-key="$(openssl rand -base64 32)" \
  --from-literal=pseudonym-key="$(openssl rand -base64 32)" \
  --from-literal=trail-pseudonym-key="$(openssl rand -base64 32)" \
  --from-literal=trail-mapping-key="$(openssl rand -base64 32)" \
  --from-literal=attribute-signing-key="$(openssl rand -base64 32)" \
  --from-literal=data-encryption-key="$(openssl rand -base64 32)"

kid="$(date -u +%Y%m%d)"
openssl ecparam -name prime256v1 -genkey -noout | openssl pkcs8 -topk8 -nocrypt -out "${kid}.pem"
kubectl -n papaia-studio create secret generic papaia-studio-sts-keys --from-file="${kid}.pem"
```

Optional keys of `existingSecret`: `builder-client-secret` (with `builderMcp.enabled=true`), `redis-url` (with `redis.external=true`), `smtp-password` (with `mail.enabled` and `mail.username`). In production create these Secrets from your secret
manager rather than by hand. Keep the six `*-key` values: without them stored data, pseudonyms and the
trail cannot be read again. The control plane needs `postgresql+asyncpg://` in its URL, the gateway
`postgresql://`.

**STS key rotation:** add the new key file to `sts.keysSecret`, wait until all gateway pods
publish it in the JWKS (two keys are active), then remove the old file once the longest token
lifetime (`sts.tokenTtl`, at most 300 s) has passed.

## What the chart enforces

| Control | How |
|---|---|
| Restricted Pod Security | `runAsNonRoot`, numeric uid 10001 (backup job: 70), `readOnlyRootFilesystem`, `capabilities.drop: [ALL]`, `allowPrivilegeEscalation: false`, `seccompProfile: RuntimeDefault`; the schema rejects weakening values |
| No Kubernetes API access | Dedicated ServiceAccount, `automountServiceAccountToken: false` |
| Default-deny networking | One deny-all policy plus explicit allows: app-host egress **only** to the control plane's kill-list endpoint and DNS (ADR-0012); demo connector reachable from the gateway only; control plane reachable from the gateway only; gateway egress limited to in-chart services, PostgreSQL, DNS and `networkPolicy.gatewayEgress` |
| Separate origins | Two Ingress objects (shell, user content); templates fail when the hosts are equal. A second registrable domain for user content is recommended, not required |
| Migrations before rollout | Alembic runs in a `pre-install,pre-upgrade` hook Job; replicas never migrate concurrently (`PAPAIA_STUDIO_MIGRATE_ON_START=false`) |
| Availability | PodDisruptionBudgets, preferred anti-affinity, rolling updates with `maxUnavailable: 0`, HPA for the gateway (and optionally the control plane), Redis required for several gateway replicas |
| Kill-switch latency | Gateway and app-host poll every `killSwitch.pollInterval` seconds (schema: 1 to 2, spec section 6.5); the app-host fails closed (503) when its kill list is older than `appHost.killListMaxStaleness` |

## Values

All values are documented inline in [values.yaml](values.yaml) and validated by
[values.schema.json](values.schema.json). The most important ones:

| Key | Default | Description |
|---|---|---|
| `hosts.shell` / `hosts.usercontent` | `tools.example.com` / `example-apps.com` | Public host names |
| `existingSecret` | `""` (required) | Secret with database URLs and keys |
| `oidc.issuer` | `""` (required) | IdP issuer URL (`https://`) |
| `sts.keysSecret` | `""` (required) | ES256 signing keys |
| `governance.preset` | `midsize` | Built-in preset applied on first start |
| `governance.configFiles` | `{}` | Config-as-code YAML files (see [../../config-examples](../../config-examples/)) |
| `bundles.storage` | `filesystem` | RWX claim; `s3` is reserved and refused in this release |
| `gateway.autoscaling.*` | 2 to 10 replicas at 70 % CPU | HPA |
| `gateway.forwardedAllowIps` | `*` | Proxies whose `X-Forwarded-For` the gateway believes; narrow it to the ingress controller's network when network policies are off. The ingress controller must replace a client-sent `X-Forwarded-For` (ingress-nginx does by default), otherwise clients can pick their own sign-in rate-limit bucket |
| `redis.enabled` / `redis.external` | `true` / `false` | Shared rate limits; required (schema and template check) when the gateway runs more than one replica or autoscales |
| `gateway.replicas`, `controlPlane.replicas`, `console.replicas`, `appHost.replicas` | `2` each | Each replicated component gets a PodDisruptionBudget; the control plane serialises Git writes per app and runs jobs on one leader through PostgreSQL locks |
| `controlPlane.autoscaling.*` | off, 2 to 4 at 75 % CPU | HPA for the control plane |
| `highAvailability.podAntiAffinity` | `preferred` | Spread replicas across nodes (`preferred`, `required`, `none`) when a component sets no `affinity` |
| `storage.sharedClass` | `""` | StorageClass of the ReadWriteMany claims (bundles, Git); several control-plane replicas require ReadWriteMany |
| `governance.catalogSeed` | `{}` | Catalog seed (ADR-0035): `tenant -> collection -> name -> YAML`, created at start-up without a second person, never overwritten |
| `outbound.tokenEndpointAllowlist` / `outbound.allowHosts` | `[]` | One list feeds gateway and control plane (ADR-0035) |
| `oidc.claims.subject` / `oidc.graphBaseUrl` | `sub` / Graph v1.0 | `oid` for Entra ID directly (S7) |
| `identity.grantRefreshSeconds`, `connectors.contextAssertionTtl`, `kiosk.acrValues`, `knowledgeMap.url`, `dataSources.*` | see values.yaml | Release 0.2 features (M6, S1, S9, KM-5, C3, C9) |
| `files.maxBytes` / `files.clamavUrl` / `files.clamavTimeoutSeconds` | `20971520` / `""` / `60` | Files people pick in apps (ADR-0117): largest file (the Ingress must let it through), clamd that scans every file (empty: no scanner; under `kritis` no file is taken then), longest scan |
| `speech.model` / `speech.maxBytes` / `speech.timeoutSeconds` | `""` / `1048576` / `60` | Speech recognition (ADR-0090): alias of the model catalog whose backends serve `/audio/transcriptions`; empty: apps offer typing only |
| `documents.maxTokens` / `documents.timeoutSeconds` | `8192` / `120` | Reading documents (ADR-0103): longest answer in tokens, longest reading in seconds |
| `mail.*` | off | Outbound mail as a checked sink (ADR-0043); password key `smtp-password`, egress rule `mail.egress` |
| `demoConnector.enabled` | `true` | Synthetic data for previews and training |
| `builderMcp.enabled` / `builderMcp.host` | `false` / `""` | Builder MCP server at `https://<host>/mcp` on its own host (no ingress path rewrite); secret key `builder-client-secret` |
| `backup.enabled` | `false` | Nightly `pg_dump` to a PVC with retention |
| `backup.image.*` / `backup.podSecurityContext` | `papaia-studio-postgres` / `70:70` | Image with `pg_dump` (16) and the account it runs as. Volumes that ignore `fsGroup` (NFS, `hostPath`) must belong to that account |
| `networkPolicy.ingressControllerPeers` | namespace `ingress-nginx` | Who may reach console, gateway, app-host |
| `networkPolicy.postgres.peers` | `[]` (any destination on the port) | Tighten to the database address |
| `networkPolicy.gatewayEgress` | HTTPS to any destination | Replace with IdP, LLM backends and connectors |
| `internalTls.enabled` / `internalTls.secrets.*` | `false` / `""` | Internal TLS from the suite PKI (ADR-0073): one Secret per service in the contract's file layout (`ca.crt`, `tls.*`, `client.*`) for `gateway`, `controlPlane`, `appHost`. The control plane serves TLS 1.3 and admits gateway and app-host by client certificate; the gateway serves its STS keys on port 8081. Add `verify-full` to the database URLs in `existingSecret` yourself |

Config files passed through `governance.configFiles` are rendered into a ConfigMap; a checksum
annotation restarts the control plane when they change.

## Validation

```bash
deploy/scripts/validate.sh helm
```

runs `helm lint --strict` and `helm template` for [ci/default-values.yaml](ci/default-values.yaml),
[ci/full-values.yaml](ci/full-values.yaml) and [ci/ha-values.yaml](ci/ha-values.yaml) (three replicas, every 0.2 option) in the `alpine/helm` container and checks the
rendered manifests with `kubeconform -strict`.

## Licence

MIT. Copyright Fidonis GmbH and contributors.
