# Configuration reference

papaia Studio is configured through environment variables prefixed `PAPAIA_STUDIO_` (runtime settings,
secrets) and YAML files applied with `papaia-studio admin apply` (presets, connector catalog, LLM
catalog, role mapping — config-as-code, OPS-06).

Each component reads only the variables listed for it here; the services' settings models are
the source of truth. `deploy/tests/test_env_consumers.py` derives the names every component reads
from its source and fails when the Compose files or the Helm chart set a `PAPAIA_STUDIO_*` variable
that no component reads ([ADR-0018](../adr/0018-integration-contract-alignment.md)).

Conventions: secrets can be passed as `<NAME>_FILE` pointing to a mounted file instead of the
value. Durations are in seconds unless stated. Booleans are `true`/`false`.

## Shared

| Variable | Component(s) | Default | Description |
|---|---|---|---|
| `PAPAIA_STUDIO_PUBLIC_URL` | gateway, console, app-host, builder-mcp | — (required; the papAIa add-on's install takes the core's host `studio`, `STUDIO_HOST`) | Shell origin, e.g. `https://tools.example.com`. Also the `iss` of every gateway STS token and principal assertion |
| `PAPAIA_STUDIO_USERCONTENT_URL` | console, gateway (and the reverse proxy) | — (required standalone; optional in the papAIa add-on, empty = `https://apps.<base domain>`) | User-content origin; a separate registrable domain is recommended, never the shell origin. The gateway derives the same app origin as the console and refuses every write whose `Origin` is that origin, a host below it or `null` (security event `app_origin_write`) |
| `PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN` | `papaia-studio-doctor` (papAIa add-on action `doctor`) | add-on: `https://nginx-proxy-manager:443`; empty = public names | Edge proxy the doctor connects to when it reads the cookies of the platform hosts (`studio_app_domain`, [app domain](app-domain.md)); `Host` and TLS name stay public |
| `PAPAIA_STUDIO_DOCTOR_CONSOLE_ORIGIN` | `papaia-studio-doctor` (papAIa add-on action `doctor`) | `http://papaia-studio-console:8080` | Console the doctor asks for `HEAD /assets/<entry>` of the gateway's console manifest (`studio_console_manifest`, ADR-0084); any answer but `200` means gateway and console images come from different builds |
| `PAPAIA_STUDIO_CORE_APP_DOMAIN` | console, gateway, doctor (papAIa add-on) | the core's `INGRESS_APP_DOMAIN`, else empty | The core's second domain for apps; when set, the app origin is `https://<domain>` with the port of the studio URL |
| `PAPAIA_STUDIO_DATABASE_URL` | gateway | — (required) | PostgreSQL DSN of the gateway role. The gateway keeps everything in memory without it (development only, logged as a warning). Several hosts (`postgresql://u:p@db-a:5432,db-b:5432/db`) prefer the writable one (`target_session_attrs=read-write` unless set). The control plane uses `PAPAIA_STUDIO_CP_DATABASE_URL`. Under `kritis` it must carry `sslmode=verify-full` (with `sslrootcert=` naming the CA bundle) (ADR-0073) |
| `PAPAIA_STUDIO_METRICS_TOKEN` | gateway, app-host, builder-mcp | — | Bearer token that reads `/metrics` ([ADR-0069](../adr/0069-metrics-slo-and-tracing.md)); without it these services answer `404` on `/metrics` (control plane: `PAPAIA_STUDIO_CP_METRICS_TOKEN`, which Compose and the add-on fill from this variable) |
| `PAPAIA_STUDIO_SECURITY_PROFILE` | gateway, app-host, builder-mcp | `PAPAIA_SECURITY_PROFILE`, else `standard` | `standard` or `kritis` ([ADR-0068](../adr/0068-security-profile-kritis.md)). Under `kritis` a service refuses to start while a setting weakens it and names every such setting; never weaker than the platform-wide `PAPAIA_SECURITY_PROFILE` (control plane: `PAPAIA_STUDIO_CP_SECURITY_PROFILE`) |
| `PAPAIA_STUDIO_LOG_LEVEL` | gateway, app-host, demo-connector | `info` | `debug`, `info`, `warning`, `error` (control plane: `PAPAIA_STUDIO_CP_LOG_LEVEL`) |
| `PAPAIA_STUDIO_LOG_FORMAT` | gateway, app-host, demo-connector | `json` | `json` or `text` (text only for development) |
| `PAPAIA_STUDIO_DRAIN_DELAY_S` | gateway, app-host, builder-mcp | `5` | Graceful drain ([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)): after the first `SIGTERM`/`SIGINT`, `/readyz` answers `503 draining` for this many seconds (0 to 60) before the listener closes. A second signal stops at once (control plane: `PAPAIA_STUDIO_CP_DRAIN_DELAY_S`) |
| `PAPAIA_STUDIO_SHUTDOWN_TIMEOUT_S` | gateway, app-host, builder-mcp | `20` | Longest wait (1 to 300 s) for requests in flight after the listener closed. Keep `DRAIN_DELAY_S + SHUTDOWN_TIMEOUT_S` below the orchestrator's grace period (Compose `stop_grace_period`, Kubernetes `terminationGracePeriodSeconds`: 30 s) (control plane: `PAPAIA_STUDIO_CP_SHUTDOWN_TIMEOUT_S`) |
| `PAPAIA_STUDIO_TENANT_DEFAULT` | gateway | `default` | Tenant id for single-tenant deployments (control plane: `PAPAIA_STUDIO_CP_DEFAULT_TENANT`) |
| `PAPAIA_STUDIO_MODE` | gateway | `standalone` | `suite` in the papaia stack (the add-on sets it): `GET /gw/v1/admin/decisions` refuses the person filters `user_sub` and `user` with `403` and module code `STUDIO-AUDIT-001` to every caller without the `auditor` role (`papaia-auditor`), and the console hides the person field (PLT-64-A1, [ADR-0081](../adr/0081-audit-rows-through-the-kit-writer-with-correlation.md)). `standalone` keeps the filter for every governance role that reads the log |

## Identity (gateway)

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_OIDC_ISSUER` | — (required) | IdP issuer URL |
| `PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN` | — | Internal origin of the IdP (`https://keycloak:8443` in the papaia add-on). Discovery, token, key and exchange calls to the issuer's origin connect there with path and `Host` unchanged, so the gateway needs no route off the host. Origin only (no path); `http` is a `kritis` finding |
| `PAPAIA_STUDIO_OIDC_CLIENT_ID` | — (required) | Client id |
| `PAPAIA_STUDIO_OIDC_CLIENT_SECRET` | — | Client secret (use `_FILE`); without it the gateway is a public client and relies on PKCE alone |
| `PAPAIA_STUDIO_OIDC_SCOPES` | `openid profile email` | Requested scopes (`openid` is always added) |
| `PAPAIA_STUDIO_OIDC_POST_LOGOUT_REDIRECT_URL` | — | `post_logout_redirect_uri` sent with RP-initiated logout. Unset, the account menu's sign-out sends `<public URL>/_kit/signed-out` (the kit's signed-out page); the client at the IdP must allow it as a post-logout redirect (the papaia core allows `<public URL>/*`; the standalone Compose realms list `<public URL>/` and `<public URL>/_kit/signed-out`) |
| `PAPAIA_STUDIO_CLAIM_GROUPS` | `groups` | Claim with group membership (dotted paths such as `realm_access.groups` work) |
| `PAPAIA_STUDIO_CLAIM_ROLES` | `roles` | Claim with roles (Keycloak: `realm_access.roles`) |
| `PAPAIA_STUDIO_CLAIM_QUALIFICATION` | `ty_qual` | Claim with the level (`Q2`, `2`), or `group:<regex>` with one capture group matched against group names (e.g. `group:^papaia-studio-q(\d)$`) |
| `PAPAIA_STUDIO_CLAIM_DEPARTMENT` | — | Claim for department (available to `from_claim: department` view bindings) |
| `PAPAIA_STUDIO_CLAIM_TENANT` | — | Claim for tenant (multi-tenant only); tokens without a valid value are refused |
| `PAPAIA_STUDIO_CLAIM_PERSON_ID` | — (add-on and standalone stack: `person_id`) | Suite-wide person id used for segregation of duties instead of the subject. It must be the IdP's user id (Keycloak: protocol mapper `oidc-usermodel-property-mapper`, property `id`), never an attribute anyone can edit, and not a personnel number. Values must be 1 to 255 printable ASCII characters without spaces or quotes; a token that carries it **and** `client_id` (a service account) is refused, so a service can never count as a person. When the claim is missing the subject is used |
| `PAPAIA_STUDIO_CLAIM_ACCOUNT_TYPE` | — | Claim with `personal`, `shared` or `service`; unknown values count as `shared` |
| `PAPAIA_STUDIO_CLAIM_DISPLAY_NAME` | `name` | Claim shown as the user's name (falls back to `preferred_username`) |
| `PAPAIA_STUDIO_CLAIM_LOCALE` | `locale` | Claim with the user's locale |
| `PAPAIA_STUDIO_CLAIM_ATTRIBUTES` | — | Comma-separated further claims copied into principal attributes (ABAC conditions) |
| `PAPAIA_STUDIO_ENTRA_GROUP_OVERAGE` | `false` | Resolve Entra group overage via Graph (`/me/getMemberObjects`); when off, an overage token yields no groups |
| `PAPAIA_STUDIO_GRAPH_BASE_URL` | `https://graph.microsoft.com/v1.0` | Graph endpoint (national clouds) |
| `PAPAIA_STUDIO_CLAIM_SUBJECT` | `sub` | Claim used as the person's stable identifier. Entra ID directly: `oid` (Entra's `sub` differs per application). Set it before the first sign-in; changing it later makes every person a new subject ([entra-id.md](../guides/entra-id.md)) |
| `PAPAIA_STUDIO_KIOSK_ACR_VALUES` | — | `acr_values` requested at sign-in on registered kiosk devices, for example a Keycloak flow with badge or smart card ([kiosk.md](../guides/kiosk.md)). Empty: normal sign-in, always fresh (`prompt=login`, `max_age=0`) |
| `PAPAIA_STUDIO_ROLE_DENYLIST` | — | Comma-separated roles never copied into STS tokens (IAM-04). The platform's own roles (`platform_admin`, `killswitch`, `reviewer` and the others of spec §6.3) and the names translated into them, such as `studio-admin` (ADR-0091), are always denied; this list *adds* IdP roles such as `global-admin` |

## Sessions and tokens (gateway)

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY` | — (required) | 32-byte key (base64) for AES-GCM encryption of stored IdP tokens |
| `PAPAIA_STUDIO_SESSION_TTL` | `28800` | Absolute session lifetime |
| `PAPAIA_STUDIO_SESSION_IDLE_TIMEOUT` | `3600` | Session ends after this much inactivity. A page that is merely open is inactive; input, calls of an app and the display view are not ([ADR-0111](../adr/0111-an-open-page-is-not-activity.md)) |
| `PAPAIA_STUDIO_STS_KEYS_DIR` | — | Directory with ES256 signing keys shared by all replicas (files `0600`). Without it keys live in memory (development only) |
| `PAPAIA_STUDIO_STS_TOKEN_TTL` | `300` | Lifetime of downstream tokens; values > 300 are rejected |
| `PAPAIA_STUDIO_STS_ROTATION_DAYS` | `30` | Key rotation period |
| `PAPAIA_STUDIO_STS_KEY_ACTIVATION_DELAY` | `3600` | A new key is published in the JWKS this long before it signs, so verifiers can cache it |
| `PAPAIA_STUDIO_CONTROL_PLANE_AUDIENCE` | `control-plane` | `aud` of the principal assertion sent to the control plane |
| `PAPAIA_STUDIO_GRANT_REFRESH_SECONDS` | `900` | CLI and builder grants re-read the person's status, groups and roles from the control plane at most this long after the last check (60–3600); an inactive person's grant is revoked ([deprovisioning.md](deprovisioning.md)) |
| `PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL` | `60` | Lifetime of the app context assertion sent to MCP servers with `token_exchange` connectors (10–60 seconds) ([context-assertion.md](../connectors/context-assertion.md)) |
| `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` | the `token_endpoint` of the issuer's discovery document | Comma-separated absolute HTTPS URLs a `token_exchange` block may use; matched exactly (scheme, host, port, path). Anything else: no request is made, the call fails with `unavailable`, security event `token_endpoint_refused` ([catalog-changes.md](catalog-changes.md)) |

There is no separate issuer setting: the STS signs with `iss = PAPAIA_STUDIO_PUBLIC_URL`. Connectors
(`PAPAIA_STUDIO_GATEWAY_ISSUER` of the demo connector) and the control plane
(`PAPAIA_STUDIO_CP_PRINCIPAL_ISSUER`) must be configured with exactly that value.

## Internal communication

| Variable | Component(s) | Default | Description |
|---|---|---|---|
| `PAPAIA_STUDIO_CONTROL_PLANE_URL` | gateway, app-host | — (required) | Internal control-plane base URL |
| `PAPAIA_STUDIO_INTERNAL_SECRET` | gateway, app-host | — | Gateway: shared secret for `/internal/v1/*` if mTLS is not used; the control plane reads the same value as `PAPAIA_STUDIO_CP_INTERNAL_SECRET`. App-host: its *own* secret (Compose: `PAPAIA_STUDIO_APP_HOST_INTERNAL_SECRET`), which opens only the kill list |
| `PAPAIA_STUDIO_INTERNAL_MTLS_CERT` / `_KEY` / `_CA` | gateway, app-host | — | mTLS client material for internal calls (control plane: `PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE=mtls_header`). The gateway presents the client certificate only on `/internal/v1`; requests it forwards to `/api/v1` carry the user's principal assertion and no certificate, so a TLS terminator in front of the control plane must accept `/api/v1` without a client certificate |
| `PAPAIA_STUDIO_INTERNAL_LISTENER_PORT` | gateway | — | Second listener for the control plane (ADR-0073): answers only `/.well-known/jwks.json`, `/healthz` and `/readyz` and ignores forwarding headers. The add-on uses `8081` |
| `PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT` / `_KEY` | gateway | — | Server certificate (with chain) and key of the internal listener from the suite PKI (`docs/contracts/platform-pki.md`); set, it speaks TLS 1.3 only. Required under `kritis` when the listener is open |
| `PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL` | gateway, app-host | `1` | Seconds between kill-switch version polls (spec §6.5); at most `2` |
| `PAPAIA_STUDIO_KILLSWITCH_MAX_STALENESS` | gateway | `10` | Without a successful poll for this long the gateway refuses calls (fail closed, `503`) |
| `PAPAIA_STUDIO_RELEASE_CACHE_TTL` | gateway | `15` | Cache lifetime of resolved releases and policy bundles, at most 15 s (a revoked share must end access within 60 s, spec S-13; a higher value stops the gateway at start-up); any policy change on the control plane, including a share taking effect or being revoked, clears it at the next poll |

## Logging and privacy

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_PSEUDONYM_KEY` | — (required) | HMAC key for gateway access-log pseudonyms (separate secret; trail keys belong to the control plane) |
| `PAPAIA_STUDIO_SYSLOG_TARGET` | — | `udp://host:514` or `tcp+tls://host:6514` for RFC 5424 export |
| `PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT` | — | OpenTelemetry logs/metrics endpoint |
| `PAPAIA_STUDIO_MIN_GROUP_SIZE` | `5` | Default k (gateway, demo connector); presets may override upwards only |
| `PAPAIA_STUDIO_PSEUDONYM_KEY_ID` | `k1` | Identifier of the pseudonym key, written next to every pseudonym (key rotation) |
| `PAPAIA_STUDIO_DENY_BURST_THRESHOLD` | `20` | Denials of one user in one app within the window that raise a `deny_burst` security event |
| `PAPAIA_STUDIO_DENY_BURST_WINDOW` | `60` | Window for the deny-burst detection |
| `PAPAIA_STUDIO_AUDIT_CLIENT_DIR` | — (rows wait) | Absolute folder with the audit client certificate the core issues for the source `papaia-studio` from the ingest CA of `papaia-audit`: `client.crt`, `client.key` and `ca.crt` (that CA, which the server is checked against). The gateway writes one `papaia.audit/1` row per write, send, delete and refused connection call into `gateway.audit_outbox` and delivers it over mutual TLS ([ADR-0081](../adr/0081-audit-rows-through-the-kit-writer-with-correlation.md)). The files are read at each delivery and again when one changes; while they are missing or unusable the rows wait in the outbox and the gateway runs on. `papaia-audit` takes no certificate of the suite PKI. Unset: nothing is delivered. Needs `PAPAIA_STUDIO_DATABASE_URL` |
| `PAPAIA_STUDIO_AUDIT_INGEST_URL` | `https://papaia-audit:8443/v1/ingest` with the folder | `https` ingest of `papaia-audit`, without user information, query or fragment. Needs `PAPAIA_STUDIO_AUDIT_CLIENT_DIR` |

## Storage

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_BUNDLE_STORAGE` | `filesystem` | App-host. Only `filesystem` is implemented in release 0.1; `s3` fails at start-up |
| `PAPAIA_STUDIO_BUNDLE_PATH` | `/var/lib/papaia-studio/bundles` | App-host bundle directory, the same volume the control plane writes as `PAPAIA_STUDIO_CP_BUNDLE_ROOT` (layout `<tenant>/<sha256>/`) |
| `PAPAIA_STUDIO_DATABASE_STATEMENT_TIMEOUT_MS` | `30000` | Gateway. `statement_timeout` of every pooled session (1 s to 1 h) ([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)) |
| `PAPAIA_STUDIO_DATABASE_LOCK_TIMEOUT_MS` | `5000` | Gateway. `lock_timeout` of every pooled session, including app-store DDL; may not exceed the statement timeout |
| `PAPAIA_STUDIO_DATABASE_CONNECT_DEADLINE_S` | `120` | Gateway. How long the first connection is retried (jittered backoff 0.5 to 10 s) while the database restarts or fails over; a refused login is not retried |
| `PAPAIA_STUDIO_DATABASE_MIGRATION_LOCK_TIMEOUT_MS` | `5000` | Gateway. Lock wait of a migration step; a step that waits longer is rolled back and retried |
| `PAPAIA_STUDIO_DATABASE_MIGRATION_STATEMENT_TIMEOUT_MS` | `1800000` | Gateway. Statement limit of migrations and the longest wait for another replica's migration |
| `PAPAIA_STUDIO_DATABASE_MIGRATION_ATTEMPTS` | `5` | Gateway. Attempts (1 to 20) before the start is refused with the step's number |
| `PAPAIA_STUDIO_REDIS_URL` | — | Gateway. Redis for rate limits; in-memory buckets if unset (single replica only) and while Redis is unreachable |

## Gateway runtime

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_LISTEN_HOST` / `PAPAIA_STUDIO_LISTEN_PORT` | `0.0.0.0` / `8080` | Listen address; TLS terminates at the reverse proxy |
| `PAPAIA_STUDIO_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies whose `X-Forwarded-For` the gateway believes (addresses, networks or `*`). Per-client rate limits (device sign-in) need the real client address: set it to the reverse proxy's address or network. Compose and Helm set `*` because only the proxy (and platform components) can reach the gateway there, and the bundled Caddy overwrites `X-Forwarded-For`; the papaia add-on sets the app network's subnet (`PAPAIA_STUDIO_NET_SUBNET`) |
| `PAPAIA_STUDIO_RATE_LIMIT_USER_PER_SECOND` / `_USER_BURST` | `20` / `40` | Token bucket per user and app |
| `PAPAIA_STUDIO_RATE_LIMIT_APP_PER_SECOND` / `_APP_BURST` | `200` / `400` | Token bucket per app (all users) |
| `PAPAIA_STUDIO_OVERLOAD_MAX_IN_FLIGHT` | `512` | Global overload guard ([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)): while this many requests are in flight on one replica, a new one is answered `429` (`rate_limited`, reason `overloaded`) with `Retry-After`, before it touches the database. `0` disables the bound. Health probes, metrics, the published keys and sign-out are never shed |
| `PAPAIA_STUDIO_OVERLOAD_MAX_DB_WAITING` | `32` | Shed as well while more requests wait for a database connection of the pool; `0` disables |
| `PAPAIA_STUDIO_OVERLOAD_RETRY_AFTER_S` | `5` | `Retry-After` of a shed request (1 to 60 s) |
| `PAPAIA_STUDIO_RPC_MAX_BODY_BYTES` | `1100000` | Largest SDK request; larger ones get `413` |
| `PAPAIA_STUDIO_PROXY_MAX_BODY_BYTES` | `10485760` | Largest request forwarded to the control-plane API (`/api/v1/*`) |
| `PAPAIA_STUDIO_CONNECTOR_TIMEOUT` | `30` | Timeout of connector calls (a connector may set its own) |
| `PAPAIA_STUDIO_LLM_MAX_TOKENS` | `4096` | Upper bound for `max_tokens` of one LLM request |
| `PAPAIA_STUDIO_LLM_TIMEOUT` | `120` | Timeout of LLM backend calls |
| `PAPAIA_STUDIO_SPEECH_MODEL` | — (speech not set up) | Alias of the tenant's model catalog that recognises speech ([ADR-0090](../adr/0090-voice-commands-and-dictation.md)). Its backends serve `POST {base_url}/audio/transcriptions` (multipart: `file`, `model`, `language`, `response_format=json`) and are chosen like those of `llm.chat`: location and class of the backend, bounded by the platform catalog, for the class of the app frame joined with the class of the permission `media:speech`. The groups of the alias, switches on its `llm:` scope, the token budgets, `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` and the `PAPAIA_STUDIO_LLM_TLS_*` settings apply. Without a usage report, 50 tokens per second of speech are booked, for the stated length or, when that is shorter, for one second per 4 kB. Unset, or an alias the catalog does not have: `POST /gw/v1/speech` answers `speech_not_set_up` and apps offer typing. The gateway neither stores nor logs recording and text; what the backend keeps is up to its operator |
| `PAPAIA_STUDIO_SPEECH_MAX_BYTES` | `1048576` | Largest recording (64 KiB to 10 MiB); larger ones get `413`. A recording is at most 60 seconds long, checked where the file names its length. The value also sets how many recordings wait for the model at a time: 96 MiB divided by three times this size, at least 2, and at most two per session; more get `429` |
| `PAPAIA_STUDIO_SPEECH_TIMEOUT` | `60` | Longest recognition in seconds, from the request to the complete answer (at most 300) |
| `PAPAIA_STUDIO_FILE_MAX_BYTES` | `20971520` | Largest file a person picks in an app (1 KiB to 64 MiB, [ADR-0117](../adr/0117-file-attachments-checked-by-content-and-scanned.md)); larger ones get `413` with `file_too_large`. The reverse proxy must let the upload through: the shipped Caddy allows 25 MB below `/gw/`; set an Ingress body limit (`proxy-body-size`) at least as large |
| `PAPAIA_STUDIO_CLAMAV_URL` | — (no scanner) | clamd that scans every picked file before it is stored (`host:port`, `tcp://host:port`, `[v6]:port`; INSTREAM). Unset: a file is taken after the content checks alone; with the security profile `kritis` no file is taken (`file_scanner_required`). Set but not reachable, or an error answer: the file is refused (`file_scanner_unavailable`, fail closed). A finding refuses the file, stores nothing and records the security event `file_infected`. clamd speaks plain TCP: keep it on an internal network without a published port that only the gateway shares (`deploy/compose/docker-compose.clamav.yml`; in Kubernetes a NetworkPolicy). Where the link crosses a network that is not trusted, `tls://host:port` connects with TLS to a terminating proxy in front of clamd (for example stunnel). clamd's `StreamMaxLength`, `MaxFileSize` and `MaxScanSize` must be at least `PAPAIA_STUDIO_FILE_MAX_BYTES`, with `AlertExceedsMax` on; a file above clamd's stream limit is refused as `file_too_large` |
| `PAPAIA_STUDIO_CLAMAV_TIMEOUT` | `60` | Longest scan in seconds, from connecting to the answer (at most 300); a timeout refuses the file |
| `PAPAIA_STUDIO_CLAMAV_TLS_CA_FILE`, `PAPAIA_STUDIO_CLAMAV_TLS_CLIENT_CERT`, `PAPAIA_STUDIO_CLAMAV_TLS_CLIENT_KEY` | — (system CAs, no client certificate) | CA bundle and optional client certificate with key for a `tls://` scanner address; hostname and chain are always checked, `kritis` requires TLS 1.3 |
| `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` | `8192` | Longest answer when a model reads a document (1024 to 131072, [ADR-0103](../adr/0103-documents-read-by-a-model-and-checked-by-rules.md)): the copied text of all pages and the values. An answer that reaches it is refused as a whole (`document_too_long`). `PAPAIA_STUDIO_LLM_MAX_TOKENS` does not apply |
| `PAPAIA_STUDIO_DOCUMENT_TIMEOUT` | `120` | Longest reading in seconds (at most 125; the shell gives up after 130). At most two documents per session and three per process are read at a time; more get `rate_limited` |
| `PAPAIA_STUDIO_LLM_TLS_CA_FILE` | — (system CAs) | CA bundle that verifies the language-model backends and the builder model ([ADR-0068](../adr/0068-security-profile-kritis.md)); hostname and chain are always checked |
| `PAPAIA_STUDIO_LLM_TLS_CLIENT_CERT` / `_CLIENT_KEY` | — | Client certificate and key the gateway presents to the model backends (mTLS); set both or neither. Missing files refuse the start |
| `PAPAIA_STUDIO_SIEM_TLS_CA_FILE` / `_CLIENT_CERT` / `_CLIENT_KEY` | — (system CAs) | CA bundle and client certificate with key of the SIEM links: syslog over `tcp+tls://` and the OTLP endpoint ([ADR-0068](../adr/0068-security-profile-kritis.md)); TLS 1.3 at least under `kritis` |
| `PAPAIA_STUDIO_LLM_TLS_MIN_VERSION` | `1.2` | Lowest TLS version towards the model backends, `1.2` or `1.3`; under the security profile `kritis` always `1.3` (an explicit `1.2` refuses the start) |
| `PAPAIA_STUDIO_EXPORT_MAX_ROWS` | `50000` | Rows per export; more are cut and the export is marked as truncated |
| `PAPAIA_STUDIO_EXPORT_TTL` | `300` | Lifetime of a one-time export download |
| `PAPAIA_STUDIO_STORE_RETENTION_INTERVAL` | `3600` | How often rows older than an app's `retention_days` are deleted |
| `PAPAIA_STUDIO_STORE_ERASURE_ROLE` | `papaia_studio_control_plane` | Database role that receives `USAGE`, `SELECT` and `DELETE` on every app-store schema, so that GDPR subject requests (Art. 15, 17) reach app data. Ignored if the role does not exist or is the gateway's own role |
| `PAPAIA_STUDIO_USAGE_REPORT_INTERVAL` | `900` | Seconds between daily-usage reports to the control plane (inactivity detection, k-anonymous usage). Counters hold pseudonyms only and are kept three days |
| `PAPAIA_STUDIO_EGRESS_ENABLED` | `false` | Deliver `egress.send` to allowlisted workflow webhooks (ADR-0020). In the papaia stack apps reach a Flow the platform catalog lists also while this is unset; an explicit `false` closes that way too (ADR-0091). Mail needs `PAPAIA_STUDIO_EGRESS_MAIL_ENABLED` in addition (ADR-0043); web search is refused |
| `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` | — | Optional comma-separated host names or `*.domain` patterns. When set, connector URLs, data-source hosts, REST bases, LLM backends and egress targets outside the list are refused at call time (`unavailable`, security event `outbound_host_refused`). Unset: only link-local, metadata, multicast and unspecified addresses are refused |
| `PAPAIA_STUDIO_FILE_SOURCES_DIR` | — (Compose: `/var/lib/papaia-studio/file-sources`) | Read-only directory of file-backed data views (DATEV exports); data-source paths are relative to it, `..` and absolute paths are refused ([datev-csv-pattern.md](../guides/datev-csv-pattern.md)). Compose mounts `PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR` there |
| `PAPAIA_STUDIO_HALT_DIR` | — (papaia add-on: `/run/papaia-halt`) | Read-only folder with the platform's `halt.json` (platform emergency halt) and `write-lock.json` (platform update). While the halt is active the gateway refuses every write, send, delete, model call and flow start (`STUDIO-HALT-002`); an unreadable file or a missing folder counts as active. While the core holds the write lock of an update, the gateway refuses what changes, sends or starts something (`STUDIO-HALT-003`, `503` with `Retry-After: 60`); reading, signing in, model calls and setting an emergency stop go on, and mails wait ([ADR-0100](../adr/0100-platform-updates-and-complete-erasure.md)). Unset: neither halt nor lock (stand-alone operation) |
| `PAPAIA_STUDIO_CONSOLE_MANIFEST` | `/usr/share/papaia-studio/console-manifest.json` | Vite manifest of the console build of the same commit; the gateway image carries it. It names the entry script and stylesheets of every console document the gateway renders in the kit frame (ADR-0084). The gateway does not start without a valid one; the add-on action `doctor` (check `studio_console_manifest`) reports a console image that does not serve the entry it names |
| `PAPAIA_STUDIO_CONSOLE_ROUTES` | `/usr/share/papaia-studio/console-routes.json` | Route table of the same console build (`dist/routes.json`); the gateway image carries it. It names title and breadcrumb of every console page in German and English, which the gateway renders into the first byte (UXB-P11, ADR-0084). The gateway does not start without a valid one |
| `PAPAIA_STUDIO_PLATFORM_CATALOG` | — (papaia add-on: `/run/papaia/platform/services.json`) | The platform catalog, mounted read-only: module switcher, module names and brand of the console frame, links to Flow and Data (ADR-0091), read by the kit's reader (last valid state). Unset (standalone, Helm): no switcher entries, brand from `PAPAIA_STUDIO_INSTALLATION_NAME` |
| `PAPAIA_STUDIO_POWERBI_BASE_URL` | `https://api.powerbi.com` | REST base for `kind: powerbi` data sources (sovereign clouds, tests) ([power-bi.md](../connectors/power-bi.md)) |
| `PAPAIA_STUDIO_KNOWLEDGE_MAP_URL` | — | REST base of the papaia knowledge map for the builder hint "where data for this purpose lives"; empty: hints off ([knowledge-map.md](../governance/knowledge-map.md)) |
| `PAPAIA_STUDIO_TASK_SOURCE_ENABLED` | `false` (papaia add-on: `true`) | Answer `GET /api/v1/me/tasks` and `/summary` for other modules with the person's exchanged token (channel `tasks`, ADR-0066). `flow-console` also reads the list of the person's apps (id, name, description); every other route answers 403 (ADR-0091) |
| `PAPAIA_STUDIO_TASK_SOURCE_ISSUER` / `_JWKS_URL` | sign-in issuer / discovery | Issuer and keys of the exchanged tokens |
| `PAPAIA_STUDIO_TASK_SOURCE_AUDIENCE` | `papaia-studio` | The one audience such a token must carry |
| `PAPAIA_STUDIO_TASK_SOURCE_CALLERS` | `papaia-me,flow-console,papaia-studio-gateway,papaia-work` | Allowed `azp` values, comma separated. What a caller reaches is fixed (ADR-0091); a client added here reads the two task routes only |
| `PAPAIA_STUDIO_TASK_SOURCE_MAX_TOKEN_LIFETIME` | `300` | Longest accepted token lifetime in seconds (60–3600) |
| `PAPAIA_STUDIO_TASK_SOURCE_RATE_PER_MINUTE` | `120` | Calls per person and minute on the task routes |
| `PAPAIA_STUDIO_PLATFORM_SERVICES_FILE` | — | Platform catalog rendered by the core (`<PAPAIA_CONFIG_DIR>/platform/services.json`, mounted read-only), read with the shared contract package. "Meine Aufgaben" (`GET /gw/v1/me/tasks`) reads Flow, Data and every module with the task routes where it lists them (address, audience, state, interface address). Unset: `PAPAIA_STUDIO_PLATFORM_CATALOG`; neither set or no file: Studio's own tasks only, without a hint |
| `PAPAIA_STUDIO_FLOW_TASKS_ENABLED` | unset | In the papaia stack leave this and the `FLOW_*` and `DATA_*` addresses unset: the gateway takes Flow and Data from the platform catalog (ADR-0091). Set, these settings win; an explicit `false` keeps a listed Flow unused. `true`: merge the person's tasks of Flow and Data into "Meine Aufgaben" through the shared collector (ADR-0066, PLT-81) and let Studio apps serve Flow steps. Needs the five settings below; the token endpoint, client id and secret also serve the exchange for the audience `papaia-data`. A module the catalog lists as stopped, or that does not answer, is named in a hint line |
| `PAPAIA_STUDIO_FLOW_URL` | — | API base of the workflow module (serves `GET /api/v1/me/tasks` in `papaia.task-item/1`) |
| `PAPAIA_STUDIO_FLOW_CONSOLE_URL` | — | https base of the workflow module's console; item links are paths below it |
| `PAPAIA_STUDIO_FLOW_AUDIENCE` | `flow` | Audience the person's IdP token is exchanged for (RFC 8693) |
| `PAPAIA_STUDIO_FLOW_TOKEN_ENDPOINT` | — | https token endpoint of that exchange; must pass `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` |
| `PAPAIA_STUDIO_FLOW_CLIENT_ID` | — | Client id of the gateway at the token endpoint |
| `PAPAIA_STUDIO_FLOW_CLIENT_SECRET_REF` | — | `env:PAPAIA_STUDIO_SECRET_<NAME>` or `file:/path` of the client secret |
| `PAPAIA_STUDIO_DATA_HANDOVER_ENABLED` | `false` | Accept handovers from papaia Data (`POST /api/v1/handover`, landing page `/handover/{id}`, S-15). Needs `PAPAIA_STUDIO_DATA_URL` and the three exchange settings below |
| `PAPAIA_STUDIO_DATA_HANDOVER_ISSUER` | sign-in issuer | Issuer (`iss`) of the handover tokens |
| `PAPAIA_STUDIO_DATA_HANDOVER_JWKS_URL` | from discovery | JWKS of that issuer |
| `PAPAIA_STUDIO_DATA_HANDOVER_AUDIENCE` | `papaia-studio` | The one audience a handover token must carry; tokens with a `client_id` (service identities) and lifetimes above 300 s are refused |
| `PAPAIA_STUDIO_DATA_HANDOVER_PARTIES` | `papaia-data-ui` | Clients (`azp`) that may send a handover or a build request (`POST /api/v1/build-requests`), comma separated; Data's backend client (`PAPAIA_STUDIO_DATA_AUDIENCE`) is refused at start |
| `PAPAIA_STUDIO_DATA_URL` | — (papaia stack: from the platform catalog, ADR-0091) | API base of papaia Data; the landing page asks `GET /api/v1/analyses/{id}/versions/{v}` there as the person. With the three exchange settings below, dashboards read bound metric versions there as the viewing person (`POST /api/v1/metrics/{id}/versions/{v}/query`, S-16), also without handovers |
| `PAPAIA_STUDIO_DATA_AUDIENCE` | `papaia-data` | Audience the person's session token is exchanged for (RFC 8693) |
| `PAPAIA_STUDIO_DATA_TOKEN_ENDPOINT` | — | https token endpoint of that exchange; must pass `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` |
| `PAPAIA_STUDIO_DATA_CLIENT_ID` | — | Client id of the gateway at the token endpoint |
| `PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF` | — | `env:PAPAIA_STUDIO_SECRET_<NAME>` or `file:/path` of the client secret |
| `PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX` | `internal` | Highest data class of Data figures an app may export (`STUDIO-DATA-004` above it); set the same value as `DATA_EXPORT_CLASS_MAX` in papaia Data |
| `PAPAIA_STUDIO_DATA_CONSOLE_URL` | — | https console of papaia Data; a person without build right who opens a landing page gets the way back `<url>/analyses/{id}/versions/{v}` from `from=` |
| `PAPAIA_STUDIO_EGRESS_TIMEOUT` | `10` | Timeout of one webhook delivery; redirects are never followed |
| `PAPAIA_STUDIO_SECRETS_DIR` | — | Directory from which `file:` secret references in the policy bundle may be read |
| `PAPAIA_STUDIO_SECRET_*` | — | Credentials referenced from the policy bundle as `env:PAPAIA_STUDIO_SECRET_<NAME>` (connector token-exchange client secrets, data-view DSNs, LLM API keys). Other variables cannot be referenced |

### Outbound mail (ADR-0043)

See [outbound-mail-and-workflows.md](../guides/outbound-mail-and-workflows.md).

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_EGRESS_MAIL_ENABLED` | `false` | Deliver `egress.send("mail", …)` to administrator-defined mail targets; when false, sends fail with `egress_mail_disabled` |
| `PAPAIA_STUDIO_SMTP_HOST` | — | Submission server; mail stays off without it |
| `PAPAIA_STUDIO_SMTP_PORT` | `587` | Submission port |
| `PAPAIA_STUDIO_SMTP_STARTTLS` | `true` | Upgrade the connection with STARTTLS; `false` only together with implicit TLS (port 465) or for a development relay |
| `PAPAIA_STUDIO_SMTP_TLS` | — | `implicit` for TLS from the first byte (port 465); empty: STARTTLS as above |
| `PAPAIA_STUDIO_SMTP_USERNAME` | — | Login at the relay |
| `PAPAIA_STUDIO_SMTP_PASSWORD_REF` | — | Secret reference of the password, for example `env:PAPAIA_STUDIO_SECRET_SMTP`. Compose and Helm fill `PAPAIA_STUDIO_SECRET_SMTP` from `PAPAIA_STUDIO_SMTP_PASSWORD` or the chart secret |
| `PAPAIA_STUDIO_SMTP_FROM` | — | Fixed sender address of every mail; mail stays off without it |
| `PAPAIA_STUDIO_SMTP_CA_FILE` | — | CA bundle (PEM) that signs the relay's certificate when it is not in the system store (company CA, the test relay's CA). The certificate and host name are always validated. Helm: `mail.caConfigMap` |
| `PAPAIA_STUDIO_NOTICE_MAIL_ENABLED` | `false` | Deliver notices the control plane composed (works-council digest, ADR-0056) through the relay above; independent of `PAPAIA_STUDIO_EGRESS_MAIL_ENABLED`, needs `SMTP_HOST` and `SMTP_FROM`. Compose and the add-on set it from `PAPAIA_STUDIO_WC_DIGEST_ENABLED`, Helm from `mail.worksCouncilDigest.enabled` |
| `PAPAIA_STUDIO_NOTICE_MAIL_INTERVAL` | `60` | Seconds between checks for composed notices (5–3600) |
| `PAPAIA_STUDIO_APP_CATALOG_FETCH_ENABLED` | `true` | Fetch remote app catalogs that are due ([ADR-0120](../adr/0120-signed-remote-app-catalogs-fetched-by-the-gateway.md)): https only, under `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`, no redirects, no private addresses unless the source allows them. Off: catalogs are only imported as files |
| `PAPAIA_STUDIO_APP_CATALOG_FETCH_INTERVAL` | `60` | Seconds between checks for due app catalogs (10–3600) |

### Share and review notices (S-14 no. 5, 6; ADR-0080)

| Variable | Default | Meaning |
|---|---|---|
| `PAPAIA_STUDIO_SHARE_NOTICES_ENABLED` | `false` | Deliver review results and "shared with you" notices by each person's preference; checked every `PAPAIA_STUDIO_NOTICE_MAIL_INTERVAL` and right after a review decision |
| `PAPAIA_STUDIO_INSTALLATION_NAME` | – (frame: `papaia Studio`) | Sender name of every mail and name in the footer (required when enabled); without a platform catalog also the brand of the console frame (first 60 characters, ADR-0084) |
| `PAPAIA_STUDIO_NOTIFY_LOCALE` | `de` | Language of the notices (`de`, `en`); `prefs` carries no language |
| `PAPAIA_STUDIO_ME_URL` | – | Mein Bereich (`https://`); every mail links `<url>/notifications` (required when enabled) |
| `PAPAIA_STUDIO_PREFS_URL` | – | Core preference store, for example `http://prefs:8080` (required when enabled) |
| `PAPAIA_STUDIO_NOTIFY_TOKEN_ENDPOINT` | – | Token endpoint of the service account (`https://`, required when enabled); must pass `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST`, otherwise the secret is never sent |
| `PAPAIA_STUDIO_NOTIFY_CLIENT_ID` | `svc-studio-notify` | Service account with role `prefs-read`, audience `papaia-prefs` |
| `PAPAIA_STUDIO_NOTIFY_CLIENT_SECRET_REF` | – | `env:PAPAIA_STUDIO_SECRET_<NAME>` or `file:/path` of its secret (required when enabled) |
| `PAPAIA_STUDIO_ASSIST_HOOK_URL` | – | `http://assist-api:8080/hooks/studio`; unset: the chat window is no channel |
| `PAPAIA_STUDIO_ASSIST_HOOK_SECRET` | – | Studio's own hint key (base64, at least 32 bytes, optional `whsec_`), the same as `ASSIST_STUDIO_NOTICE_SECRET` of assist-api |
| `PAPAIA_STUDIO_PEOPLE_URL` | – | `papaia-people` group lookup; unset (until MN-16 passed) groups get only the task entry "App ansehen" |
| `PAPAIA_STUDIO_PEOPLE_AUDIENCE` | `papaia-people` | Audience the deciding person's token is exchanged for |
| `PAPAIA_STUDIO_PEOPLE_TOKEN_ENDPOINT`, `PAPAIA_STUDIO_PEOPLE_CLIENT_ID`, `PAPAIA_STUDIO_PEOPLE_CLIENT_SECRET_REF` | – | That exchange; the endpoint must pass `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` |

Mail uses the relay of "Outbound mail" (`SMTP_HOST`, `SMTP_FROM`) and goes only to the address the
identity provider verified for the person, known from their own sign-ins since the gateway
started; without one the fallback channel is used.

### Information flow (ADR-0020)

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_IFC_BASELINE_CLEARANCE` | `internal` | Clearance of every member when neither the catalog nor explicit `clearances` in the policy bundle raise it (`public` or `internal`) |
| `PAPAIA_STUDIO_IFC_REQUIRE_FRAMES` | `true` | Refuse SDK calls without a frame token. The console creates one frame per app iframe (ADR-0030); set `false` only for older shells or scripts that call `/gw/v1/rpc` directly |
| `PAPAIA_STUDIO_IFC_IMPLICIT_FRAME_TTL` | `2592000` | Seconds an implicit (person x release) frame keeps its label after the last call |
| `PAPAIA_STUDIO_DECISION_LOG_RETENTION_DAYS` | `180` | Retention of the pseudonymous decision log |
| `PAPAIA_STUDIO_VOLUME_USER_DAILY_ROWS` | `100000` | Rows one person may read through one app per day (`0` disables) |
| `PAPAIA_STUDIO_VOLUME_APP_DAILY_ROWS` | `1000000` | Rows all people together may read through one app per day (`0` disables) |
| `PAPAIA_STUDIO_VOLUME_ANOMALY_FACTOR` | `10` | A day with this many times the 7-day average raises `anomaly.volume` |
| `PAPAIA_STUDIO_VOLUME_ANOMALY_MIN_ROWS` | `5000` | Days below this count never raise an anomaly |
| `PAPAIA_STUDIO_VOLUME_AUTO_FREEZE` | `false` | Freeze the app on an anomaly until an administrator lifts it |

### Device sign-in, channels and builder chat (ADR-0021)

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_OAUTH_DEVICE_CODE_TTL` | `600` | Lifetime of a device code |
| `PAPAIA_STUDIO_OAUTH_POLL_INTERVAL` | `5` | Minimum polling interval of CLI and builder clients |
| `PAPAIA_STUDIO_OAUTH_ACCESS_TOKEN_TTL` | `900` | Lifetime of CLI and builder access tokens |
| `PAPAIA_STUDIO_OAUTH_GRANT_MAX_AGE` | `43200` | Absolute lifetime of a device sign-in (refresh tokens included) |
| `PAPAIA_STUDIO_OAUTH_DEVICE_RATE_PER_MINUTE` | `10` | Device sign-ins started per client address and minute |
| `PAPAIA_STUDIO_OAUTH_API_AUDIENCE` | `papaia-studio-api` | Audience of tokens accepted on `/api/v1` |
| `PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET` (`_FILE`) | — | Secret of the builder MCP server (`papaia-studio-builder-mcp`); unset disables introspection and token exchange for it |
| `PAPAIA_STUDIO_BUILDER_RESOURCE_URL` | `<public URL>/builder/mcp` | Public address of the builder MCP server and audience of its tokens. Gateway and builder server must name the same one; the Helm chart sets it on both, because the server has its own host there |
| `PAPAIA_STUDIO_STEP_UP_MAX_AGE` | `900` | Seconds since the last interactive sign-in for the step-up routes (`papaia_studio_core.channels.STEP_UP_RULES`: promote, roll back, approve, lifting kill switches and freezes, owners, catalog and settings changes, qualifications, subject requests). The control plane repeats the check (`PAPAIA_STUDIO_CP_STEP_UP_MAX_AGE`) |
| `PAPAIA_STUDIO_BUILDER_LLM_ALIAS` | — | Alias of the tenant's LLM catalog for the builder chat and `/gw/v1/builder/screens`; routed like an app's `llm.chat` for data up to `internal` (location and class clearance under the preset). Takes precedence over the URL when the tenant's catalog has the alias |
| `PAPAIA_STUDIO_BUILDER_LLM_URL` | — | Chat completions compatible endpoint (full URL ending in `/chat/completions`) used when no alias applies; with neither alias nor URL the builder answers 503 `builder_unavailable`. The builder only ever sends data up to `internal` (prompt pack, SDK reference, catalog metadata, synthetic sample rows, the draft's files) |
| `PAPAIA_STUDIO_BUILDER_LLM_MODEL` | `builder` | Model name sent to that endpoint |
| `PAPAIA_STUDIO_BUILDER_LLM_API_KEY` (`_FILE`) | — | Bearer key for the endpoint |
| `PAPAIA_STUDIO_BUILDER_LLM_MAX_TOKENS` / `_TIMEOUT` | `16384` / `120` | Answer size and timeout; an answer cut off at the limit is reported as truncated, never applied |
| `PAPAIA_STUDIO_BUILDER_LLM_STRUCTURED_OUTPUT` | `auto` | `response_format` sent: `auto` tries `json_schema`, then `json_object`, then none, and remembers per endpoint what it accepts; `json_schema`, `json_object` or `off` pin one mode |
| `PAPAIA_STUDIO_BUILDER_REPAIR_ROUNDS` | `2` | Rounds (0-2) in which blocking check findings of a proposal go back to the model |
| `PAPAIA_STUDIO_BUILDER_RATE_PER_MINUTE` | `12` | Builder chat turns and screen generations per person and minute (one shared budget) |

Assistants of papaia-assist (ADR-0072, guide `docs/guides/de/assistenz-verbinden.md`):

| Variable | Default | Purpose |
|---|---|---|
| `PAPAIA_STUDIO_ASSISTANT_ENABLED` | `false` | Accept the channel `assistant` (`/gw/v1/assistant/...`); off answers 404 |
| `PAPAIA_STUDIO_ASSISTANT_ISSUER` / `_JWKS_URL` | sign-in issuer / discovery | Issuer and keys of the exchanged tokens |
| `PAPAIA_STUDIO_ASSISTANT_AUDIENCE` | `papaia-studio-assist` | The one audience an assistant's token must carry |
| `PAPAIA_STUDIO_ASSISTANT_AUTHORIZED_PARTIES` | `assist-gate` | Allowed `azp` values, comma separated |
| `PAPAIA_STUDIO_ASSISTANT_CONTEXT_ISSUER` | – | `iss` of `X-Papaia-Assist-Context`; required when enabled |
| `PAPAIA_STUDIO_ASSISTANT_CONTEXT_JWKS_URL` or `_CONTEXT_JWKS` (`_FILE`) | – | ES256 keys of the context; exactly one is required when enabled |
| `PAPAIA_STUDIO_ASSISTANT_RATE_PER_MINUTE` | `30` | Assistant calls per person and minute |
| `PAPAIA_STUDIO_ASSISTANT_DRAFTS_PER_HOUR` | `5` | Prepared drafts per person and hour (plus the builder's own limit) |
| `PAPAIA_STUDIO_ASSISTANT_GROUP_RATE_PER_MINUTE` | `10` | Answers per person and minute in group rooms with a member list (each looks up up to 100 members, ADR-0072) |

Credentials of connectors, data sources and LLM backends never travel in the policy bundle; the
bundle names them with `env:PAPAIA_STUDIO_SECRET_<NAME>` or `file:<path below PAPAIA_STUDIO_SECRETS_DIR>`
and the gateway resolves them locally (see [ADR-0016](../adr/0016-gateway-implementation-refinements.md)).

## App-host

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_SHELL_ORIGIN` | from `PAPAIA_STUDIO_PUBLIC_URL` | Value for `frame-ancestors`; `https`, or plain `http` only on loopback (`localhost`, names below `localhost`, `127.0.0.1`, `::1`) for development. Under `kritis` plain `http` refuses the start |
| `PAPAIA_STUDIO_CSP_TEMPLATE` | built-in | Tenant CSP template; `connect-src` is forced to `'none'` |
| `PAPAIA_STUDIO_CSP_TEMPLATES_FILE` | — | Per-tenant templates (JSON) |
| `PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE` | — | Kill list from a file instead of HTTP (no egress at all) |
| `PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS` | `30` | Seconds without a successful refresh before serving stops |
| `PAPAIA_STUDIO_APP_HOST_MAX_FILE_BYTES` | `10485760` | Largest file served |
| `PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA` | `false` | HTML documents are served only to an iframe (`Sec-Fetch-Dest: iframe`); a top-level load gets `404`. Set to `true` only for clients that send no fetch metadata (old browsers, some test tools) |
| `PAPAIA_STUDIO_APP_HOST_HOST` / `_PORT` | `0.0.0.0` / `8080` | Listen address |

Details: [services/app-host/README.md](../../services/app-host/README.md).

## Console

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_USERCONTENT_URL` | — (required) | App-host origin, written into the runtime `config.json` and the shell's `frame-src` |
| `PAPAIA_STUDIO_DEFAULT_LOCALE` | `de` | `de` or `en`; used when neither the person's choice, the profile nor the browser names a supported language |
| `PAPAIA_STUDIO_PUBLIC_URL` | — | When set, the entrypoint refuses a user-content origin equal to it |
| `PAPAIA_STUDIO_GATEWAY_UPSTREAM` | — (required) | `service:port` of the gateway. nginx serves the build output and the static files; every console document, `/_kit/` and the frame's sign-out go to the gateway, which renders the kit frame (ADR-0084). Helm sets the full service name |
| `PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM` | — | papaia add-on: the console also passes the gateway's and the builder MCP server's paths on |

## Demo connector

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_DEMO_AUTH_MODE` | `gateway_sts` | `gateway_sts` or `open` (development only, needs `PAPAIA_STUDIO_DEMO_DEV_MODE=true`) |
| `PAPAIA_STUDIO_GATEWAY_ISSUER` | — (required for STS) | Expected `iss`: the value of `PAPAIA_STUDIO_PUBLIC_URL` |
| `PAPAIA_STUDIO_GATEWAY_JWKS_URL` | `<issuer>/.well-known/jwks.json` | Internal URL of the gateway JWKS |
| `PAPAIA_STUDIO_DEMO_CONNECTOR_ID` / `PAPAIA_STUDIO_DEMO_AUDIENCE` | `demo` / connector id | Must match the catalog |
| `PAPAIA_STUDIO_DEMO_PUBLIC_URL` / `PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS` | see README | Resource URL and DNS-rebinding protection |
| `PAPAIA_STUDIO_DEMO_SEED` / `PAPAIA_STUDIO_DEMO_HOST` / `_PORT` | `20261114` / `0.0.0.0` / `8090` | Dataset seed and listen address |

Details: [services/demo-connector/README.md](../../services/demo-connector/README.md).

## Builder MCP server

`PAPAIA_STUDIO_BUILDER_RESOURCE_URL`, `PAPAIA_STUDIO_API_URL`, `PAPAIA_STUDIO_BUILDER_CLIENT_ID`,
`PAPAIA_STUDIO_BUILDER_CLIENT_SECRET`, `PAPAIA_STUDIO_BUILDER_API_AUDIENCE`, `PAPAIA_STUDIO_BUILDER_HOST` /
`_PORT`, `PAPAIA_STUDIO_BUILDER_FORWARDED_ALLOW_IPS` and `PAPAIA_STUDIO_TEMPLATES_DIR`; see
[packages/builder-mcp/README.md](../../packages/builder-mcp/README.md).

## Governance

The preset of a new tenant comes from `PAPAIA_STUDIO_CP_DEFAULT_PRESET` (Compose and Helm map
`PAPAIA_STUDIO_PRESET` / `governance.preset` onto it): `small`, `professional`, `midsize`,
`codetermined`, `large`, `strict`, `public_sector` or `association`. It is the main way in for
organisations with one administrator, because every later preset change needs a second
administrator ([size-profiles.md](../governance/size-profiles.md#with-one-administrator),
ADR-0055). Everything else is config-as-code.

### External links from apps (tenant settings)

Apps may ask the shell to open an external link. Two tenant settings, changed through the
administration API (`PUT /api/v1/admin/settings`), decide what the shell allows:

| Setting | Default | Meaning |
|---|---|---|
| `link_allow_hosts` | `[]` | Up to 200 host patterns. `docs.example.com` matches that host only; `*.example.com` matches its subdomains but not `example.com` itself |
| `link_allow_unlisted` | `false` | When true, an `https` link to a host that is not listed is offered as its bare origin only (path and query are dropped, so app data cannot ride along); when false it is refused |

The launch answer carries both as `link_policy`. Only `https` links without credentials are
considered, and the person confirms every link. The shell drops malformed entries; with an
empty list and `link_allow_unlisted: false` every link is refused (ADR-0025, ADR-0026).

## Config-as-code files

| Kind | Content | Docs |
|---|---|---|
| `Preset` | Governance settings | [presets.md](../governance/presets.md) |
| `Connector` | URL, `auth_mode`, tools with access and class, processor-agreement and location | [admin.md](../guides/admin.md#integrations) |
| `DataSource` | Database, web service or file behind data views, by secret reference | [admin.md](../guides/admin.md#data-views) |
| `View` | Data view: source, query, parameters, columns, class, owner, purpose, k | [admin.md](../guides/admin.md#data-views) |
| `LlmBackend` | Endpoint, model aliases, key reference, `location`, `max_class` | [admin.md](../guides/admin.md#model-catalog) |
| `ApprovalRules` | Who approves a version; the single document `default` | [approval-rules.md](../architecture/approval-rules.md) |
| `RoleMapping` | Documents which roles the realm sends; the gateway reads the claims (`PAPAIA_STUDIO_CLAIM_*`), not sent by `admin apply` | [admin.md](../guides/admin.md#role-mapping) |
| `BuilderClient` | External MCP client registration with class ceiling and switch; registered in the console, not sent by `admin apply` | [ADR-0008](../adr/0008-builder-clients-data-ceiling.md), [ADR-0099](../adr/0099-registered-chat-clients.md) |

`papaia-studio admin apply --dry-run` shows the diff. New entries and changes that weaken protection wait
for an approval (GOV-18), by a second administrator while four eyes are on; the command names them as `waiting for approval` and
exits with an error when a document was refused. The control plane does not read these files at
start-up. Starting point: [deploy/config-examples](../../deploy/config-examples/).

## Control plane

The control plane reads its own prefix, `PAPAIA_STUDIO_CP_`, so that it never shares a variable by
accident with the gateway on the same host. Variables marked *secret* can also be passed as
`PAPAIA_STUDIO_CP_<NAME>_FILE`. Keys are base64 encoded and must decode to at least 32 bytes. The four
keys must all differ. See [services/control-plane/README.md](../../services/control-plane/README.md).

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_CP_DATABASE_URL` | — (required, secret) | `postgresql+asyncpg://user:pass@host/db`. Several hosts: `postgresql+asyncpg://user:pass@/db?host=db-a:5432&host=db-b:5432`; the writable host is preferred (`target_session_attrs=read-write` unless set in the URL). TLS: the asyncpg driver spells it `?ssl=verify-full`, and the CA bundle comes from `PGSSLROOTCERT`; under `kritis` a URL without `verify-full` is refused (ADR-0073) |
| `PAPAIA_STUDIO_CP_DATABASE_POOL_SIZE` / `_MAX_OVERFLOW` | `10` / `10` | Connection pool per replica |
| `PAPAIA_STUDIO_CP_DATABASE_STATEMENT_TIMEOUT_MS` | `30000` | Server-side statement timeout (`0` disables it) |
| `PAPAIA_STUDIO_CP_DATABASE_LOCK_TIMEOUT_MS` | `5000` | `lock_timeout` of every session; may not exceed the statement timeout ([ADR-0067](../adr/0067-database-resilience-drain-and-load-shedding.md)) |
| `PAPAIA_STUDIO_CP_DATABASE_CONNECT_DEADLINE_S` | `120` | How long the first connection is retried at start (jittered backoff); a refused login or unknown database is not retried |
| `PAPAIA_STUDIO_CP_DATABASE_MIGRATION_LOCK_TIMEOUT_MS` | `5000` | Lock wait of the migrations; a run that waits longer is rolled back and retried |
| `PAPAIA_STUDIO_CP_DATABASE_MIGRATION_STATEMENT_TIMEOUT_MS` | `1800000` | Statement limit of migrations and the longest wait for another replica's migration |
| `PAPAIA_STUDIO_CP_DATABASE_MIGRATION_ATTEMPTS` | `5` | Attempts (1 to 20) before the start is refused, naming the migration |
| `PAPAIA_STUDIO_CP_SIEM_URL` | — (no export) | HTTPS endpoint that receives the governance trail as JSON batches (`papaia.trail/1`: `tenant`, `events` with `seq`, `type`, pseudonymous `actor`, `body`, `hash`) at least once, from a stored position per tenant ([ADR-0068](../adr/0068-security-profile-kritis.md)). The position moves only after a `2xx`; the receiver deduplicates by `(tenant, seq)`. Plain `http` is refused under `kritis` |
| `PAPAIA_STUDIO_CP_SIEM_TLS_CA_FILE` / `_CLIENT_CERT` / `_CLIENT_KEY` | — | CA bundle and client certificate with key of the SIEM link (mTLS); TLS 1.3 at least under `kritis` |
| `PAPAIA_STUDIO_CP_SIEM_BATCH_SIZE` / `_TIMEOUT_SECONDS` | `500` / `10` | Events per request and request timeout of the trail export (each scheduler tick sends at most 20 batches per tenant) |
| `PAPAIA_STUDIO_CP_METRICS_TOKEN` | — | Bearer token for `/metrics` ([ADR-0069](../adr/0069-metrics-slo-and-tracing.md)); without it `/metrics` is open on the internal port |
| `PAPAIA_STUDIO_CP_SECURITY_PROFILE` | `PAPAIA_SECURITY_PROFILE`, else `standard` | `standard` or `kritis` ([ADR-0068](../adr/0068-security-profile-kritis.md)); under `kritis` the start and catalog entries that weaken the installation are refused |
| `PAPAIA_STUDIO_CP_STANDALONE_FOUR_EYES` | `on` | Four eyes of an installation without the papaia platform: `on` or `off` (Compose `PAPAIA_STUDIO_FOUR_EYES`, chart `governance.fourEyes`). Ignored in mode `suite` and with a platform catalog; `kritis` is always `on` ([four-eyes.md](../governance/four-eyes.md)) |
| `PAPAIA_STUDIO_CP_DRAIN_DELAY_S` / `_SHUTDOWN_TIMEOUT_S` | `5` / `20` | Graceful drain on the stop signal, as `PAPAIA_STUDIO_DRAIN_DELAY_S` / `PAPAIA_STUDIO_SHUTDOWN_TIMEOUT_S` |
| `PAPAIA_STUDIO_CP_MODE` | `standalone` | `suite` in the papaia stack (the add-on sets it): audit is read in `papaia-audit` only, so `/trail`, `/trail:verify`, `/trail/verify`, `/trail/export` and `/trail:reidentify` answer 404 and the console hides its audit page; the trail is still written ([ADR-0081](../adr/0081-audit-rows-through-the-kit-writer-with-correlation.md)). `standalone` keeps the routes |
| `PAPAIA_STUDIO_CP_RUN_MIGRATIONS` | `true` | Apply migrations on `serve` (under an advisory lock); set `false` and run `papaia-studio-control-plane migrate` as a separate step if preferred |
| `PAPAIA_STUDIO_CP_GIT_ROOT` | `/var/lib/papaia-studio/git` | Bare git repositories, one per app |
| `PAPAIA_STUDIO_CP_BUNDLE_ROOT` | `/var/lib/papaia-studio/bundles` | Immutable release bundles and SBOMs (shared read-only with the app-host) |
| `PAPAIA_STUDIO_CP_PRINCIPAL_ISSUER` | — (required) | Expected `iss` of `X-Papaia-Studio-Principal` |
| `PAPAIA_STUDIO_CP_PRINCIPAL_AUDIENCE` | `control-plane` | Expected `aud` |
| `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL` / `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_FILE` | — (one required) | Public keys of the gateway |
| `PAPAIA_STUDIO_CP_PRINCIPAL_ALGORITHMS` | `ES256` | Comma-separated; symmetric algorithms are rejected |
| `PAPAIA_STUDIO_CP_PRINCIPAL_MAX_TTL_SECONDS` / `_LEEWAY_SECONDS` | `300` / `10` | Longest accepted assertion lifetime and clock skew |
| `PAPAIA_STUDIO_CP_STEP_UP_MAX_AGE` | `900` | Second check of the step-up rule from the assertion's `auth_time` (ADR-0030); keep it equal to the gateway's `PAPAIA_STUDIO_STEP_UP_MAX_AGE` |
| `PAPAIA_STUDIO_CP_JWKS_CACHE_SECONDS` / `PAPAIA_STUDIO_CP_JWKS_MIN_REFRESH_SECONDS` | `300` / `30` | JWKS caching; an unknown `kid` refreshes at most this often |
| `PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE` | `secret` | `secret` (`Authorization: Bearer`), `mtls` (the control plane terminates TLS itself and checks the subject CN of the verified client certificate, ADR-0073) or `mtls_header` (a terminating proxy forwards the certificate fingerprint). Empty means `secret` |
| `PAPAIA_STUDIO_CP_INTERNAL_MTLS_IDENTITIES` / `PAPAIA_STUDIO_CP_INTERNAL_APP_HOST_MTLS_IDENTITIES` | `papaia-studio-gateway` / `papaia-studio-app-host` | `mtls` mode: comma-separated subject CNs of the client certificates that open every internal route (gateway) and only the kill list (app-host); the two lists must not overlap |
| `PAPAIA_STUDIO_CP_TLS_CERT_FILE` / `PAPAIA_STUDIO_CP_TLS_KEY_FILE` | — | Server certificate (with chain) and key from the suite PKI; set, the listener speaks TLS 1.3 only. Read at start: a renewed certificate needs a restart |
| `PAPAIA_STUDIO_CP_TLS_CA_FILE` | — | CA bundle of the suite PKI: verifies client certificates on the listener (optional per connection; a certificate that does not chain fails the handshake) and the gateway at `PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL` |
| `PAPAIA_STUDIO_CP_INTERNAL_SECRET` | — (secret) | Same value as the gateway's internal secret; at least 32 characters; opens every `/internal/v1` route |
| `PAPAIA_STUDIO_CP_INTERNAL_APP_HOST_SECRET` | — (secret) | The app-host's internal secret; at least 32 characters, different from the gateway's; opens only `GET /internal/v1/killswitch/releases` |
| `PAPAIA_STUDIO_CP_INTERNAL_APP_HOST_MTLS_FINGERPRINTS` | — | `mtls_header` mode: SHA-256 fingerprints of the app-host's client certificate (kill list only) |
| `PAPAIA_STUDIO_CP_INTERNAL_MTLS_HEADER` | `X-Papaia-Studio-Client-Cert-Sha256` | Header set by the TLS terminator in `mtls_header` mode |
| `PAPAIA_STUDIO_CP_INTERNAL_MTLS_FINGERPRINTS` | — | Comma-separated SHA-256 fingerprints of allowed client certificates |
| `PAPAIA_STUDIO_CP_TRAIL_PSEUDONYM_KEY` | — (required, secret) | HMAC key for actor pseudonyms in the trail |
| `PAPAIA_STUDIO_CP_TRAIL_MAPPING_KEY` / `_KEY_ID` | — (required, secret) / `k1` | Encrypts the pseudonym-to-person mapping (break-glass only) |
| `PAPAIA_STUDIO_CP_ATTRIBUTE_SIGNING_KEY` | — (required, secret) | Signs stored qualification evidence |
| `PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY` | — (required, secret) | Encrypts personal fields at rest (principal cache, subject requests) |
| `PAPAIA_STUDIO_CP_ALLOW_CHANGED_KEYS` | `false` | Start although one of the four keys above does not fit the stored data; otherwise the control plane refuses with exit status 4 ([backup-restore.md](backup-restore.md#when-a-key-does-not-fit)). Compose and add-on: `PAPAIA_STUDIO_ALLOW_CHANGED_KEYS` |
| `PAPAIA_STUDIO_CP_SCIM_TOKENS` | — (secret) | `tenant=token,…`; one SCIM bearer token per tenant |
| `PAPAIA_STUDIO_CP_DEFAULT_TENANT` / `PAPAIA_STUDIO_CP_DEFAULT_PRESET` | `default` / `midsize` | Tenant and preset before any policy is applied |
| `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS` | `PAPAIA_DEPUTY_MAX_DAYS`, else `90` | Longest reviewer deputy period in days, `1` to `1095` (three years, e.g. parental leave); a customer setting ([ADR-0074](../adr/0074-deputy-period-is-a-customer-setting.md)). Leave it empty so that Studio follows the suite-wide `PAPAIA_DEPUTY_MAX_DAYS`, which papaia Flow reads as well. Checked when a deputy is named; entries recorded earlier keep their end. `GET /api/v1/me` reports it as `deputy_max_days`. Helm: `global.deputyMaxDays`, override `controlPlane.deputyMaxDays` |
| `PAPAIA_STUDIO_CP_HANDOVER_DEADLINE_DAYS` | `30` | Leaver handover deadline before shared apps freeze |
| `PAPAIA_STUDIO_CP_MANAGER_ROLES_URL` | — | https page of the Manager where roles are assigned, filtered to Studio; the console links build-request tasks ("Baurecht für <Name>") there as "Rollen vergeben (in Manager)" (read from `GET /api/v1/build-requests/manager`, administrators only). Empty: no link |
| `PAPAIA_STUDIO_CP_INACTIVITY_DAYS` / `_SECOND_REMINDER_DAYS` | `90` / `14` | Inactivity detection and second reminder |
| `PAPAIA_STUDIO_CP_RECERTIFICATION_GRACE_DAYS` | `30` | Grace period after a recertification falls due |
| `PAPAIA_STUDIO_CP_KILLSWITCH_CONFIRM_HOURS` | `48` | An unconfirmed emergency kill escalates after this |
| `PAPAIA_STUDIO_CP_METRICS_K_MIN` | `5` | Minimum group size in usage reports (never below 5) |
| `PAPAIA_STUDIO_CP_QUALIFICATION_GROUP_PATTERN` | `papaia-studio-q[0-4]` | IdP groups that carry a qualification level (regular expression, full match; empty disables). Never offered as an app's team; keep in line with the gateway's `group:<regex>` in `PAPAIA_STUDIO_CLAIM_QUALIFICATION`. Groups named in role-mapping documents are never offered either (ADR-0060) |
| `PAPAIA_STUDIO_CP_APP_HOST_URL` | — | Origin of the app-host (for example `https://usercontent.example.org`); launch descriptors and previews then carry an absolute bundle URL (ADR-0023) |
| `PAPAIA_STUDIO_CP_APP_CATALOG_REFRESH_MINUTES` / `_RETRY_MINUTES` | `360` / `30` | How often a remote app catalog is fetched (15–10080) and how soon after a failure (ADR-0120) |
| `PAPAIA_STUDIO_CP_APP_CATALOG_MAX_BYTES` | `268435456` | Budget of stored bundles per remote app catalog |
| `PAPAIA_STUDIO_CP_CONSOLE_URL` | — | Origin of the console; drafts then carry a link the CLI prints |
| `PAPAIA_STUDIO_CP_LAUNCH_TTL_SECONDS` | `300` | Lifetime of a signed launch descriptor (30–3600) |
| `PAPAIA_STUDIO_CP_PREVIEW_TTL_MINUTES` | `60` | Lifetime of a builder preview build (5–1440) |
| `PAPAIA_STUDIO_CP_SCHEDULER_ENABLED` / `_INTERVAL_SECONDS` | `true` / `300` | Background jobs (leader elected via advisory lock) |
| `PAPAIA_STUDIO_CP_MAX_REQUEST_BYTES` | `26214400` | Request body limit (`413` above) |
| `PAPAIA_STUDIO_CP_PAGE_SIZE_DEFAULT` / `_MAX` | `50` / `200` | Pagination |
| `PAPAIA_STUDIO_CP_IDEMPOTENCY_RETENTION_HOURS` | `24` | How long `Idempotency-Key` responses are replayable |
| `PAPAIA_STUDIO_CP_LOG_LEVEL` / `PAPAIA_STUDIO_CP_HOST` / `PAPAIA_STUDIO_CP_PORT` | `info` / `0.0.0.0` / `8080` | Server |
| `PAPAIA_STUDIO_CP_LOG_FORMAT` | `json` | `json` or `text` (text only for development) |
| `PAPAIA_STUDIO_CP_CATALOG_SEED_DIR` | — | Read-only directory `<tenant>/<collection>/<name>.yaml` (connectors, data-sources, views, llm-models). Missing entries are created at start-up without a second person (actor `system:seed`, trail `catalog.seed_applied`); existing entries are never overwritten (ADR-0035) |
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE` | — | Platform catalog rendered by the core (`<PAPAIA_CONFIG_DIR>/platform/services.json`, mounted read-only at `/run/papaia/platform`; S-03, ADR-0070), checked with the shared contract package. Entries become offered connections ("Verwaltung › Anbindungen"), never connectors. Unset or absent: stand-alone, no platform connections. Its `approvals.four_eyes` is the four-eyes setting for every approval ([four-eyes.md](../governance/four-eyes.md)); unset, absent or unreadable means `on` |
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_POLL_SECONDS` | `30` | How often the job `platform_catalog_sync` reads the catalog (5–30, own loop and lock); a new or removed entry shows within twice this |
| `PAPAIA_STUDIO_CP_PLATFORM_GROUPS_FILE` | — | Group directory rendered by the core (`<PAPAIA_CONFIG_DIR>/platform/groups.json`, same read-only mount at `/run/papaia/platform`; RE-14): group ids, paths and display names, never members. Groups that are not technical are offered in the share dialog; shares bind to the group id. Read at most every 30 s, the last valid version is kept. Unset or absent: groups cannot be chosen |
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_TENANT` | `PAPAIA_STUDIO_CP_DEFAULT_TENANT` | Tenant the offered sources belong to |
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_CLIENT_ID` | `papaia-studio-gateway` | Client of the token exchange in connectors made from offered sources |
| `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_SECRET_REF` | `env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET` | Secret reference of that client (a reference, never the secret) |
| `PAPAIA_STUDIO_CP_OIDC_ISSUER` | — | Issuer of the platform IdP. A seed document may write `${OIDC_ISSUER}` at the start of `token_exchange.token_endpoint`; it is expanded from this value. Unset: such documents are skipped (fail closed) |
| `PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST` | — | Comma-separated HTTPS token endpoints a `token_exchange` block may name; refused at submit time with `token_endpoint_not_allowed`. Unset: the gateway's `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` is the only check (ADR-0035) |
| `PAPAIA_STUDIO_CP_VENDOR_LIBS_DIR` | `/usr/share/papaia-studio/vendor-libs` in the image | Vetted library copies (`<name>@<version>/<file>`) for the upload fix that replaces a CDN script with a vendored copy (M5, S3). Each file is checked against its SHA-384 first; unset or missing, that fix is offered as a guided step only |

| `PAPAIA_STUDIO_CP_WC_DIGEST_ENABLED` | `false` | Compose the works-council mail digest (M8, ADR-0056). The control plane has no mail transport: the gateway delivers with `PAPAIA_STUDIO_NOTICE_MAIL_ENABLED`; keep both equal (Compose and the add-on derive both from `PAPAIA_STUDIO_WC_DIGEST_ENABLED`, Helm from `mail.worksCouncilDigest.enabled`) |
| `PAPAIA_STUDIO_CP_WC_DIGEST_WEEKDAY` / `_HOUR` | `1` / `7` | The weekly overview of a week is due from this ISO weekday (1 = Monday) and hour (UTC); daily overviews use the hour only |
| `PAPAIA_STUDIO_CP_ERASURE_KEY_FILE` | — | Installation key `erasure-hmac` of the platform core (64 hex characters). With `_TARGET_DIR` and `_LOCAL_DIR` it turns on the erasure journal (sicherheit §4.9); all three or none. The add-on sets them; standalone deployments leave them unset |
| `PAPAIA_STUDIO_CP_ERASURE_TARGET_DIR` / `_LOCAL_DIR` / `_MIRROR_DIR` | — | Journal folder at the backup target (`<PAPAIA_BACKUP_DIR>/erasure-journal`; in the papaia add-on the core binds `papaia-studio.jsonl` into it, ADR-0087), local copy (volume `papaia-erasure`, never backed up) and an optional second copy |
| `PAPAIA_STUDIO_CP_LIFECYCLE_CALLERS` | `papaia-lifecycle` | Comma-separated client certificate names allowed to call `POST /internal/lifecycle` (only with `INTERNAL_AUTH_MODE=mtls` and the journal on) |

The contract's `PAPAIA_STUDIO_CP_SMTP_URL` does not exist: ADR-0056 lets the gateway deliver the
digest so that the control plane keeps no network path to a mail relay. Compose passes
`PAPAIA_STUDIO_SCHEDULER_INTERVAL_SECONDS` to `PAPAIA_STUDIO_CP_SCHEDULER_INTERVAL_SECONDS`.

## Add-on and test variables (release 0.2)

| Variable | Where | Description |
|---|---|---|
| `PAPAIA_STUDIO_NET_SUBNET` | papaia add-on | IPv4 subnet of the add-on's app network (default `10.252.17.0/24`); the gateway and the builder MCP server believe `X-Forwarded-For` only from it |
| `PAPAIA_STUDIO_TEST_MSSQL_DSN` | tests | DSN of the SQL Server of the Compose profile `mssql-test`; the MS SQL pairing tests (`make test-pairing`) fail without it |
| `PAPAIA_STUDIO_TEST_MSSQL_PASSWORD` | tests | Password of the read-only login in `PAPAIA_STUDIO_TEST_MSSQL_DSN` |
| `PAPAIA_STUDIO_TEST_MSSQL_CA_FILE` | tests | Test CA of the profile `mssql-test` (`deploy/compose/mssql/tls/ca.pem`); the driver validates the server certificate as in production |
| `PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT` | rights-proof harness | Build context (a checkout) of the wiki MCP server; without it the wiki leg is reported as skipped, never as passed |
| `PAPAIA_STUDIO_RP_CONTEXT` | rights-proof harness | `1` when the MCP servers were built from branches that verify the app context assertion; the suite then also checks `ty_app` and `ty_ver` in their logs ([rights-proof-acceptance.md](rights-proof-acceptance.md)) |

The MCP servers that verify the app context assertion read their own settings
(`PAPAIA_STUDIO_CONTEXT_MODE`, `PAPAIA_STUDIO_CONTEXT_ISSUER`, `PAPAIA_STUDIO_CONTEXT_JWKS_URL`); they
are documented in [context-assertion.md](../connectors/context-assertion.md), not here, because they
belong to those servers, not to the platform's services.
