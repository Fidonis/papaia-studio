---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §7, §11, §13; ADR-0002, ADR-0008
informed: control-plane and gateway maintainers
---

# Server contract for the CLI and the builder MCP server

## Context and problem statement

The specification names the CLI commands (§13) and the builder tools (§11) but
not the HTTP calls behind them, how the builder server authenticates callers,
or how it learns a caller's data ceiling. Both clients were built before the
control plane, so they need a written contract that the control plane and the
gateway implement, and that tests in both places can check against.

## Decision drivers

- The builder server must never be able to publish, even with a misbehaving
  or compromised chat client (spec §11).
- External builder clients see at most class `internal` (ADR-0008).
- Retried writes from flaky networks must not create duplicates.
- Standard OAuth mechanisms only; no papaia Studio-specific token formats.
- Words in the API must stay neutral (pagination is `page_token`).

## Considered options

- Builder server calls the control plane with the caller's token unchanged.
- Builder server holds a service account and acts on behalf of users.
- Builder server validates by introspection and exchanges the token (RFC 8693).

## Decision outcome

Chosen option: introspection plus token exchange. Passing the caller's token on
would require the control plane to accept tokens issued for another audience;
a service account would lose the user's own permissions and qualification
(spec §7). Exchange keeps both: the control plane sees a token for
`papaia-studio-api` whose subject is the user.

### Control-plane API (base `/api/v1`)

Errors are RFC 9457 `application/problem+json` with optional `code` (reason
code, rendered through the shared message catalogue) and `Retry-After`. Every
non-idempotent write carries `Idempotency-Key` (SHA-256 of the canonical JSON
body). Lists return `{"items": [...], "next_page_token": ...}` and take
`page_token`.

| Call | Used by |
|---|---|
| `GET /apps?slug=<slug>` | both: resolve slug to id |
| `POST /apps` `{slug, name}` | `push`, `create_draft` |
| `POST /apps/{id}/drafts` `{message, source, files: [{path, op: "put", content_b64, sha256}]}` | `push`, `create_draft` |
| `GET /apps/{id}/drafts/{draft}` → `{id, commit_id, console_url?}` | `request_publish` |
| `GET /apps/{id}/drafts/{draft}/bundle` → `{commit_id, files: [{path, content_b64}]}` | builder tools |
| `POST /apps/{id}/drafts/{draft}/commits` `{parent, message, source, changes: [{path, op: put\|delete, ...}]}`; `409` when `parent` is not the head | `push --draft`, `apply_patch` |
| `GET /apps/{id}/releases` | `versions` |
| `POST /apps/{id}/releases/{release}:rollback` | `rollback` |
| `GET /{collection}`, `PUT /{collection}/{name}[?dry_run=true]` | `admin export` / `apply`; `200` with `changed`, or `202` when a second administrator must confirm |

`source` is `cli` or `builder` so the review shows where a change came from.
Collections: `presets`, `connectors`, `views`, `llm-backends`, `role-mappings`,
`builder-clients`. The builder server uses only the `GET` calls, `POST /apps`,
`POST .../drafts` and `POST .../commits`.

### Authentication

- CLI: RFC 8414 metadata at `<server>/.well-known/oauth-authorization-server`
  (all endpoints on the same origin), RFC 8628 device grant, refresh tokens;
  public client `papaia-studio-cli`.
- Builder server: protected resource per RFC 9728 with resource URL
  `<public>/builder/mcp`. Tokens are verified by RFC 7662 introspection as
  confidential client `papaia-studio-builder-mcp`. Accepted only if `active`,
  `exp` in the future, `iss` equal to the gateway issuer, the resource URL in
  `aud`, and `sub`, `client_id` and `ty_class_ceiling` present. The gateway
  sets `ty_class_ceiling` from the registered builder client; the server caps
  it at `internal` and maps unknown values to `public`.
- Control-plane calls use an RFC 8693 exchanged token (audience
  `papaia-studio-api`), cached in memory until shortly before expiry.

### Publishing

`request_publish` returns `console_url` from the draft, or
`<public>/builder/<slug>/drafts/<draft>?action=request-publish`. The console
must serve that route and let the signed-in user submit the review request.

### Consequences

- Good, because a builder token can at most create drafts and commits; the
  control plane's review and release rules apply unchanged.
- Good, because the ceiling is enforced twice: by the gateway when issuing the
  token and by the builder server when releasing file contents.
- Bad, because every builder call costs one introspection request; acceptable
  at builder traffic levels, and the gateway can cache.
- Neutral: the gateway must support token exchange for this client only.

### Confirmation

- `packages/builder-mcp/tests` assert that `request_publish` sends only `GET`
  requests, that no request path names releases, reviews or promotion, and
  that tokens missing any required claim are rejected.
- `packages/cli/tests` pin the request bodies, headers and pagination above
  with `respx`.
- Control-plane and gateway contract tests must cover the same calls.
