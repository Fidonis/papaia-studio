# App context assertion (`X-Papaia-Studio-Context`)

This document is the conformance specification for MCP servers that want to know **which app**
calls them when the platform uses `token_exchange` (contract §5 S1,
[ADR-0034](../adr/0034-user-rights-to-the-source-and-app-context-assertion.md)). It complements
[conformance.md](conformance.md), which covers servers that trust the gateway as token issuer
(`gateway_sts`).

## Why

With `token_exchange` the MCP server receives the signed-in person's own token from the identity
provider and enforces that person's rights. That is the core guarantee ("always the person's
rights"). But the token says only "the platform's gateway acts for this person"; it does not say
which app asked. Security officers, data protection officers and auditors want per-app attribution
at the source without duplicating rights in a second token. The context assertion adds exactly
that: a short-lived statement, signed by the gateway, bound to the bearer token it travels with.

**The assertion grants nothing.** Rights still come only from the bearer token. A server that
ignores the header loses attribution, not security; a server that enforces it gains a second check
that the call belongs to an app release and a specific tool.

## When the gateway sends it

For every tool call on a connector with `auth_mode` `token_exchange` or `legacy_passthrough` and
`context_assertion: send` (the default for those modes). Never for `gateway_sts` (the STS token
already carries the same claims) or for data views running with platform identity.

## Format

Header `X-Papaia-Studio-Context: <compact JWS>`.

| Part | Value |
|---|---|
| JOSE header | `alg: ES256`, `kid` from the gateway JWKS, `typ: papaia-studio-context+jwt` |
| `iss` | gateway issuer (the platform's public URL, same as STS tokens) |
| `aud` | the connector audience, equal to the `aud` of the exchanged bearer token |
| `sub` | the `sub` of the exchanged bearer token (the person) |
| `act` | `{"sub": "app:<app_id>@<release_id>"}` |
| `ty_app`, `ty_ver`, `ty_tenant` | app id, release id, tenant |
| `ty_scope` | exactly one canonical scope, `tool:<connector>/<tool>:<access>` |
| `ty_tok` | base64url without padding of SHA-256 over the exact bearer token string in `Authorization` |
| `jti` | UUIDv4, new for every call |
| `iat`, `nbf`, `exp` | `nbf = iat`; `exp − iat ≤ 60` seconds (gateway setting `PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL`, 10–60) |

Keys: the gateway JWKS at `<issuer>/.well-known/jwks.json` (the same keys as STS tokens, rotated
with an activation delay so verifiers can cache them).

## Verification (normative)

A verifier MUST run these checks in this order and refuse with the given code on the first
failure:

| # | Check | Code |
|---|---|---|
| 1 | Header present (only in `enforce` mode is absence an error) | `missing` |
| 2 | Compact JWS with three parts, JSON header and claims | `malformed` |
| 3 | `alg` is `ES256`, key found by `kid` is a P-256 key, signature valid | `signature` |
| 4 | `typ` is `papaia-studio-context+jwt` | `malformed` |
| 5 | `iss` equals the configured issuer | `issuer` |
| 6 | `aud` is a single string equal to the server's audience | `audience` |
| 7 | `exp`, `nbf`, `iat` within leeway (≤ 10 s) | `expired` |
| 8 | `exp − iat ≤ 60` | `lifetime` |
| 9 | `jti` not seen within the last 120 s | `replay` |
| 10 | `ty_tok` equals SHA-256 (base64url, no padding) of the presented bearer token | `token_binding` |
| 11 | `sub` equals the bearer token's `sub` | `subject` |
| 12 | When the server knows the tool being called: `ty_scope` names that tool | `scope` |

The Python package `papaia-studio-context-verifier` (`packages/context-verifier`, dependency
`pyjwt[crypto]` only) implements these checks. Its test vectors
(`packages/context-verifier/vectors/v1.json`: a fixed P-256 test key, valid and invalid cases with
the expected code) are the shared truth for implementations in other languages: copy them into
your test suite with attribution.

### Never a bearer token

The assertion is signed with the gateway's STS key and issuer and names the person as `sub`, like
a downstream token. A server that also accepts gateway STS tokens must check the header `typ`
(`JWT` for STS tokens) and refuse any token with a `ty_tok` claim, so an assertion seen in a header
or log can never be used as a bearer token ([conformance §2](conformance.md#2-token-validation)).
The gateway also refuses to send an assertion whose audience equals the audience of a
`gateway_sts` connector of the same tenant (security event `context_assertion_audience_refused`).

## Server modes

Servers that implement the verification read these variables (the names are a recommendation so
that operators find the same switches everywhere):

| Variable | Default | Meaning |
|---|---|---|
| `PAPAIA_STUDIO_CONTEXT_MODE` | `off` | `off`: ignore the header. `log`: verify and log `ty_app` and `ty_ver` per call, never refuse. `enforce`: refuse a tool call without a valid assertion with HTTP 403 or the tool error `denied: app context missing or invalid` |
| `PAPAIA_STUDIO_CONTEXT_ISSUER` | — | Expected `iss` (the platform's public URL) |
| `PAPAIA_STUDIO_CONTEXT_JWKS_URL` | — | Gateway JWKS URL |

Recommended rollout: `log` first; `enforce` only for servers that are reached exclusively through
the platform (a server also used by a chat client directly would refuse those calls). The default
stays `off` until each server opts in (deferred register, contract §9.3).

The papaia MCP servers (Paperless, Qdrant, wiki) gain this verification on separate branches
prepared for their maintainers (contract §8, EXT-1); until those are released, the header is
ignored by them.

## What the platform logs

The gateway decision log records the call as usual (pseudonymous person, app, release, scope,
decision). When the source refuses a call (HTTP 401/403 or a tool error starting with `denied`,
`forbidden` or `access`), the app receives `downstream_denied` and the decision log records
`allow` with `downstream=denied`, so an audit can show which side refused.

## Privacy

The assertion contains no names, groups or roles: only the subject identifier already present in
the bearer token, app and release ids and the tool. Servers that log `ty_app` should treat that log
like their other access logs (retention, access, works-council agreement).
