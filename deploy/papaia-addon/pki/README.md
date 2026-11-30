# Placeholder for the suite PKI

The Compose file mounts `${PAPAIA_PKI_DIR:-./pki}/papaia-studio/<service>` into each service. While
`PAPAIA_PKI_DIR` is unset, these empty directories are mounted and nothing reads them: internal TLS
is off and the add-on runs as before.

Set `PAPAIA_PKI_DIR` to the directory of the suite PKI to turn internal TLS on. Layout, permissions
and rotation: [docs/contracts/platform-pki.md](../../../docs/contracts/platform-pki.md). Never put
certificates or keys into this directory of the add-on checkout.
