---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Gateway as backend-for-frontend and security token service

## Context and problem statement

Apps built on papaia Studio are written by employees with varying experience, often with the help of an
LLM, and must be treated as untrusted code. They still need to read and write company data through
connectors (MCP servers, curated data views), call LLMs and store records. How do apps get access
to these downstream systems without ever holding credentials, and how is every call checked against
the user's rights, the app's approved permissions and the data-class policy
([spec §1, §4, §5](../architecture/spec.md))?

## Decision drivers

- No credentials in apps and no identity-provider token in the browser (spec principle 2).
- Enforcement, not declaration: every permission is checked server-side on every call (principle 1).
- Downstream systems must be able to tell *which user*, acting through *which app release*, with
  *which scopes*, made a call (confused-deputy protection).
- Works with any OIDC provider, including Microsoft Entra ID with group overage.

## Considered options

1. Gateway as backend-for-frontend (BFF) and security token service (STS) minting short-lived,
   audience-bound JWTs per downstream call
2. Pass the user's IdP access token through to connectors
3. Give each app its own service credential per connector

## Decision outcome

Chosen option: **1, gateway as BFF and STS.**

- The gateway performs the OIDC Authorization Code flow with PKCE and keeps IdP tokens server-side,
  encrypted at rest (AES-GCM). The browser holds only an opaque `__Host-ty_session` cookie
  (HttpOnly, Secure, SameSite=Lax) plus a double-submit CSRF token.
- For every downstream call the gateway evaluates the effective rights and mints an ES256 JWT with
  `aud=<connector audience>`, `sub=<user>`, `act={"sub":"app:<app_id>@<version>"}`, `ty_app`,
  `ty_ver`, `ty_scope` and `exp ≤ 300 s`. Keys rotate; the JWKS is published at
  `/.well-known/jwks.json` with two active keys during rotation.
- Connectors declare an `auth_mode`: `gateway_sts` (default), `token_exchange` (RFC 8693 / Entra
  on-behalf-of for downstreams that require IdP tokens), `service_view` (credential only in
  connector configuration) or `legacy_passthrough` (flagged red, forbidden for classes ≥ `personal`).
- Configured admin and break-glass roles are never copied into minted tokens.

### Consequences

- Good, because a compromised or malicious app never sees a credential it could exfiltrate.
- Good, because every token is bound to one connector audience, one app release and the exact
  scopes of the call, so a connector can reject replay to another audience and over-broad calls.
- Good, because the actor chain (`act`) makes the app visible in downstream audit logs.
- Bad, because connectors must validate gateway JWTs (JWKS, `aud`, `ty_app`, `ty_scope`); existing
  MCP servers may need a small adapter, or `token_exchange` must be used.
- Bad, because the gateway becomes a critical component: it must be stateless, horizontally
  scalable and its signing keys protected (KMS supported).

### Confirmation

Gateway tests cover token audience, lifetime, scope minimisation, role deny-list and key rotation;
the security test suite includes confused-deputy and CSRF cases ([spec §14](../architecture/spec.md)).

## Pros and cons of the options

### Pass the IdP token through

- Good, because it needs no token minting.
- Bad, because the token reaches places the user's full rights should not reach, cannot carry the
  app identity or scope restriction, and usually has a broad audience.

### Per-app service credentials

- Good, because downstream configuration is simple.
- Bad, because the downstream sees the app, not the user: user rights cannot be enforced, every app
  multiplies secrets, and rotation and revocation become unmanageable.
