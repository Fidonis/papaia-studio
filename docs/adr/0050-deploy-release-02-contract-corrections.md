---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: release 0.2 contract §4 M2, M3, M6, §5 S7, KM-3, C1, C7, B-4EYES; ADR-0034; ADR-0035; ADR-0036; ADR-0044
informed: gateway, control-plane, console and docs builders, operators of the papAIa add-on
---

# Deployment of release 0.2: corrections to the contract

## Context and problem statement

While building the deployment items of release 0.2, seven statements of the contract turned out to
be wrong or incomplete against the code and the servers they describe. Following them literally
would ship configuration that silently does nothing or fails at the first call. This record fixes
each one minimally.

## Decision outcome

1. **Knowledge-map audience variable (KM-3).** The knowledge-map MCP server reads the allowed
   authorised parties from `OIDC_ALLOWED_AZP`, not `KM_ALLOWED_AZP`. The connector header and the
   add-on README name `OIDC_ALLOWED_AZP`.

2. **Seeded `token_exchange` connectors need an exchange block (B-4EYES, M3).** The gateway refuses
   a `token_exchange` connector without `token_exchange` (`kind`, `token_endpoint`, `client_id`,
   `client_secret_ref`, `audience`). The add-on cannot know the operator's issuer, so its seed
   documents carry the placeholder endpoint
   `https://auth.example.com/realms/papaia/protocol/openid-connect/token` with
   `client_secret_ref: env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET`. An unchanged placeholder fails
   closed: it is not on the token-endpoint allowlist (default: the endpoint discovered from the
   issuer), so no token is ever sent to it. The add-on README tells the operator to replace it
   before the first start.

3. **Seed directory layout (B-4EYES).** The contract described the seed as the existing
   `connectors.yaml` files. The control plane reads `<tenant>/<collection>/<name>.yaml` with the
   API body as the document (ADR-0035), and refuses unknown fields such as `tools` and
   `description`. The add-on therefore mounts `integration/papaia-studio/seed/` (documents for
   `default/connectors/`), the optional connectors ship their seed documents in
   `papaia-studio-optional/seed/`, and a deploy test keeps each seed document equal to the
   connection fields of its `connectors.yaml` entry. Tools are pinned after the first start. The
   standalone stack mounts the empty `deploy/compose/catalog-seed/`.

4. **Back-channel logout URL (M6).** The add-on's Keycloak client template sets the relative URL
   `/gw/v1/auth/backchannel-logout` (Keycloak resolves it against the client's root URL, which the
   operator sets to the public origin). The development realm uses the internal URL
   `http://gateway:8080/gw/v1/auth/backchannel-logout`, because Keycloak reaches the gateway over
   the Compose network, not through the TLS proxy. Both set `frontchannelLogout: false`:
   Keycloak skips the back channel while front-channel logout is enabled.

5. **SCIM is not reachable from outside in this release (M6).** The control plane serves
   `/scim/v2`, but neither proxy nor the gateway forwards it; the control plane is internal only.
   The deployment generates `PAPAIA_STUDIO_SCIM_TOKENS` for the development stack and the add-on
   README says that SCIM provisioning needs a route that does not exist yet. Adding it is a
   gateway change (forward `/scim/v2/*` with the bearer token, no session) and is reported to the
   integration.

   *Update (integration):* the gateway now forwards `/scim/v2/*` (`routes_scim.py`: bearer token
   required, no principal assertion, refused with a session cookie or from a cross-site browser
   context, 1 MiB body limit, per-address rate limit), and Caddy, the add-on's nginx and the Helm
   ingress route `/scim/v2` to the gateway. SCIM is reachable at `<public URL>/scim/v2`.

6. **Rights proof (M2).** Each synthetic person publishes the same bundle as a private app instead
   of both opening one shared release: the proof is what the *source* returns for a person, which
   does not depend on who published the app, and reach and review are covered by the full-stack
   suite. The Qdrant MCP server matches its access list against realm and client roles, not
   groups, so the overlay's groups `rp-finance` and `rp-sales` carry realm roles of the same name.
   The overlay pins Qdrant 1.17.0 instead of 1.15.5 because the Qdrant MCP server's client refuses
   a server more than one minor version older.

7. **Mock Entra (S7).** The overlay lives at `deploy/compose/docker-compose.entra-mock.yml` with the
   mock in `deploy/compose/mock-entra/`. An `entra_obo` connector cannot be created through the API
   by one person, so the overlay mounts its own seed directory with the connector `idp-obo`, and
   the mock has a third user `entra-admin` with the app roles `platform_admin` and
   `connector_admin` to pin its tools.

### Consequences

- Good: no seeded connector, mapper or route claims more than the code does; every correction is
  covered by a deploy test.
- Bad: the add-on operator must edit the seed documents before the first start. (SCIM
  provisioning was manual until integration added the gateway pass-through; see item 5.)
