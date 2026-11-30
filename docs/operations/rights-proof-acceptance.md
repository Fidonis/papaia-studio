# Acceptance protocol: user rights down to the source

This protocol proves on a **real papaia stack** that every app call reaches the MCP servers with
the signed-in person's own rights, that the source (not only the gateway) refuses what the person
may not see, that sessions survive token expiry, that removing a group takes effect within five
minutes and that a kill switch stops calls within two seconds. It is the acceptance criterion
"rights proof" of the workshops and the manual counterpart of the automated suite
`tests/e2e/rights-proof/rights-proof.spec.ts` (contract §4 M2,
[ADR-0034](../adr/0034-user-rights-to-the-source-and-app-context-assertion.md)).

Run it before a pilot goes live, after every Keycloak or MCP server upgrade and after changes to
the token-exchange configuration. Keep the signed table with the pilot documentation.

## What the automated suite already covers

`tests/e2e/rights-proof/` runs the same steps against a Compose overlay with synthetic users
`rp-alice` (group `rp-finance`) and `rp-bob` (group `rp-sales`) and an access-token lifespan of
60 seconds, with a 12-minute refresh endurance run. It needs Docker and the public MCP server
images. The wiki leg needs a local build context of the wiki MCP server
(`PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT`); without it the suite reports the wiki leg as **skipped**,
never as passed. The two-hour run and the checks on the organisation's own stack are manual: this
protocol. The suite's last recorded run (steps 1–5 passed with all three sources, step 6 skipped)
is in [deploy/compose/rights-proof/README.md](../../deploy/compose/rights-proof/README.md).

## Preparation

| # | Item | Done |
|---|---|---|
| P1 | Two test accounts in the production Keycloak, **not** real people: `rights-proof-a` in a group that may read document A, collection C and wiki page W; `rights-proof-b` in a group that may not. Both qualified at least Q1. | ☐ |
| P2 | Document A in Paperless owned by `rights-proof-a` only; a Qdrant collection whose ACL grants read to A's group only; a wiki page under a prefix only A's group may read. Synthetic content. | ☐ |
| P3 | A released app with read permissions on the three connectors' search and read tools (for example a copy of the `document-search` template), reach covering both accounts. | ☐ |
| P4 | Connectors registered with `auth_mode: token_exchange` and the audiences `mcp-paperless`, `mcp-qdrant`, `wiki-mcp`; audience mappers present on `papaia-studio-gateway` (see the add-on README). | ☐ |
| P5 | Keycloak: access token lifespan noted (default 5 minutes; for the endurance step set the test client or realm to 60 seconds if allowed), SSO session idle ≥ 1 hour, SSO session max ≥ 8 hours. | ☐ |
| P6 | Optional: the MCP servers run the app context verification in `log` mode ([context-assertion.md](../connectors/context-assertion.md)). | ☐ |
| P7 | Record versions: papaia Studio, Keycloak, each MCP server, browser. | ☐ |

## Steps

| # | Step | Expected result |
|---|---|---|
| 1 | Sign in as `rights-proof-a`, open the app, read document A, search collection C, open wiki page W. | All three succeed. |
| 2 | Sign in as `rights-proof-b` in a second browser, repeat step 1. | Each call fails with "The source system refused this request for your account." (`downstream_denied`). In Administration → Decisions the gateway decision for these calls is **allow** with `downstream=denied`: the source refused, not the gateway. A source that hides what a person may not see (Paperless answers `not_found`, as for a missing document) shows "unavailable" instead; the right is proven when the owner reads the same id in step 1 (ADR-0052). |
| 3 | In the MCP servers' logs, find the calls of steps 1 and 2. | The servers log the person (`rights-proof-a` / `rights-proof-b`), never a service account. With P6: `ty_app` and `ty_ver` of the app release per call. |
| 4 | Endurance: keep `rights-proof-a` working in the app for **two hours**, one call at least every five minutes (a page reload or search). | No call fails, no sign-in prompt appears. The gateway refreshed the IdP token in the background (count of refreshes in the gateway log). |
| 5 | Remove `rights-proof-a` from the group in Keycloak. Repeat the calls of step 1 every 30 seconds without signing out. | Qdrant and the wiki refuse within **5 minutes**; Paperless refuses once its own group sync has run (note the time). Record the minutes. |
| 6 | Add the account back. Engage the app kill switch in the console; immediately make a call in the app. | The call is refused within **2 seconds**; the app shows the switched-off notice. |
| 7 | Lift the kill switch; deactivate `rights-proof-b` in Keycloak (with back-channel logout configured) or through SCIM. | The browser session of `rights-proof-b` ends within seconds; a CLI or builder token of the account stops working within one poll cycle (≤ 2 s after the revocation reaches the platform). |
| 8 | Optional, with P6 in `enforce` mode on one server: replay one recorded `X-Papaia-Studio-Context` header with a fresh call. | The server refuses (`replay`). |

## Sign-off

| Field | Value |
|---|---|
| Date | |
| papaia Studio version | |
| Keycloak version | |
| MCP server versions (Paperless / Qdrant / wiki / knowledge map) | |
| Access token lifespan, SSO idle, SSO max | |

| Step | Result (pass / fail / skipped, with reason) | Measured value |
|---|---|---|
| 1 | | |
| 2 | | |
| 3 | | |
| 4 | | refreshes: |
| 5 | | minutes to refusal per server: |
| 6 | | seconds: |
| 7 | | seconds: |
| 8 | | |

| Role | Name | Signature |
|---|---|---|
| Operator (platform team) | | |
| Data protection officer | | |
| Information security officer (optional) | | |

A failed step blocks the pilot until it is understood. A skipped step is recorded as skipped with
its reason; it is never recorded as passed.

## Known limits

- Paperless applies group changes when its own user and group sync runs; the five-minute bound
  applies to the gateway's exchanged-token cache and to servers that read groups from the token
  (Qdrant, wiki).
- The wiki MCP server writes as the person's own wiki account (`WIKI_ATTRIBUTION=per_user_required`,
  contract §4 M3); the platform offers `wiki_edit_page` and the read tools. A wiki edit made in this
  protocol must appear in the wiki's page history under the test person, never under a bot
  account; a person who has not linked their wiki account gets the link instead of an edit.
- A real Entra ID tenant was not part of the automated tests; with Entra directly, repeat this
  protocol with on-behalf-of connectors ([entra-id.md](../guides/entra-id.md)).
