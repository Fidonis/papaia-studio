# Deprovisioning: when someone leaves or loses access

When a person leaves the organisation or changes roles, their access must end everywhere: browser
sessions, the command line, chat clients that build apps, and exchanged tokens held by the gateway.
In release 0.1, CLI and builder grants could outlive a deactivation by up to 12 hours (review
finding SR-10). Release 0.2 closes that gap (contract §4 M6,
[ADR-0036](../adr/0036-identity-deprovisioning-and-revocation-feed.md)).

## How access ends

| Trigger | What happens | How fast |
|---|---|---|
| Sign-out of the identity provider session (Keycloak back-channel logout) | The gateway deletes the matching session (by `sid`); for a full sign-out (only `sub`), all sessions, CLI and builder grants and cached exchanged tokens of the person | Seconds |
| SCIM: user deactivated or deleted | Control plane records a revocation; every gateway replica applies it at the next poll | ≤ 2 seconds |
| SCIM: group membership changed | The person's grants are marked; groups and roles are refreshed before the next use | Next call |
| Administrator: Administration → Users → "End all sessions and sign-ins" | Same as a full sign-out, with a recorded reason (step-up, trail `principal.access_revoked`) | ≤ 2 seconds |
| Kiosk device revoked | All sessions on that device | ≤ 2 seconds |
| Nothing of the above (user only disabled in the identity provider, no SCIM, no back-channel logout) | Browser sessions end at the next token refresh; grants are re-checked against the control plane every `PAPAIA_STUDIO_GRANT_REFRESH_SECONDS` (default 900) | ≤ 15 minutes |

Apps see only `session_expired`. Security events: `backchannel_logout_rejected` (invalid logout
token), `grant_revoked_deprovisioned`.

## Set-up

1. **Back-channel logout** (Keycloak): on the client `papaia-studio-gateway`, set the back-channel
   logout URL to `https://<shell>/gw/v1/auth/backchannel-logout` and turn on "Backchannel logout
   session required". The papaia add-on's client template and the development realm already do
   this. The reverse proxy must pass the path to the gateway without session or CSRF checks.
2. **SCIM** (recommended): provision users and groups from the directory (Entra, a directory sync
   in Keycloak, an HR system) to the SCIM endpoint `<public URL>/scim/v2` (the gateway passes it
   to the control plane) with a token from `PAPAIA_STUDIO_CP_SCIM_TOKENS`. Deactivations and group changes then take effect within seconds.
   **Map the subject.** The control plane ends sessions and grants by the SCIM `externalId`
   (falling back to `userName`), so `externalId` must carry exactly the claim the gateway maps to
   `sub` (`PAPAIA_STUDIO_CLAIM_SUBJECT`): with Entra the object id (`objectId`), not Entra's
   default `mailNickname`; with Keycloak the user id. SCIM sends `active` as a JSON boolean or as
   the string `"true"`/`"false"`; any other value is refused with `400 invalidValue`. A leaver
   whose subject never signed in through the gateway raises the security event
   `scim.leaver_subject_never_seen` and notifies the platform administrators; check the mapping
   when you see it for someone who did use the platform.
3. **Grant refresh**: keep `PAPAIA_STUDIO_GRANT_REFRESH_SECONDS` at 900 or lower (range 60–3600).
   It bounds how long a CLI or builder grant can be used after a change that reached neither
   back-channel logout nor SCIM.

With Entra directly (no Keycloak), Entra does not send back-channel logout; use SCIM provisioning
or the administrator action ([entra-id.md](../guides/entra-id.md)).

## Leaver checklist

1. Disable the account in the identity provider (and in the directory that feeds SCIM).
2. Check Administration → Users: the person shows as inactive; if not within a minute, use
   "End all sessions and sign-ins".
3. Hand over the person's apps (owner role, deputies): the leaver handling opens handover tasks for
   every app, review and data-owner role the person held (unchanged since 0.1).
4. Check the role minimums of the active profile (overview tile "Required roles").
5. Keep the trail: the person's actions remain pseudonymised in the audit trail for the retention
   period; their personal store data in apps follows each app's retention.

## Verify

The full-stack test `user-story-identity.spec.ts` deactivates a user in the development Keycloak
and checks that the browser session and a CLI token stop within 5 seconds. On a real installation,
the [rights-proof acceptance protocol](rights-proof-acceptance.md) includes the same check
(step 7).
