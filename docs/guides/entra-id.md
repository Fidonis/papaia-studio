# Sign-in with Microsoft Entra ID (directly)

This guide connects papaia Studio directly to Microsoft Entra ID (formerly Azure AD) as its OpenID
Connect provider (contract §5 S7). The alternative, recommended where a papaia stack with Keycloak
exists, is Entra as an identity provider **inside Keycloak**:
[entra-keycloak-federation.md](entra-keycloak-federation.md).

> **What was tested.** The direct Entra path was tested end to end against a mock of Entra's OIDC
> endpoints, token formats (including group overage) and Microsoft Graph
> (`deploy/compose/mock-entra/`, `tests/e2e/entra/entra.spec.ts`). It has **not** been tested
> against a real Entra tenant in this project's CI. Run the
> [rights-proof acceptance protocol](../operations/rights-proof-acceptance.md) on your tenant before
> a pilot.

## 1. App registration for the gateway

In the Entra administration centre → App registrations → New registration:

| Setting | Value |
|---|---|
| Name | `papaia Studio` |
| Supported account types | Accounts in this organisational directory only |
| Redirect URI (Web) | `https://<shell>/gw/v1/auth/callback` |
| Certificates & secrets | A client secret (or certificate); store it as `PAPAIA_STUDIO_OIDC_CLIENT_SECRET_FILE` |

API permissions (delegated): `openid`, `profile`, `email`, `offline_access`, and
**`GroupMember.Read.All`** (Microsoft Graph) for group overage. Grant administrator consent.

Token configuration:

- Add the optional claim **`groups`** ("Security groups", emitted as object ids) to ID and access
  tokens. Group names are not in Entra tokens; map object ids to roles and app audiences.
- Optionally add app roles (for example `platform_admin`, `killswitch`) and assign groups to them;
  they arrive in the `roles` claim.

## 2. Gateway settings

```bash
PAPAIA_STUDIO_OIDC_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
PAPAIA_STUDIO_OIDC_CLIENT_ID=<application (client) id>
PAPAIA_STUDIO_OIDC_SCOPES="openid profile email offline_access"
PAPAIA_STUDIO_CLAIM_SUBJECT=oid          # Entra's `sub` differs per application; `oid` is stable
PAPAIA_STUDIO_CLAIM_GROUPS=groups
PAPAIA_STUDIO_CLAIM_ROLES=roles
PAPAIA_STUDIO_ENTRA_GROUP_OVERAGE=true
PAPAIA_STUDIO_GRAPH_BASE_URL=https://graph.microsoft.com/v1.0   # national clouds differ
```

**Why `oid`.** Entra issues a pairwise `sub`: the same person has a different `sub` in every
application. The platform's subject is used across the gateway, the control plane, the trail and
the integrations; `oid` (the object id of the user in the tenant) is the same everywhere. Set
`PAPAIA_STUDIO_CLAIM_SUBJECT=oid` **before** the first sign-in; changing it later makes every
person a new subject (owners, qualifications and trail pseudonyms would no longer match).

## 3. Group overage

A token carries at most about 200 groups. Above that, Entra omits `groups` and adds
`_claim_names` / `_claim_sources` instead. With `PAPAIA_STUDIO_ENTRA_GROUP_OVERAGE=true` the gateway
then calls Graph `POST /users/{oid}/getMemberObjects` with the person's delegated token (paging
through all results) and uses the result as the group list. Without it, an overage token yields
**no groups**, which fails closed: the person sees only what needs no group.

Recommendation: limit the groups in the token ("Groups assigned to the application") so overage
does not happen for normal users, and keep the Graph fallback on for administrators with many
groups.

## 4. Roles, qualifications, department

| Platform input | Entra source | Setting |
|---|---|---|
| Roles | App roles (`roles`) or groups mapped in the role mapping | `PAPAIA_STUDIO_CLAIM_ROLES`, `RoleMapping` |
| Qualification | A group per level, e.g. `group:^papaia-studio-q(\d)$` does not work with object ids; use app roles `q1`…`q4` and `PAPAIA_STUDIO_CLAIM_QUALIFICATION=roles` with a pattern, or the CSV import | `PAPAIA_STUDIO_CLAIM_QUALIFICATION` |
| Department | Optional claim or directory extension | `PAPAIA_STUDIO_CLAIM_DEPARTMENT` |
| `professional_secret` clearance (§ 203 StGB, profile `professional`) | App role or directory attribute `ty_professional_secret` | `PAPAIA_STUDIO_CLAIM_ATTRIBUTES` |

## 5. Integrations with the person's rights: on-behalf-of

For integrations that accept Entra tokens (Microsoft Graph, SharePoint, Power BI, your own APIs
protected by Entra), register them with `auth_mode: token_exchange` in Entra mode
(`mode: entra_obo`): the gateway uses the OAuth 2.0 on-behalf-of grant
(`urn:ietf:params:oauth:grant-type:jwt-bearer`, `requested_token_use=on_behalf_of`) with the
person's token and the target's scope (for example `https://graph.microsoft.com/.default`).
The token endpoint `https://login.microsoftonline.com/<tenant-id>/oauth2/v2.0/token` must be on the
token-endpoint allowlist (it is by default when it belongs to the configured issuer).

The papaia MCP servers (Paperless, Qdrant, wiki) validate **Keycloak** tokens; with Entra directly
they cannot be used with the person's rights. That is the main reason to prefer the federation
guide for papaia stacks.

## 6. Sign-out and deprovisioning

- Disabling or deleting a user in Entra stops new sign-ins at once. Running sessions end at the
  next token refresh; CLI and builder grants are revoked at the next grant refresh
  (`PAPAIA_STUDIO_GRANT_REFRESH_SECONDS`, 15 minutes by default) or immediately through SCIM
  provisioning from Entra to the control plane ([deprovisioning.md](../operations/deprovisioning.md)).
- Entra does not send OIDC back-channel sign-out to arbitrary applications; for immediate effect use
  SCIM (Entra enterprise application → Provisioning → the control plane's SCIM endpoint `/scim/v2`
  as published by your reverse proxy, token from `PAPAIA_STUDIO_CP_SCIM_TOKENS`) or end the access in *Administration > Overview* ([deprovisioning.md](../operations/deprovisioning.md#end-access-at-once)).
- In the provisioning attribute mapping, map `objectId` to `externalId`. Entra's default maps
  `mailNickname` to `externalId` and the UPN to `userName`; neither is the `oid` the gateway uses
  as `sub`, so a deactivation would mark the person inactive in the control plane but end no
  session or grant. The control plane reports such leavers as `scim.leaver_subject_never_seen`.

## Checklist

- [ ] App registration with redirect URI, secret, delegated permissions, administrator consent
- [ ] `groups` optional claim configured; overage tested with one account in many groups
- [ ] `PAPAIA_STUDIO_CLAIM_SUBJECT=oid` set before the first sign-in
- [ ] Role mapping by object id or app roles; two `platform_admin`, one `killswitch` (more per profile)
- [ ] SCIM provisioning configured (`objectId` → `externalId`) or the leaver process documented
- [ ] Rights-proof protocol run on the real tenant
