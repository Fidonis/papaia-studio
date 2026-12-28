# Internal TLS

papaia Studio does not issue certificates. Internal TLS uses the certificates of the suite PKI
([contract](../contracts/platform-pki.md), [ADR-0073](../adr/0073-internal-tls-from-the-suite-pki.md)):
a papaia core component, an enterprise CA, or certificates issued elsewhere, all through the same
files. Public certificates of the shell and user-content hosts stay at the reverse proxy and are
not affected.

## What changes

| Link | Without the PKI | With the PKI |
|---|---|---|
| gateway → control plane | HTTP, shared secret | TLS 1.3, gateway client certificate (CN `papaia-studio-gateway`) |
| app-host → control plane (kill list) | HTTP, own secret | TLS 1.3, app-host client certificate (CN `papaia-studio-app-host`), kill-list routes only |
| control plane → gateway STS keys | HTTP, internal listener `:8081` | TLS 1.3 on `:8081` (keys and probes only) |
| gateway, control plane → PostgreSQL | plain | TLS 1.3 only (`hostssl`), clients `verify-full` |

The control plane terminates TLS itself and runs in internal auth mode `mtls`: it verifies client
certificates against the CA bundle and admits callers by subject CN. Requests the gateway forwards
for users (`/api/v1`) carry no client certificate and are authenticated by the principal assertion,
as before.

## Turning it on

**papaia add-on (Compose).** Set `PAPAIA_PKI_DIR` to the PKI root (the core does this when its PKI
component is active). Restart the add-on. Each service mounts only
`<PAPAIA_PKI_DIR>/papaia-studio/<service>/` read-only at `/etc/papaia-studio/tls`; the request is
the `pki:` block of `papaia-app.yaml`. Nothing else is configured.

**Helm.** Create one Secret per service with the keys `ca.crt`, `tls.crt`, `tls.key`, `client.crt`,
`client.key` (as far as the service has them), then:

```yaml
internalTls:
  enabled: true
  secrets: {gateway: pki-gateway, controlPlane: pki-control-plane, appHost: pki-app-host}
```

Add `sslmode=verify-full&sslrootcert=/etc/papaia-studio/tls/ca.crt` to the gateway's database URL
and `ssl=verify-full` to the control plane's (the chart sets `PGSSLROOTCERT`). The server
certificates name the Service DNS names of the release (`<release>-papaia-studio-gateway`, ...).

**Under `kritis`** the services refuse to start without it: plain control-plane URL, the shared
secret, the internal listener without TLS and every database URL without `verify-full` are named in
the start error.

## Checking

```bash
# Chain and purpose of one service's files (on the host)
openssl verify -CAfile "$PAPAIA_PKI_DIR/ca-bundle.crt" -purpose sslserver \
  "$PAPAIA_PKI_DIR/papaia-studio/papaia-studio-control-plane/tls.crt"
# Expiry
openssl x509 -noout -enddate -in "$PAPAIA_PKI_DIR/papaia-studio/papaia-studio-gateway/client.crt"
# The database link really uses TLS 1.3
docker compose exec papaia-studio-postgres psql -U papaia_studio -d papaia_studio \
  -c "select usename, ssl, version from pg_stat_ssl join pg_stat_activity using (pid) where ssl"
```

## Rotation

The services read certificates at start. The PKI renews leaves at two thirds of their lifetime (at
most 90 days), replaces the files atomically and restarts the add-on. Manually, after replacing the
files yourself: `papaia-ctl addon stop papaia-studio`, then `papaia-ctl addon start papaia-studio` (Helm: `kubectl rollout restart` of the
deployments). A renewed leaf of one service does not affect its peers, because the control plane
checks CA and CN, not fingerprints. Changing the CA needs two restarts: first the bundle with old
and new CA, then the leaves from the new CA.

## Own CA or own certificates

* **Enterprise CA:** let the PKI component sign with an intermediate of the company PKI;
  `ca-bundle.crt` then carries root and intermediate, and `tls.crt`/`client.crt` the intermediate
  after the leaf.
* **Certificates from elsewhere:** write the files of the contract with the same names, owners
  (`uid` from `pki:`; PostgreSQL `70`) and modes (keys `0400`, directory `0500`) and restart the
  add-on. Server certificates need the service name as DNS SAN, client certificates the service name
  as CN and EKU `clientAuth`.

## Troubleshooting

| Symptom | Cause |
|---|---|
| PostgreSQL does not start: `private key file ... must be owned by the database user or root` | `tls.key` of `papaia-studio-postgres` is not owned by uid 70 |
| Gateway logs `certificate verify failed` towards the control plane | `ca.crt` does not contain the issuing CA, or the server certificate lacks the DNS SAN `papaia-studio-control-plane` |
| `401` on `/internal/v1` after enabling | the client certificate's CN is not `papaia-studio-gateway` / `papaia-studio-app-host` (or adjust `PAPAIA_STUDIO_CP_INTERNAL_MTLS_IDENTITIES`) |
| Control plane cannot load the STS keys | the gateway's `tls.crt` lacks the DNS SAN `papaia-studio-gateway`, or port 8081 is blocked |

## Development

`scripts/dev-pki.sh <dir>` writes a throwaway CA and leaves in the contract layout for the local
demo and the tests (`--chown` as root sets the owners). It is not for production: the CA key lies
on the developer's disk next to the certificates.
