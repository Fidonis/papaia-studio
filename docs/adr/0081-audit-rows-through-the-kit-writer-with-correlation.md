---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: information security officer, data protection officer, works council
informed: operators through the configuration reference and the add-on README
---

# Audit rows through the kit writer, with one correlation id up to the target

## Context and problem statement

Every write, send and delete has to be traceable end to end: one row at the calling module and
one at the server, with the same correlation id and the same `sub` (STU-05, PLT-19, governance
GV-01). Studio recorded writes only in its pseudonymous decision log and its own governance
trail, and both had read routes of their own. In the papaia stack `papaia-audit` is the one
place audit rows are kept and read (ISB-P16); a read route per module multiplies the places that
have to get four eyes, pseudonyms and person filters right.

## Decision drivers

- One row per write, send, delete and per refused connection call, in `papaia.audit/1`, with
  `sub`, never a token, an argument value, a title or a display name (PLT-19-A4).
- The same correlation id at Studio and at the target server (PLT-19-A1); an invalid id is
  replaced, never shortened or recorded (ISB-PLT-19-A9).
- A slow or absent `papaia-audit` never stops a write (GV-01: availability before delivery).
- No module read route for audit in the stack (PLT-64-A1); a Studio without the platform core
  keeps its own (GE-17).

## Decision outcome

- **Correlation id.** The gateway accepts `X-Papaia-Correlation-Id` with the kit's rule
  (`papaia_kit.correlation`): a valid value is kept, a missing, invalid, key-shaped or repeated
  one is replaced by a new UUIDv7. The id is echoed in the response, sent to every connector as
  the header and as `_meta.correlation_id` of the MCP `tools/call` request, and written into
  every audit row of the request.
- **Rows.** The gateway writes one `operation` row with `role: caller`, `writer:
  papaia-studio/gateway`, `identity_kind: person`, `sub`, `azp` (the client the gateway uses
  towards the target: the exchange client for token exchange, otherwise its own client),
  `catalog_id` (the platform catalog entry of the connection, otherwise the connector id),
  `operation`, `effect`, `context.app`, `data_class` and `result`. Covered: writing and deleting
  `data.call`, `egress.send` and the app store's `insert`, `update`, `delete`; refused
  `data.call` reads too. Allowed reads are not audited per call. The confirmation round of a
  write (nothing sent yet) writes no row; a refused confirmation does (`denied`,
  `confirmation_required`). A refusal by the source is `denied` with `STUDIO-RIGHT-001`, an
  outage `error`.
- **Writer.** Rows go through the kit's `AsyncAuditWriter` into `gateway.audit_outbox`
  (migration 8), right after the target answered and before the app gets its answer. A delivery
  loop sends the outbox to `papaia-audit` over mutual TLS when `PAPAIA_STUDIO_AUDIT_INGEST_URL`
  and the certificate files are set; until then the rows wait. A gateway without database keeps
  validated rows in memory (development only).
- **No module read route in the stack.** With `PAPAIA_STUDIO_CP_MODE=suite` (set by the add-on)
  the control plane answers `/trail`, `/trail:verify`, `/trail/verify`, `/trail/export` and
  `/trail:reidentify` with 404, and `GET /me` reports `ui_profile.module_audit_view: false`, so
  the console drops its audit page. The governance trail keeps being written as the origin store
  for reconcile and restore (GV-08). `standalone` (the default) keeps the routes.
- **Person filter only for the auditor in the stack.** With `PAPAIA_STUDIO_MODE=suite` (gateway,
  set by the add-on) the pseudonymous decision log `GET /gw/v1/admin/decisions` refuses the
  person filters `user_sub` and `user` with 403, `code: person_filter_refused` and module code
  `STUDIO-AUDIT-001` to every caller without the `auditor` role (`papaia-auditor`), and emits the
  security event `person_filter_refused` without naming anyone (PLT-64-A1). The log stays
  readable without a person filter; it carries pseudonyms only. The console hides the person
  field there.
- **An unknown outcome is an error.** A call cut off while the target works (the client went
  away, `CancelledError`) is recorded with result `error`, never `allowed`.

### Consequences

- Good: Studio and the target server write rows that `papaia-audit` joins by correlation id,
  without Studio holding a second readable copy in the stack.
- Good: the outbox survives a restart and an unreachable `papaia-audit`.
- Bad: the effect happens in the target, so the row cannot share its transaction; a crash between
  the target's answer and the outbox write loses that one row (the residual risk the kit names
  for file outboxes).
- Neutral: the outbox is per source. The gateway is Studio's only writer of `papaia.audit/1`
  today; when the control plane writes its own rows it needs the same outbox or a certificate of
  its own. The pseudonymous decision log of the access simulator is forensics, not audit; in
  the stack only its person filter is restricted.

## Amendment 2026-12-02: the core's audit certificate, and rows that wait

In the stack no row left the outbox: the add-on set no ingest, and the files it could have set
were those of the suite PKI, which `papaia-audit` does not take. It accepts only certificates of
its own ingest CA and stores a row only when the part of its writer before the first `/` is the
source of the certificate. The kit's transport also loaded the files when the gateway started,
so a missing file would have stopped the gateway instead of letting the rows wait (#15).

- **Certificate.** The gateway presents the audit client certificate the core issues for the
  source `papaia-studio` (`$PAPAIA_CONFIG_DIR/infra/audit/clients/papaia-studio`: `client.crt`,
  `client.key`, `ca.crt`) and checks the server against `ca.crt` of that folder, https only. Its
  rows keep the writer `papaia-studio/gateway`. `PAPAIA_STUDIO_AUDIT_CLIENT_DIR` names the
  folder; `PAPAIA_STUDIO_AUDIT_TLS_CERT`, `_KEY` and `_CA` are gone. With the folder,
  `PAPAIA_STUDIO_AUDIT_INGEST_URL` defaults to `https://papaia-audit:8443/v1/ingest`.
- **Rows wait.** The files are read at each delivery and again when one of them changes. Missing
  or unusable files fail the delivery with `IngestError` `tls` and the detail
  `audit_client_missing` or `audit_client_unusable`: the kit keeps the rows and logs the detail
  at every attempt, the gateway logs the missing files at its start and runs on. Only an ingest
  address that is not https, or that carries user information, stops the start.
- **Copy for the gateway.** The core writes the folder for root or for the account of its
  configuration, the key at mode 0600; the gateway runs as 10001. The add-on's one-shot
  `papaia-studio-audit-init` mounts that folder alone, read-only and created when missing, and
  copies the three files to the volume `papaia-studio-audit-client` for 10001: all three or none,
  never through a link, staged and renamed into place. It runs as root with `DAC_OVERRIDE` (to
  read the key whoever owns it) and `CHOWN` (to hand the copy over), without network, and never
  stops the start. `DAC_READ_SEARCH` is not used, since it opens `open_by_handle_at`. The volume
  is never backed up; the manifest attaches `papaia-audit` to the app network.
