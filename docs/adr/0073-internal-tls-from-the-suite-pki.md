---
status: accepted
date: 2026-11-30
decision-makers: platform product owner (Marko Boehm), papaia Studio maintainers
consulted: papaia core maintainers (the suite PKI, CORE-P02)
informed: operators of the add-on and of the Helm chart; Flow, Assist and Data maintainers
---

# Internal TLS from the suite PKI

## Context and problem statement

Under the security profile `kritis` (ADR-0068) the shipped add-on did not start: the links between
gateway, app-host and control plane, the control plane's fetch of the gateway's STS keys and both
database connections had no TLS. ADR-0068 left this as an open point. Issuing the certificates is
not a Studio concern: Flow, Assist and Data need the same internal certificates, and an operator
with an enterprise PKI wants one place to plug it in.

## Decision drivers

* One internal CA for the whole suite, run by the core; its key never in a runtime container.
* An enterprise CA, or certificates issued elsewhere, must work without changes in the modules.
* No PKI and profile `standard`: the add-on behaves exactly as before.
* Renewing one service's certificate must not break its peers.
* Public edge certificates (public CA, edge provider origin certificates) stay at the reverse
  proxy and are not mixed with the internal CA.

## Considered options

1. The add-on issues its own CA in an init service.
2. A suite PKI component of the core writes certificates into a documented layout; modules only
   read them (chosen).
3. A service mesh with sidecar proxies.

Option 1 gives every module its own CA and its own rotation code and puts a CA key next to the
module. Option 3 is not available on the single-host Compose installations the suite targets.

## Decision outcome

Chosen: option 2. The contract is [`papaia.platform-pki/1`](../contracts/platform-pki.md):
`<PAPAIA_PKI_DIR>/<module>/<service>/{ca.crt, tls.crt, tls.key, client.crt, client.key,
generation}`, one read-only mount per service, keys `0400` owned by the service's user, leaves at
most 90 days, rotation by restart. A module requests its certificates in `pki:` of
`papaia-app.yaml`. The producer is proposed to the core as CORE-P02.

### Studio as consumer

* **Switch:** `PAPAIA_PKI_DIR` set (non-empty) turns internal TLS on in the add-on; every setting
  that differs is written `${PAPAIA_PKI_DIR:+...}` in the Compose file. The Helm chart has
  `internalTls.enabled` with one Secret per service in the same file layout.
* **Control plane:** terminates TLS 1.3 itself (`PAPAIA_STUDIO_CP_TLS_CERT_FILE`/`_KEY_FILE`).
  With `PAPAIA_STUDIO_CP_TLS_CA_FILE` it asks for client certificates but does not insist, because
  the gateway forwards user requests to `/api/v1` without one. A new internal auth mode `mtls`
  admits `/internal/v1` callers by the subject CN of the verified certificate
  (`papaia-studio-gateway`; `papaia-studio-app-host` for the kill list only). The listener puts the
  CN into the request header `x-papaia-studio-client-identity` and removes any header of that name
  the client sent, on every request.
* **Identity by CN, not fingerprint:** `mtls_header` pins fingerprints, which change with every
  renewal and would force the control plane to restart with each peer. The CA is dedicated to the
  installation, so a CN from it is as specific as a pin.
* **Gateway:** a second listener `PAPAIA_STUDIO_INTERNAL_LISTENER_PORT` (8081) serves only the
  JWKS and the probes to the control plane, with TLS from the PKI. The public listener (8080) behind
  the reverse proxy is unchanged.
* **PostgreSQL:** `config_file` points to a file that includes the configuration initdb wrote; the
  TLS variant adds `ssl = on`, TLS 1.3 and a `pg_hba` with `hostssl` only. The gateway (libpq) uses
  `sslmode=verify-full&sslrootcert=`, the control plane (asyncpg) `ssl=verify-full` with
  `PGSSLROOTCERT`.
* **Refusal under `kritis`:** a database URL without `verify-full` (no parameter, `require`,
  `verify-ca`) is refused in gateway and control plane; ADR-0068's open point is closed. The
  gateway's internal listener without TLS is refused as well.
* **Development:** `scripts/dev-pki.sh` writes a throwaway set in the contract layout for the
  local demo and the tests. It is not a producer for installations.

### Consequences

* Good, because the add-on starts under `kritis` as soon as the core provides the PKI, with no
  other setting, and every module of the suite consumes the same files.
* Good, because a renewed leaf needs only the restart of its own module.
* Bad, because rotation means a restart; the services do not reload certificates on their own.
* Bad, because without the core component an operator must provide the files (own tooling or the
  enterprise PKI) until CORE-P02 ships.
* Neutral, because the reverse proxy's hop to the public listeners stays on the internal app
  network and is outside this decision.

### Confirmation

`services/control-plane/tests/test_internal_tls.py` (handshake with and without client certificate,
forged identity header removed, foreign CA and TLS 1.2 refused, `mtls` routes),
`services/gateway/tests/test_security_profile.py` (database and listener findings),
`packages/core/tests/test_security_profile.py` (`unverified_database_tls`),
`deploy/tests/test_addon_internal_tls.py` (rendered Compose with and without the PKI, per-service
read-only mounts, the rendered services pass `kritis`, `dev-pki.sh` matches the manifest request,
and an opt-in throwaway PostgreSQL that accepts only TLS 1.3 with `verify-full`).
