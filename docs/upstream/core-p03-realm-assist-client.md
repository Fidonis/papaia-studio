# CORE-P03: realm client `papaia-studio-assist` and token exchange for `assist-gate`

| | |
|---|---|
| Target | `papaia` (core), realm template of the identity provider |
| Status | draft, not filed |
| IDs | Studio ADR-0072 (apps as assistant capabilities), ASSIST-P01, ASSIST-P02 |
| Dependencies | papaia-assist's gate client `assist-gate` (exists in Assist's setup) |
| Patch | follows when the core maintainers agree on the client names |

## Problem

Studio's assistant channel (`/gw/v1/assistant/...`) accepts only the person's token exchanged
for Studio's assistant audience. Today an operator has to create that audience and the exchange
permission by hand in every installation (guide `docs/guides/de/assistenz-verbinden.md`,
section 1). A manual step that touches token exchange is easy to get wrong in a way that widens
access: a second audience in the same token, a mapper that copies every audience, or an exchange
permission for every client.

## Proposal

Add to the core realm template, active when both Studio and Assist are installed:

1. A client `papaia-studio-assist`: bearer-only (no login, no redirect URIs, no direct grants,
   no service account). It exists only as an **audience**.
2. A token-exchange permission (RFC 8693, fine-grained client permission `token-exchange` on
   `papaia-studio-assist`) that allows **only** the client `assist-gate` to exchange a person's
   token for this audience.
3. An audience mapper scoped to the exchange so that the exchanged token carries **exactly one**
   audience, `papaia-studio-assist`, with `azp` `assist-gate`, `sub` the person, and a lifetime
   of at most 300 seconds. Studio refuses tokens with more than one audience.
4. The same claims as the console login: groups, department, `person_id` (CORE-P01) and the
   attributes the installation maps for Studio (`PAPAIA_STUDIO_CLAIM_*`). No `client_id` claim
   (Studio refuses service-account tokens on this channel).
5. Defaults on the Studio side need no change: `PAPAIA_STUDIO_ASSISTANT_AUDIENCE=papaia-studio-assist`,
   `PAPAIA_STUDIO_ASSISTANT_AUTHORIZED_PARTIES=assist-gate`.

## Related owner decisions (recorded, no change needed in the core)

- Draft links from an assistant stay as they are: sealed, valid 24 hours, bound to the person,
  leading to `/my-apps/new` in the console (ADR-0072, phase 2). The realm needs no extra client
  or redirect for them; the console's existing login client serves the link.
- The ceiling in direct conversations stays the tenant setting: preset field
  `assistant_max_class` (default `internal`, never above `personal`). The realm carries no
  per-assistant or per-client class; the exchanged token only proves who asks.

## Acceptance criteria (tests)

- A realm built from the template: `assist-gate` exchanges a person's token for audience
  `papaia-studio-assist`; the result has `aud == "papaia-studio-assist"` (one value), `azp ==
  "assist-gate"`, `exp - iat <= 300` and no `client_id`.
- Any other client (console, Flow, a service account) asking for the same audience is refused by
  the identity provider.
- `papaia-studio-assist` cannot log in and has no secret usable for a client-credentials grant.
- Without Assist installed, the client and the permission are absent.

## Security impact

Narrows a manual, error-prone setup to one reviewed template entry. The exchange stays bound to
one client and one audience; the person's own rights remain the upper bound of every assistant
call, and Studio still requires Assist's signed context on every call.
