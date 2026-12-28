# Contract: suite PKI for internal TLS (`papaia.platform-pki/1`)

Status: accepted with [ADR-0073](../adr/0073-internal-tls-from-the-suite-pki.md). The producer is a
papaia core component (profile or add-on `pki`, proposal
[CORE-P02](../upstream/core-p02-platform-pki.md)); the consumers are the modules of the suite
(Studio now; Flow, Assist and Data later). An enterprise CA, or certificates issued elsewhere,
fulfil the same contract through the same paths.

The contract covers **service-to-service links inside an installation** only. Public traffic is
terminated at the reverse proxy with its own certificates (a public CA, or an edge provider's
origin certificate); the internal CA never appears there, and the public certificates never appear
on internal links. Both coexist.

## Request: `pki:` in the add-on manifest

A module declares the certificates it needs in `papaia-app.yaml`
([example](examples/platform-pki.request.example.yaml)):

| Field | Meaning |
|---|---|
| `pki.services[].name` | Service name (the Compose service and its DNS name on the add-on networks); directory name and client identity |
| `pki.services[].uid` | Numeric user of the consuming container; owner of the directory and the keys |
| `pki.services[].server.dns` | subjectAltName DNS entries of the server certificate (the producer may add `localhost` and `127.0.0.1` for probes) |
| `pki.services[].client` | `true`: a client certificate with subject CN = `name` and EKU `clientAuth` |

A service without `server` and without `client: true` gets only the CA bundle.

## Layout

`PAPAIA_PKI_DIR` is the root, an absolute host path (core default `<PAPAIA_CONFIG_DIR>/pki`). The
core hands it to every add-on through its `.env`. Unset or empty means "no suite PKI".

```
<PAPAIA_PKI_DIR>/
  ca-bundle.crt                      every CA a consumer must trust (PEM, 0444)
  inventory.json                     optional: what was issued (example below)
  <module>/                          e.g. papaia-studio (0755)
    <service>/                       one directory per service (owner uid, 0500)
      ca.crt                         copy of ca-bundle.crt (0444)
      tls.crt                        server certificate, leaf first, then intermediates (0444)
      tls.key                        its private key, PKCS#8 PEM, unencrypted (0400)
      client.crt                     client certificate, leaf first, then intermediates (0444)
      client.key                     its private key (0400)
      generation                     integer, raised on every change, written last (0444)
```

* A consumer mounts **only its own** `<module>/<service>` directory, **read-only**, normally at
  `/etc/<module>/tls`. Nothing mounts `PAPAIA_PKI_DIR` as a whole.
* The CA private key never lies inside `PAPAIA_PKI_DIR` and is never mounted into a runtime
  container. With certificates issued elsewhere there is no CA key on the host at all.
* Directory and keys belong to the service's `uid` (PostgreSQL requires that its key is owned by
  its own user, or by root with mode `0640` and its group).
* Example inventory: [examples/platform-pki.inventory.example.json](examples/platform-pki.inventory.example.json).

## Certificates

| Property | Requirement |
|---|---|
| Keys | ECDSA P-256 (default), P-384, or RSA ≥ 3072 bit. Ed25519 only where every consumer of that link supports it |
| Server certificate | EKU `serverAuth`; subjectAltName contains every `server.dns` name; CN optional |
| Client certificate | EKU `clientAuth`; subject CN = service `name` (the identity a server checks) |
| Leaf lifetime | at most 90 days; renewed when two thirds have elapsed |
| CA | `basicConstraints CA:true`; a dedicated issuing CA for the installation, so that a certificate with a service's CN from the same CA cannot be issued for anything else |
| Protocol | consumers speak TLS 1.3 on internal links |

## Rotation

1. The producer writes the new files of one service, each to a temporary name in the same
   directory and then renamed over the old one: keys before certificates, `generation` last. A
   reader never sees a partly written file.
2. **Signal:** consumers read the files at start. After a change the producer restarts the
   consuming module (`papaia-ctl addon restart <module>`, or the equivalent rollout in a cluster).
   A consumer that reloads on its own watches `generation`.
3. Peers are not affected by a leaf renewal: servers check client certificates by CA and CN, not by
   fingerprint.
4. **New CA:** the producer adds the new CA to `ca-bundle.crt` (and every `ca.crt`), restarts the
   consumers, then issues the leaves from the new CA and restarts again; the old CA leaves the bundle
   after its last leaf expired.
5. Expiry is the producer's duty to watch (`inventory.json`, `not_after`); consumers fail closed
   with an expired certificate.

## Bring your own CA or certificates

Both work through the same paths, nothing in a consumer changes:

* **Enterprise issuing CA:** the producer issues the leaves with an intermediate of the company PKI
  (its key stays in the producer's store or HSM). `ca-bundle.crt` contains the enterprise root and
  the intermediate; `tls.crt` and `client.crt` carry the intermediate after the leaf.
* **Certificates issued elsewhere:** the operator's own tooling writes the files above with the
  same names, owners and modes, and restarts the module. The requirements of the table apply (SANs,
  CN of client certificates, EKU).

## papaia Studio as consumer

| Situation | Behaviour |
|---|---|
| `PAPAIA_PKI_DIR` unset or empty, profile `standard` | No TLS between the add-on's services, shared secrets; as before |
| `PAPAIA_PKI_DIR` set | TLS 1.3 on every internal link (table in `deploy/papaia-addon/README.md`), client certificates towards the control plane, PostgreSQL `hostssl` only, clients `verify-full` |
| Profile `kritis` without `PAPAIA_PKI_DIR` | The services refuse to start and name the plain links and the database URLs (ADR-0068, ADR-0073) |
| A file missing or unreadable | The service does not start (fail closed) |

Studio's variables pointing into the directory (all set by the Compose file from
`PAPAIA_PKI_DIR`; in the Helm chart from `internalTls.*`):

| Service | Variables |
|---|---|
| gateway | `PAPAIA_STUDIO_INTERNAL_MTLS_CERT`/`_KEY`/`_CA` (client), `PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT`/`_KEY` (server), `PAPAIA_STUDIO_DATABASE_URL` with `sslmode=verify-full&sslrootcert=` |
| control plane | `PAPAIA_STUDIO_CP_TLS_CERT_FILE`/`_KEY_FILE`/`_CA_FILE`, `PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE=mtls`, `PAPAIA_STUDIO_CP_DATABASE_URL` with `ssl=verify-full`, `PGSSLROOTCERT` |
| app-host | `PAPAIA_STUDIO_INTERNAL_MTLS_CERT`/`_KEY`/`_CA` |
| PostgreSQL | `config_file=postgresql-tls.conf` (`ssl_cert_file`, `ssl_key_file`, `ssl_ca_file`) |

### Connections from the platform catalog

The CA in `PAPAIA_STUDIO_INTERNAL_MTLS_CA` also counts for the MCP servers an administrator
connected from the platform catalog ([ADR-0070](../adr/0070-every-papaia-connection-is-a-studio-source.md)):

| Connector | Trusted |
|---|---|
| Origin `platform:<provider>/<id>`, also `platform:core:<profile>/<id>` | the usual roots and the platform CA |
| Registered by hand (no platform origin) | the usual roots only |
| CA file unset, missing or unreadable | the usual roots only, for every connector |

The certificate must carry the name in the connector's address; this is never switched off. The
gateway reads the file again when it changed.

The search of the core profile `rag` is such a server: the catalog names
`https://qdrant-mcp-tls:8443/mcp`. The core joins `qdrant-mcp-tls` to the add-on's network by
itself once the pairing of Studio's client with the audience `mcp-qdrant` is confirmed; the
manifest attaches nothing for it. Without `PAPAIA_PKI_DIR` Studio does not know the CA, and a call
to this address ends as "source not reachable".

For development and the deployment tests, `scripts/dev-pki.sh` writes a throwaway set in this
layout. It is not a producer for installations.
