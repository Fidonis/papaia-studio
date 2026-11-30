---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: product owner; workshop simulations (security officers, data protection officers, auditors); maintainers of the papaia MCP servers; spec §4; ADR-0002, ADR-0020
informed: operators of the papaia add-on, connector authors
---

# The person's rights reach the source through token exchange; an app context assertion adds attribution

## Context and problem statement

The product promise is that an app never acts with more than the signed-in person's rights,
down to the MCP server. The papaia MCP servers (Paperless, Qdrant, wiki, knowledge map) validate
tokens of the papaia Keycloak and enforce their own rights model from `groups`, `roles` and
`preferred_username`. The specification's default `gateway_sts` issues gateway-signed tokens
without groups or user names; none of those servers accepts them. With `token_exchange` the
servers see the person's own token and enforce the person's rights unchanged, but they cannot tell
which app asks, which auditors and security officers asked for in four of five workshops.

## Decision drivers

- The person's rights must be enforced by the source, not only by the gateway.
- No second copy of rights (groups in our own tokens would duplicate the IdP and go stale).
- Per-app attribution and a second line of defence at the server, optional for servers.
- Works for Keycloak now and for Entra on-behalf-of.

## Considered options

1. Move the papaia servers to `gateway_sts`: second issuer per server, rights lookup by `sub` via
   an IdP admin API, groups in our tokens.
2. Keep `token_exchange` for OIDC resource servers and add a short-lived, gateway-signed **app
   context assertion** next to the exchanged token.
3. Keep `token_exchange` without attribution.

## Decision outcome

Chosen option 2. `token_exchange` is the default for OIDC resource servers that already enforce
rights from IdP tokens; `gateway_sts` stays the default for new, third-party or non-OIDC
connectors that implement the conformance rules. For every tool call over `token_exchange` (and
`legacy_passthrough`) the gateway sends `X-Papaia-Studio-Context`: an ES256 JWT with `iss` (gateway),
`aud` (connector audience), `sub` (equal to the exchanged token's `sub`), `act.sub =
app:<app>@<release>`, `ty_app`, `ty_ver`, `ty_tenant`, exactly one `ty_scope`, `ty_tok` (SHA-256 of
the bearer token it accompanies), `jti`, and a lifetime of at most 60 seconds. It grants nothing:
rights still come from the bearer token. Servers may ignore it, log it, or enforce it. A small
verifier package and test vectors define correct verification. The real-source rights proof (M2)
shows that the source refuses what the person may not see.

### Consequences

- Good, because the source enforces the person's rights without any server change, and servers
  that opt in get per-app logs and a tool-level check.
- Good, because `ty_tok` binds the assertion to one bearer token, so assertions cannot be moved to
  another person's token.
- Bad, because the exchanged token carries all of the person's rights for that audience; the
  per-tool limit is enforced by the gateway and, only when enforcing, by the server.
- Neutral, because Keycloak 26.2 or later (standard token exchange) and correct audience mappers
  are required; the contract puts the mappers into the templates.

### Confirmation

Gateway tests for the assertion's claims and lifetime; verifier tests over the shared vectors; the
rights-proof suite (M2) with two people and three real servers; server-side tests in the external
repository branches.

## More information

Contract §4 M2, §5 S1, §8 EXT-1. Revisit when a server needs per-tool narrowing that the bearer
token cannot express.
