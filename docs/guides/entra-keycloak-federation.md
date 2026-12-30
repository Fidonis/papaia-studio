# Entra ID federated through Keycloak

Recommended setup for organisations that sign in with Microsoft Entra ID and run papaia Studio as
part of a papaia stack (contract §5 S7). People sign in with their Entra account; Keycloak brokers
the sign-in, keeps one identity world for the platform, the chat client and the MCP servers, and
performs the token exchange that carries each person's rights down to Paperless, Qdrant and the
wiki. Direct Entra sign-in is described in [entra-id.md](entra-id.md).

> **What was tested.** Keycloak with token exchange and the papaia MCP servers was tested with the
> rights-proof suite. The Entra side was tested against a mock of Entra's OIDC endpoints, not
> against a real tenant. Run the [rights-proof acceptance protocol](../operations/rights-proof-acceptance.md)
> once federated.

## Why federation is the default recommendation

| | Entra directly | Entra via Keycloak |
|---|---|---|
| Person's rights in papaia MCP servers | Not possible (they validate Keycloak tokens) | Yes, `token_exchange` |
| Subject identifier | `oid` (must be configured) | Keycloak user id, stable |
| Group names | Object ids only | Mapped to readable Keycloak groups |
| Group overage | Graph lookup needed | Handled once at broker sign-in by mappers |
| Back-channel sign-out to the platform | Not sent by Entra | Sent by Keycloak |
| One more component to run | – | Keycloak (already part of the papaia stack) |

## 1. Entra: app registration for Keycloak

Entra administration centre → App registrations → New registration:

- Redirect URI (Web): `https://<keycloak>/realms/<realm>/broker/entra/endpoint`
- Client secret; delegated permissions `openid`, `profile`, `email`, and `GroupMember.Read.All` if
  Keycloak should resolve group overage; administrator consent.
- Optional claim `groups` (security groups) in the ID token.

## 2. Keycloak: identity provider

Realm → Identity providers → OpenID Connect v1.0 (alias `entra`):

| Setting | Value |
|---|---|
| Discovery endpoint | `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration` |
| Client id / secret | from step 1 |
| Client authentication | Client secret sent as post |
| Default scopes | `openid profile email` |
| Sync mode | `FORCE` (attributes and group mappers re-applied at every sign-in) |
| Trust email | on, if Entra is authoritative for e-mail addresses |
| `First broker login flow` | a flow that links existing users by e-mail only after review, or creates new users |
| `Hide on login page` | optional; set Entra as the default IdP (`kc_idp_hint=entra`) for a one-click sign-in |

Mappers on the identity provider:

- **Username**: `${CLAIM.preferred_username}` (or `${CLAIM.oid}` when user principal names change).
- **Attribute `entra_oid`** from claim `oid`, so the link to Entra stays visible.
- **Group mappers** ("Advanced claim to group"): one mapper per Entra group object id to a readable
  Keycloak group (`purchasing`, `rp-finance`, `papaia-studio-q2`, …). The papaia MCP servers and the
  platform's role mapping then use readable names.
- Optional: department and the § 203 clearance attribute `ty_professional_secret` as user
  attributes.

## 3. Keycloak: session times and token exchange

The platform session lasts at most 8 hours with a 1-hour idle timeout. The refresh token from
Keycloak must outlive it, otherwise people are thrown out mid-shift:

| Realm setting | Value |
|---|---|
| SSO Session Idle | **≥ 1 hour** (the gateway's idle timeout) |
| SSO Session Max | **≥ 8 hours** (the gateway's session lifetime) |
| Access Token Lifespan | 5 minutes (short is fine: the gateway refreshes) |
| Client session idle / max on `papaia-studio-gateway` | unset (inherit) or the same values |

Token exchange: Keycloak ≥ 26.2 with standard token exchange enabled on the client
`papaia-studio-gateway`, and one audience mapper per MCP server (`mcp-paperless`, `mcp-qdrant`,
`wiki-mcp`, `mcp-knowledge-map`). The add-on's Keycloak client template contains them. The exchange
happens inside Keycloak; Entra is not involved after sign-in.

Back-channel sign-out: set the client's `Backchannel logout URL` to
`https://<shell>/gw/v1/auth/backchannel-logout` with "session required" on. When a session ends in
Keycloak (sign-out, administrator action, user disabled), the platform ends the matching sessions
and, for a full sign-out of the person, revokes CLI and builder grants within seconds
([deprovisioning.md](../operations/deprovisioning.md)).

## 4. Gateway settings

```bash
PAPAIA_STUDIO_OIDC_ISSUER=https://<keycloak>/realms/<realm>
PAPAIA_STUDIO_OIDC_CLIENT_ID=papaia-studio-gateway
PAPAIA_STUDIO_CLAIM_GROUPS=groups
PAPAIA_STUDIO_CLAIM_ROLES=realm_access.roles
# PAPAIA_STUDIO_CLAIM_SUBJECT stays `sub` (the Keycloak user id is stable)
```

## 5. Leavers

Disable the user in Entra **and** let Keycloak notice it: with sync mode `FORCE` the next broker
sign-in fails, but an existing Keycloak session lives on until it expires. For immediate effect:

- provision users from Entra to Keycloak (SCIM or a directory sync) so that disabling in Entra
  disables in Keycloak, which sends back-channel sign-out to the platform; or
- end the access in *Administration > Overview* ([deprovisioning.md](../operations/deprovisioning.md#end-access-at-once)).

## Checklist

- [ ] Entra app registration for Keycloak, groups claim, administrator consent
- [ ] Keycloak identity provider `entra`, sync mode `FORCE`, group mappers to readable groups
- [ ] SSO Session Idle ≥ 1 h, SSO Session Max ≥ 8 h
- [ ] Token exchange and audience mappers present (add-on template)
- [ ] `Backchannel logout URL` set on `papaia-studio-gateway`
- [ ] Leaver path tested: disable in Entra → no access within the documented time
- [ ] Rights-proof protocol run
