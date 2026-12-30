# papaia-studio-gateway

The gateway is the only path from an app to data. It signs users in, holds their sessions,
evaluates the policy for every SDK call, and issues short-lived tokens for connectors
([spec §3, §4, §7](../../docs/architecture/spec.md), [ADR-0002](../../docs/adr/0002-gateway-as-token-service.md)).
Contracts and deviations from the spec are recorded in
[ADR-0016](../../docs/adr/0016-gateway-implementation-refinements.md).

Import package: `papaia_studio_gateway`. Python 3.12+, FastAPI, PostgreSQL (psycopg 3), the official
MCP Python SDK (Streamable HTTP), PyJWT and `cryptography`. Policy, risk, scopes, data classes,
pseudonyms and user messages come from `papaia_studio_core`; the gateway does not re-implement them.

## Endpoints

| Path | Purpose |
|---|---|
| `GET /gw/v1/auth/login` | Starts OIDC Authorization Code + PKCE (S256); `return_to` must be a local path |
| `GET /gw/v1/auth/callback` | Verifies state, nonce, issuer, audience and signature; creates the session |
| `POST /gw/v1/auth/logout` | Ends the session (CSRF required) and returns the IdP logout URL |
| `GET /gw/v1/session` | Display name, locale and expiry of the current session; `kiosk` (device name, idle seconds, maximum minutes) on a shift terminal; `speech`: whether speech recognition is set up |
| `POST /gw/v1/auth/backchannel-logout` | OIDC Back-Channel Logout 1.0 (form `logout_token`); ends the IdP session's sessions, or all of the person's sessions and grants; any failure is a bare `400` |
| `/scim/v2/*` | SCIM 2.0 pass-through to the control plane for the IdP (M6): bearer token required and checked by the control plane, no principal assertion, refused with a session cookie or from a cross-site browser context, 1 MiB body, rate-limited per address |
| `POST /gw/v1/kiosk/enrol` | Redeems a one-time enrolment code (5 per minute and address) and sets `__Host-ty_device` (S9) |
| `GET /gw/v1/kiosk/device` | Name and location of the enrolled device of this browser, for the signed-out kiosk start page (device cookie only, no session; 404 otherwise) |
| `POST /gw/v1/attachments`, `GET /gw/v1/attachments/{id}` | Photos captured by the shell (JPEG only, metadata stripped, `media:photo` required); app, release and frame travel in `X-Papaia-Studio-App`, `-Version`, `-Frame` (S6) |
| `GET /gw/v1/home-screen-manifest?app=&slug=&name=&icon=&color=` | Manifest of an app on a home screen (ADR-0115): the five values written out as the document the control plane writes, each checked like when it is saved, otherwise `404`. No session and no lookup: it says only what its address says |
| `GET /gw/v1/home-screen-icons/{symbol}-{colour}-{side}.png` | Symbol of an app on a home screen (ADR-0105), drawn from fixed lists of symbols and colours; sides 180, 192 and 512. No session: the address names no app |
| `POST /gw/v1/files` | A file the person picked in the shell's dialog (ADR-0117): raw body, app, release and frame in the same headers as photos, the name percent-encoded in `X-Papaia-Studio-File-Name`; answers `201` with `{"id", "name", "bytes", "mime", "status"}`. Needs `media:file`; recorded as `files.pick`. The type is decided by content (`file_type_refused`, `file_unsafe`), `413` with `file_too_large` above `PAPAIA_STUDIO_FILE_MAX_BYTES`, scanned when `PAPAIA_STUDIO_CLAMAV_URL` is set (`file_infected`, `503` with `file_scanner_unavailable` or `file_scanner_required`) |
| `GET /gw/v1/files/{id}` | A stored file for the shell: rights of the entry, label raised to the file's; `attachment` (inline only for re-encoded pictures), `nosniff`, `no-store`, `Content-Security-Policy: sandbox; default-src 'none'`; `409` with `file_not_ready` while a scan runs |
| `POST /gw/v1/speech` | Text of a recording made by the shell's dialog (ADR-0090): raw body `audio/webm`, `audio/ogg`, `audio/mp4` or `audio/wav`, app, release and frame in the same headers as photos, optional `X-Papaia-Studio-Language` (`de`, `en`); answers `{"text", "language"}`, an empty `text` when nothing was understood. Needs `media:speech`; recorded as `media.listen`; recording and text are neither stored nor logged. `403` with `speech_not_set_up` without `PAPAIA_STUDIO_SPEECH_MODEL`. Counter `papaia_studio_speech_requests_total` by outcome |
| `POST /gw/v1/builder/knowledge-hints` | Where data for a stated purpose lives, from the knowledge map with the person's own token; `{"available": false}` on any failure (KM-5) |
| `POST /gw/v1/rpc` | Every SDK method of [PROTOCOL.md](../../packages/sdk/PROTOCOL.md) |
| `GET /gw/v1/exports/{id}` | One-time, session-bound export download |
| `POST /gw/v1/frames` | Starts a frame for one app iframe; its token goes into every RPC envelope (`frame`) |
| `/.well-known/oauth-authorization-server`, `/gw/v1/oauth/*` | Device sign-in for CLI and builder, introspection, token exchange, revocation, confirmation page, own grants (ADR-0021) |
| `GET /gw/v1/admin/decisions`, `POST /gw/v1/admin/simulate`, `/gw/v1/admin/freezes` | Pseudonymous decision log, access simulator, volume freezes (ADR-0020); with `PAPAIA_STUDIO_MODE=suite` a person filter needs the `auditor` role (`STUDIO-AUDIT-001`, PLT-64-A1) |
| `POST /gw/v1/admin/models/test` | Tests one address of a model in force (`alias`, `backend`): fixed question, shipped picture for `images`, tone for the speech model; answers one word of a closed list. `platform_admin`, recent sign-in, recorded by the control plane before anything is sent (ADR-0110) |
| `POST /gw/v1/builder/chat`, `POST /gw/v1/builder/proposals:apply` | Server-side builder chat and sealed proposals (ADR-0021) |
| `POST /gw/v1/builder/screens` | Describe a block app in plain language: returns checked `app.screens.json`, a plain-language summary, the derived manifest and the review tier computed by the core risk rules (ADR-0058). Same auth, channel, rate limit and author ceiling as the chat; only catalog views the author may request survive |
| `GET /gw/v1/builder/status` | `{"available": bool}`: whether the describe builder is set up, so the console can offer its guided start before anyone types. Signed-in people only, no CSRF header (read-only) |
| `/api/v1/*` | Control-plane API for the console, with a signed principal assertion (`typ` `ty-principal+jwt`). Paths with dot segments, encoded separators or control characters are refused (`404`), and the final upstream path must stay below `/api/v1/`; this traffic never carries the gateway's internal client certificate |
| `GET /.well-known/jwks.json` | Public keys for downstream token verification |
| `GET /gw/v1/halt` | `{"active": bool, "message_key": "gateway.platform_halt", "update": bool, "update_message_key": "gateway.platform_update"}`: whether the platform halt or a platform update is active, for the fixed notice on every signed-in console surface (shell, app runner, Flow task, kiosk). Signed-in people only; reason and author of the halt are never returned. An open app adds `app_id`, `app_slug` and `version` (release id) and gets `app_stopped`: `true` when an emergency stop covers the whole app, `null` while the gateway does not know. Answered mostly from memory; the session is read every 30 s (ADR-0111) |
| `GET /healthz`, `GET /readyz` | Liveness; readiness (kill-switch state fresh, database reachable) |

## How a call is decided

1. The session cookie (`__Host-ty_session`, HttpOnly, Secure, SameSite=Lax) identifies the user;
   the CSRF token (`__Host-ty_csrf`, readable by the shell) must be echoed in `X-Papaia-Studio-CSRF`
   and must belong to the session. Cross-site `Origin` or `Sec-Fetch-Site` is refused.
   A read marked `X-Papaia-Studio-Background: 1` does not renew the idle time (ADR-0111).
2. The release is resolved by `(tenant of the session, slug, version)`. The `app_id` sent by the
   shell is ignored apart from a security event when it does not match.
3. The platform halt (`PAPAIA_STUDIO_HALT_DIR`, see `docs/governance/lifecycle.md`) is checked
   with one `stat` before every write, send, delete, model call and flow start
   (`STUDIO-HALT-002`), including builder proposals being applied and assistant drafts being
   prepared. During a platform update (`write-lock.json` in the same folder) everything except model
   calls is refused (`STUDIO-HALT-003`); other writing requests end with `503` before their route,
   apart from the closed list in `write_lock.py` (ADR-0100).
   Visibility (`reach`) and kill switches are checked; then `papaia_studio_core.policy.evaluate` decides
   with the user, the release (author ceiling for unreviewed releases), the catalog and the preset.
4. Allowed calls take one token from the user and the app bucket (Redis when configured).
5. Obligations are carried out: LLM routing by data class, k-minimum suppression, row limits,
   detail logging. Denials return the core's plain-language message key.
6. Information flow (ADR-0020): results are masked against the user's clearance and labelled;
   the frame label only rises and decides every sink (labelled store rows, LLM routing, export
   class rule and watermark, egress allowlist). Volume budgets count served rows.
7. Writes into connections (ADR-0079): a `data.call` of a writing function needs the person's
   confirmation in the shell. Without the envelope field `confirm` the call ends with
   `confirmation_required` plus a `confirmation` (dialog content and a sealed token bound to
   session, frame, release and the exact arguments, 60 s, single use); nothing reaches the source. A
   function whose declared effect needs more access than pinned is `write_not_enabled`. A
   confirmed write answers with a `receipt` (time, decision id, undo token for 15 s when the
   function declares a reversing one); a refusal by the source is `downstream_denied`
   (`STUDIO-RIGHT-001`).
8. Every call writes one pseudonymous decision-log record; denials carry `reason_codes` and
   `decision_id` in the error envelope and raise a security event, which is forwarded to the
   control plane.

Bearer requests from the CLI and the builder (device sign-in) reach `/api/v1` only through a
closed per-channel allowlist and can never publish, roll back or approve. Shell requests that do
need a sign-in younger than `PAPAIA_STUDIO_STEP_UP_MAX_AGE` (`401 step_up_required` otherwise).

## Connectors and data

- **`gateway_sts`**: an ES256 token per call with `aud` of the connector, `act` naming the app
  release, `ty_scope` with the single scope, at most 300 s lifetime; roles on
  `PAPAIA_STUDIO_ROLE_DENYLIST` and the platform's own roles never appear. Tokens are never minted for
  the control-plane audience or the gateway's issuer.
- **`token_exchange`**: RFC 8693 (Keycloak and compatible) or the Entra on-behalf-of flow; tokens
  are cached per session and person (at most 60 s, never served to anyone else) and dropped on
  logout, revocation and new kill switches. Source answers are never cached. An RFC 8693 token
  living longer than 300 s is not used. The exchange starts only from a session token that names
  the session's person (`PAPAIA_STUDIO_CLAIM_SUBJECT`); otherwise the call ends with
  `session_expired`, reason `person_token_mismatch`. Connectors connected from the platform
  catalog (`origin: platform:…`) work only with `token_exchange`/`rfc8693`; any other mode is
  refused (`unavailable`, security event `platform_connection_auth_refused`).
  The token endpoint must be on `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` (default: exactly the
  issuer's discovered endpoint); otherwise nothing is sent and `token_endpoint_refused` is raised.
  Only an allowlisted exchange may name `env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET`.
- **App context assertion** (S1): tool calls on `token_exchange` and `legacy_passthrough`
  connectors carry `X-Papaia-Studio-Context`, an ES256 JWS bound to the bearer token (`ty_tok`),
  naming app, release and the single tool scope, at most `PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL`
  seconds valid and with a fresh `jti` per call. `context_assertion: off` on the connector
  switches it off. Verify with `packages/context-verifier`.
- **Source refusals** (M2): HTTP 401/403 or a tool error whose message starts with `denied`,
  `forbidden` or `access` is answered with `downstream_denied`; the decision log records `allow`
  with that reason, which proves the source applied the person's own rights.
- **Per-document classes** (S4): `document_classification` on a connector raises each result item
  to its rule class, withholds items above the reader's clearance and raises the frame by the
  class of everything returned; unreadable results take the highest rule class or are refused.
- **Outbound hosts**: when `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS` is set, connectors, view sources,
  LLM backends, workflow webhooks and the knowledge map must match it (`outbound_host_refused`).
- **`legacy_passthrough`**: the user's IdP token, only below class `personal` (policy rule).
- **Schema pinning**: before each call the tool definition is listed and hashed; a hash that
  differs from the release's pin denies with `schema_drift` and is reported to the control plane.
- **Data views**: SQL runs in a read-only transaction with bound parameters, a statement timeout and
  a row cap; REST views send parameters as query strings. Aggregating views drop groups below k
  and fail closed when the count column is missing. View SQL passes a statement guard (one
  `SELECT`/`WITH`, no writes, no `EXEC`, `INTO`, `WAITFOR`, `COPY`, `dblink` ...) before every run;
  `:name` placeholders are bound by the driver.
  - **MS SQL** (`kind: mssql`, python-tds): `mssql://user@host:port/db?encrypt=on`, password from
    `credential_ref`, certificate and host name always verified (`PAPAIA_STUDIO_MSSQL_CA_FILE`),
    read-only application intent, `READ COMMITTED`, lock timeout, rollback after every query.
    `encrypt=strict` (TDS 8) is refused because the driver speaks TDS 7.4 (ADR-0051).
  - **Whose rights** (S5): `identity: service` uses the platform login; `user_context` (PostgreSQL
    only) sets `papaia_studio.user` and `papaia_studio.groups` transaction-locally for row-level
    security and refuses logins that can bypass it; `user_token` (REST, OData, Power BI) sends the
    person's exchanged token.
  - **Files** (C3): CSV and DATEV EXTF below `PAPAIA_STUDIO_FILE_SOURCES_DIR`, declarative columns,
    filters and aggregates, `meta.as_of` (and `stale_after_hours`) in every answer.
  - **OData** (generic v2/v4): `dialect: odata` on a REST source, v2 or v4 literals, `$filter` from bound
    parameters, `$top`, next links only within the service.
  - **Power BI** (C9): `executeQueries` with the person's token only; free-text string parameters
    must be enumerated in the view.
- **LLM proxy**: chat completions compatible backends chosen by data class (special categories and
  professional secrets go to `local` backends only), monthly token budgets per app and team, the
  release's system prompts prepended.
- **App storage**: one PostgreSQL schema per app, forward-only DDL per release, tenant column on
  every row, observed data class tracked per table, retention enforced. The role named by
  `PAPAIA_STUDIO_STORE_ERASURE_ROLE` (the control plane) gets `SELECT` and `DELETE` on every app schema
  so that data-subject requests reach app data.
- **`max_rows`**: applies to structured and to text tool results; a text result that is not a JSON
  list cannot be cut, so the call is refused.
- **Usage counters**: calls and distinct pseudonyms per app and day (`gateway.app_usage`, kept three
  days) are reported to the control plane every `PAPAIA_STUDIO_USAGE_REPORT_INTERVAL` seconds. They feed
  inactivity detection and the k-anonymous usage figures.
- **Exports**: XLSX (with an "About this export" sheet), CSV (UTF-8 with BOM) and PDF; values that
  a spreadsheet would evaluate as formulas are prefixed with `'`. `layout: form` renders an A4
  form report from sections and the app's photos, checked with the join of all labels (S6).
- **Photos** (S6): the shell captures, the gateway checks the JPEG again (size, 4096 px, metadata
  removed), labels it with the `media` permission's class and keeps it for the app's
  `retention_days`; store columns of type `attachment` take only the app's own photo ids.
- **Offline inserts** (C2): inserts into tables listed in `spec.offline` may carry
  `offline.entry_id`; a second delivery of the same id succeeds without a second row, entries
  older than 72 hours are refused.
- **Mail** (S12): `egress.send` with channel `mail` goes to administrator-fixed recipients over
  STARTTLS (or implicit TLS), plain text with fixed headers, at most `max_per_hour` per target;
  `special` and `professional_secret` never, external recipients at most the preset's
  `mail_external_max_class`.

## Sessions and revocation

- **Back-channel logout and the revocation feed** (M6): the IdP's logout token ends the sessions
  of its `sid` (or all of the person's sessions and CLI/builder grants); the control plane's
  revocation feed (deactivation, deletion, group changes, revoked kiosk devices) is applied on the
  kill-switch poll, so every replica follows within seconds.
- **Grant refresh**: CLI and builder grants re-read the person's groups and roles from the control
  plane at most every `PAPAIA_STUDIO_GRANT_REFRESH_SECONDS`; a deactivated person loses the grant.
- **Kiosk terminals** (S9): a browser with a valid `__Host-ty_device` cookie always signs in
  interactively (`prompt=login`, optional `PAPAIA_STUDIO_KIOSK_ACR_VALUES`), gets the device's idle
  time and maximum duration, sees only the device's apps and cannot export (unless allowed),
  send anything outside or queue offline. An idle kiosk session also ends the IdP session.

## Logs

Access records go to stdout as JSON lines and optionally to syslog (RFC 5424) and OTLP/HTTP.
Users appear only as keyed pseudonyms, arguments only as keyed hashes; allowed reads are aggregated
per minute, writes and denials are logged individually. Security events (CSRF failures, app id
mismatches, schema drift, deny bursts, kill switches, login failures, refused proxy paths) use
the same sinks.

Application logs are JSON lines (`PAPAIA_STUDIO_LOG_FORMAT`) with the `request_id` of the call. The
gateway generates the id, ignores one sent by the browser and forwards it as `X-Request-Id` to the
control plane and to connectors. Exceptions are logged with type and location only.

Audit rows (`papaia.audit/1`, [ADR-0081](../../docs/adr/0081-audit-rows-through-the-kit-writer-with-correlation.md)):
one `operation` row with `role: caller` per writing or deleting `data.call`, `egress.send`, app
store write and refused `data.call`, written with the kit's `AsyncAuditWriter` into
`gateway.audit_outbox` and delivered to `papaia-audit` over mutual TLS with the audit client
certificate the core issues for `papaia-studio` (`PAPAIA_STUDIO_AUDIT_CLIENT_DIR`, read at each
delivery; `PAPAIA_STUDIO_AUDIT_INGEST_URL`). While the certificate is missing or unusable the
rows wait in the outbox and the gateway runs on. Each request carries one
correlation id: a valid `X-Papaia-Correlation-Id` from the caller is kept, anything else is
replaced by a new UUIDv7 (kit rule). The id is echoed in the response and sent to connectors as
the header and as `_meta.correlation_id`, so the target server's row carries the same id.

## Configuration

All variables are listed in [configuration.md](../../docs/operations/configuration.md). The minimum:

```sh
PAPAIA_STUDIO_PUBLIC_URL=https://tools.example.com
PAPAIA_STUDIO_OIDC_ISSUER=https://idp.example.com/realms/acme
PAPAIA_STUDIO_OIDC_CLIENT_ID=papaia-studio
PAPAIA_STUDIO_OIDC_CLIENT_SECRET_FILE=/run/secrets/oidc-client-secret
PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY_FILE=/run/secrets/session-key   # 32 bytes, base64
PAPAIA_STUDIO_PSEUDONYM_KEY_FILE=/run/secrets/pseudonym-key          # >= 32 bytes, base64
PAPAIA_STUDIO_CONTROL_PLANE_URL=http://control-plane:8000
PAPAIA_STUDIO_INTERNAL_SECRET_FILE=/run/secrets/internal-secret
PAPAIA_STUDIO_DATABASE_URL_FILE=/run/secrets/database-url
PAPAIA_STUDIO_STS_KEYS_DIR=/var/lib/papaia-studio/sts-keys
```

The database schema `gateway` is created and migrated on start. Several replicas share the
database, the STS key directory and Redis (`PAPAIA_STUDIO_REDIS_URL`).

## Development

```sh
uv sync --package papaia-studio-gateway
uv run --package papaia-studio-gateway pytest services/gateway/tests
docker build -f services/gateway/Dockerfile -t papaia-studio-gateway .
```

Database and Redis tests start throwaway containers through Docker; set
`PAPAIA_STUDIO_TEST_DATABASE_URL` to use an existing database instead. The identity provider, the
control plane, LLM backends and REST views are mocked; the MCP server runs in process.

## Not in this release

- Egress by web search: refused explicitly (`ifc_egress_target`); workflow webhooks and mail work.
- Flow observations for the control plane's flow register; dynamic client registration and a browser
  authorization for MCP hosts (chat clients use the device sign-in, ADR-0099).
- Destructive tool calls and exports of aggregate-only classes are refused (no protocol channel
  yet, see ADR-0016).
- LLM streaming.
- `encrypt=strict` (TDS 8.0) for MS SQL; ODBC drivers (ADR-0051).
