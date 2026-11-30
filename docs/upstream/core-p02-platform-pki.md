# CORE-P02: suite PKI for internal TLS (profile or add-on `pki`)

| | |
|---|---|
| Target | `papaia` (core) |
| Status | draft, not filed |
| IDs | Studio ADR-0073, contract `papaia.platform-pki/1` (`docs/contracts/platform-pki.md`, Studio repo) |
| Dependencies | A new ADDON_API generation for the `pki:` manifest key. Consumers: Studio (ready, off without `PAPAIA_PKI_DIR`), later Flow, Assist, Data. |
| Patch | follows when the core maintainers agree on the layout |

## Problem

The security profile `kritis` requires TLS on every internal link: between the services of a
module, to its database and between modules. Today no component of the suite issues internal
certificates. Each module would have to run its own CA, with its own key next to the module, its
own rotation and its own way to plug in an enterprise CA. Operators of critical infrastructure
want one internal CA per installation, or their company PKI, in one place.

## Proposal

1. **Component.** A core profile (or add-on) `pki` owns a private CA per installation. The CA key
   lives in the component's own volume (or an HSM / the enterprise PKI) and is never mounted into a
   runtime container of any module; the component runs as a one-shot or scheduled job, not as a
   long-running service on the module networks.
2. **Requests.** Add-on manifests and core profiles declare `pki.services[]` with `name`, `uid`,
   `server.dns` and `client` (contract, "Request"). On install, upgrade, profile change and on a
   schedule the component issues what is declared and removes directories of removed modules.
3. **Output.** `<PAPAIA_PKI_DIR>/<module>/<service>/{ca.crt, tls.crt, tls.key, client.crt,
   client.key, generation}` plus `ca-bundle.crt` and `inventory.json`, owners and modes as in the
   contract. `PAPAIA_PKI_DIR` (default `<PAPAIA_CONFIG_DIR>/pki`) is written to the core `.env`, so
   every add-on sees it; unset means "no PKI".
4. **Certificates.** ECDSA P-256 by default, leaves at most 90 days, server certificates with the
   requested DNS names (plus `localhost` and `127.0.0.1` for probes), client certificates with
   subject CN = service name and EKU `clientAuth`. CA ten years, `pathlen:0`, dedicated to the
   installation.
5. **Rotation.** Renew at two thirds of the lifetime; write atomically (temporary file and rename,
   keys first, `generation` last); then restart the affected module through the same path as
   `papaia-ctl addon restart`. CA change in two steps: new CA into the bundle and restart, then new
   leaves and restart, old CA removed after its last leaf expired. `papaia-ctl doctor` warns 14
   days before any `not_after` in `inventory.json`.
6. **Bring your own.** (a) Enterprise intermediate: the component signs with it, the bundle carries
   the enterprise chain. (b) Externally issued files: the component only validates (chain to the
   bundle, SANs, CN, EKU, key matches, not expired) and installs them with the right owners. The
   modules see no difference.
7. **Edge TLS stays separate.** Public hosts keep their certificates at the reverse proxy
   (nginx-proxy-manager): a public CA, or an edge provider's origin certificate behind its proxy.
   The internal CA covers only service-to-service links and is never presented to browsers. Both
   coexist; a later step may let the proxy's upstream hop use the internal CA as well.
8. **Profile coupling.** With `PAPAIA_SECURITY_PROFILE=kritis` the core enables `pki` by default
   and refuses to start an add-on whose manifest requests certificates while `pki` is off.

## Acceptance criteria (tests)

- Installing an add-on with `pki:` creates exactly the requested directories; files, owners and
  modes match the contract; `openssl verify -purpose sslserver|sslclient` succeeds against
  `ca-bundle.crt`; SANs and CN match the request.
- The CA key is not under `PAPAIA_PKI_DIR` and appears in no generated Compose override or mount.
- A second run without changes rewrites nothing (`generation` unchanged); a leaf past two thirds of
  its lifetime is renewed, `generation` rises, the module is restarted.
- Removing the add-on removes its directory in the same run.
- Externally provided files with a wrong SAN, a missing `clientAuth` or an expired leaf are refused
  with a message naming the file.
- With papaia Studio installed and `PAPAIA_SECURITY_PROFILE=kritis`, the add-on starts (Studio's
  `deploy/tests/test_addon_internal_tls.py` covers the module side).

## Security impact

The component holds the most sensitive key of the installation; it never runs on a module network
and its volume is not shared. Modules gain encrypted, mutually authenticated internal links and a
start refusal under `kritis` when they are missing. A compromised module can read only its own key
pair, which names only itself. Public certificates and the internal CA never mix.
