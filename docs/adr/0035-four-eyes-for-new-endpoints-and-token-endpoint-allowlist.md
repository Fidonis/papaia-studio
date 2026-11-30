---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0030; internal security review 2026-11
informed: connector administrators, operators
---

# Four eyes for every new data-flow endpoint, and an operator allowlist for token endpoints

## Context and problem statement

ADR-0030 put changes of existing connectors, data sources, views and model aliases behind a
second person, but let creation apply at once because no approved app can use a new entry before a
review. That reasoning misses secrets: a new `token_exchange` connector whose `token_endpoint`
points to a host of one administrator, with `client_secret_ref` naming the gateway's own client
secret, sends the secret and a person's IdP token to that host on the first call. Pinning tools
contacts a new connector URL; a new data source or model alias uses a stored credential.

## Decision drivers

- One person must not be able to move a platform secret or a person's token to a new address.
- Organisations with one administrator must still be able to install.
- The operator, who controls the host and its secrets, is the trust root.

## Considered options

1. Four eyes for creation of connectors, data sources and model aliases; namespaced secret
   references; an operator-level allowlist of token endpoints (default: the IdP's own); a
   read-only seed directory mounted by the operator for first installation.
2. Forbid secret references in the console and API entirely; configure secrets only on the host.
3. Keep creation direct and rely on the trail.

## Decision outcome

Chosen option 1. Creating a connector, data source or model alias stores a pending change and a
disabled placeholder that is excluded from the policy bundle until a second person approves.
Views are created directly (no address, no secret). Secret references are limited to
`env:PAPAIA_STUDIO_SECRET_*`, `file:/run/secrets/papaia-studio/*` and the gateway's OIDC client
secret, the last only together with an allowlisted token endpoint. The gateway refuses every token
exchange to an endpoint outside `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` (default: the discovered
token endpoint of the configured issuer) before any network request, and optionally every outbound
host outside `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`, which closes the open item of ADR-0030. Documents
in `PAPAIA_STUDIO_CP_CATALOG_SEED_DIR` create missing entries at start-up without a second person,
never change existing ones.

### Consequences

- Good, because no single person, console session or CLI token can redirect a secret or a token.
- Good, because a one-administrator organisation installs through the seed directory.
- Bad, because adding a connector now needs two people; bulk onboarding goes through the seed
  directory or one approval per entry.
- Neutral, because option 2 would have blocked legitimate per-connector secrets.

### Confirmation

Control-plane tests for pending creation, exclusion from the bundle and approval; gateway tests that
assert zero outbound requests for a refused token endpoint.

### Amendment (third review round, ADR-0053)

"Views are created directly" did not hold. The premise that no approved app can use a new entry
before a review fails for risk tier G: public and internal data need no reviewer, so one
administrator could define a view over an approved HR source with `data_class: public`, and an
app reading it could be published at tier G without review. The frame label then stayed public,
and mail and model routing let the data out. Creating a view is now a pending change like a
connector (nothing is stored until a second person approves), and a newly pinned tool starts at
the strictest protection until a data owner confirms the proposed one. See ADR-0053.

## More information

Contract §3 B-4EYES.
