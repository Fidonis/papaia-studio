---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: backlog-0.2 contract; ADR-0034, ADR-0035, ADR-0036, ADR-0039, ADR-0041, ADR-0042, ADR-0043, ADR-0044, ADR-0046, ADR-0049, ADR-0050
informed: control-plane, console, deploy and docs-templates maintainers
---

# Gateway choices where the release 0.2 contract left room

## Context and problem statement

The release 0.2 contract (`docs/architecture/backlog-0.2-contract.md`) fixes routes, tables and
codes for the gateway. Building them showed places where the contract is silent, where the chosen
library cannot do what it says, or where two statements meet in a way it did not foresee. This
record states what the gateway does there, so control plane, console, deploy and docs describe the
same behaviour.

## Decision drivers

- Data never leaves through apps; a source always sees the signed-in person's rights.
- Fail closed: an unknown device, endpoint, host or format never widens access.
- No silent downgrade: what the gateway cannot do safely, it refuses with a clear message.

## Decisions

1. **MS SQL encryption (M7).** The gateway uses `python-tds` (pure Python, MIT; no ODBC stack in
   the image). It speaks TDS 7.4, so the contract's default `encrypt=strict` (TDS 8.0, TLS before
   the first protocol byte) is not available. A source with `encrypt=strict` (also the default when
   the DSN names none) is refused with "encrypt=strict is not supported by the driver; use
   encrypt=on". `encrypt=on` encrypts the whole session after the pre-login exchange and always
   verifies certificate and host name (`PAPAIA_STUDIO_MSSQL_CA_FILE`, else the system bundle);
   `trust_server_certificate` may only be `false`. Moving to TDS 8 needs a different driver and is
   deferred. The password-free `mssql://` reference may be given literally in `dsn_ref`
   (ADR-0049).
2. **Placeholders in view SQL (M7).** `:name` placeholders are compiled to the drivers' `%(name)s`
   form, every other `%` is doubled; statements written with `%(name)s` (release 0.1 PostgreSQL
   views) pass unchanged; mixing both styles is refused. The statement guard runs before every
   execution, not only at validation.
3. **User context defaults (S5).** A `user_context` source without a `user_context` block uses the
   documented defaults (`preferred_username`, groups on). A sign-in without the configured claim is
   refused with `unavailable`, never sent with an empty user.
4. **Downstream denials (M2).** The MCP Python SDK reports a tool's exception as
   `Error executing tool <name>: <message>`. The contract's "text starts with `denied` /
   `forbidden` / `access`" is applied to the tool's own message after that prefix; otherwise no
   SDK-based server could ever be recognised. The decision log records `allow`, the reason
   `downstream_denied` and `details.downstream_denied = 1`.
5. **Revocation feed start (M6).** A gateway database without a feed position starts at the
   control plane's current `revocation_seq`: entries from before the gateway existed concern
   sessions it never had. The position is persisted after every page; every effect is idempotent,
   so a crash replays at most one page. An empty page after a gap (rolled-back writes) continues
   from the feed's own `last_seq`.
6. **Grant refresh (M6).** A grant is marked for refresh by clearing `identity_refreshed_at`; the
   next use re-reads `GET /internal/v1/tenants/{t}/principals/{sub}`. `404` and `active: false`
   revoke the grant (fail closed, ADR-0049); an unreachable control plane keeps the snapshot,
   bounded by `PAPAIA_STUDIO_OAUTH_GRANT_MAX_AGE`, because a refresh outage must not lock every CLI
   user out while the feed still ends deactivated people's grants.
7. **Back-channel logout tenant (M6).** Logout tokens carry no tenant. The gateway applies them to
   `PAPAIA_STUDIO_TENANT_DEFAULT`. Deployments with `PAPAIA_STUDIO_CLAIM_TENANT` (several tenants on
   one IdP) and Entra deployments that map the subject from `oid` (S7) are not covered: there the
   logout token's `sub` is not the session subject. Both still end sessions through the
   revocation feed (SCIM, administrator revoke). Logout tokens are also reported to the control
   plane (`logout_session` / `logout_all`) so other replicas follow.
8. **Kiosk device state (S9).** Migration 4 stores `kind` and `kiosk_device_id` on sessions; the
   device's limits (idle seconds, maximum minutes, export, allowed apps) live in the session's
   `identity` document under `kiosk`, so a token refresh keeps them. The device cookie
   `__Host-ty_device` holds `<device id>.<secret>`; the control plane stores only a hash. The
   gateway re-verifies the device at the callback, so a device revoked during sign-in gets no
   session. Enrolment codes are normalised to the control plane's `XXXX-XXXX` form. An idle kiosk
   session also ends the IdP session (RP-initiated logout with `id_token_hint`, best effort).
   `ui.copy` and `ui.openLink` limits on kiosks are enforced by the shell, which owns those
   bridge methods.
9. **Photo routes (S6).** `POST` and `GET /gw/v1/attachments` name app, release and frame in the
   headers `X-Papaia-Studio-App`, `X-Papaia-Studio-Version` and `X-Papaia-Studio-Frame`, never in
   the URL, so frame tokens do not reach proxy logs. They answer with REST status codes (400, 403,
   404) and the protocol error envelope. Uploads are decided and logged like SDK calls with the
   method `media.capture`; attachments expire with the app's `metadata.retention_days`.
10. **Mail (S12).** Attaching an export to a mail uses up its one-time download. `EHLO` names the
    sender's domain (the library default, `socket.getfqdn()`, blocks on reverse DNS and reveals the
    container's host name). A relay without STARTTLS gets nothing; implicit TLS needs
    `PAPAIA_STUDIO_SMTP_TLS=implicit`.
11. **Offline receipts (C2).** Receipts are kept seven days (longer than the 72 h queue age, for
    clock skew and late resends) and then purged by the maintenance job.
12. **Knowledge hints (KM-5).** The knowledge map's `/api/v1/route` answer is not specified. The
    gateway reads a list under `routes`, `results` or `sources` whose items carry `source_id` (or
    `id`) and `system` (or `name`), at most 20; anything else means "no hints". Only counts are
    logged, never the purpose.

## Consequences

- Good, because every refusal above is explicit and explained; nothing is downgraded silently.
- Bad, because MS SQL deployments that require TDS 8 cannot connect until another driver is
  adopted, and multi-tenant or `oid` deployments rely on the feed instead of back-channel logout.
- Neutral: the console shows `encrypt=on` in its MS SQL form hint; the docs name the limits.

## Confirmation

Gateway tests `test_view_sources.py` (MS SQL with a fake TDS, files, OData, Power BI),
`test_sql_guard.py`, `test_revocation.py`, `test_kiosk.py`, `test_attachments.py`,
`test_egress_mail.py` (TLS relay), `test_release02_rpc.py` (context assertion against
`packages/context-verifier`, allowlists, document classes, `downstream_denied`, knowledge hints),
`test_release02_views_rpc.py`, `test_release02_postgres.py` (migration 4 stores, offline inserts,
row-level security with the person's context) and `test_release02_units.py`.

## Amendment 2026-11-16: OData dialect is generic

Backlog item C4 (one ERP vendor through OData) is dropped. The gateway's OData dialect (`odata.py`) stays
unchanged as a generic read-only OData v2/v4 reader for REST data sources; module documentation,
tests and the guide (`docs/connectors/odata.md`) no longer refer to that vendor.
