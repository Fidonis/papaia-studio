# Publishing an app catalog

An app catalog delivers ready-made apps to Studio installations. Studio shows a catalog only after
its signature verified with a key the platform administrators entered and every app matches its
checksum ([ADR-0119](../adr/0119-signed-remote-app-catalogs-fetched-by-the-gateway.md)). This guide
is for vendors who publish a catalog; administrators find their part in
[the administration guide](admin.md#app-catalogs). German: [de/app-kataloge.md](de/app-kataloge.md).

## What a catalog is

A directory with three things, served unchanged from one https address:

```text
catalog/
├── index.json        # what the catalog offers
├── index.json.sig    # Ed25519 signature over index.json
└── bundles/
    └── visitor-1.2.0.zip
```

`index.json` follows the format of the built-in catalog
(`packages/core/src/papaia_studio_core/app_catalog/builtin/index.json`):

```json
{
  "format": "papaia-studio/app-catalog/v1",
  "id": "acme-apps",
  "name": "Acme apps",
  "publisher": "Acme GmbH",
  "serial": 7,
  "apps": [
    {
      "id": "visitor",
      "name": "Visitor registration",
      "summary": "Register visitors at the reception.",
      "vendor": "Acme GmbH",
      "version": "1.2.0",
      "categories": ["Reception"],
      "license": "commercial",
      "vendor_contact": "sales@acme.example",
      "bundle": "bundles/visitor-1.2.0.zip",
      "sha256": "…",
      "size": 48213,
      "requires": { "…": "what the app needs, as on its card" }
    }
  ]
}
```

- `serial` must grow with every release. Studio refuses an index whose serial is not higher than the
  copy in force, so an old signed index cannot be played back.
- `license` is `included` or `commercial`; `vendor_contact` is a mail address or an https page.
  Both are shown on the card. Studio does not enforce licences.
- The `id` of the built-in catalog is reserved.
- A bundle is a normal app ZIP within the upload limits (10 MiB compressed, 25 MiB unpacked, 500
  files) and must not ask for more than `requires` says.

## Commands

Run the script from a checkout of papaia Studio:

```sh
alias catalog='uv run --package papaia-studio-core python templates/scripts/app_catalog_publish.py'

# once: a key pair. Keep the private key out of every repository (0600, offline or in a vault).
catalog keygen --private-key ~/keys/acme-catalog.pem
# prints the public key (base64) and its key id: hand both to your customers

# per release: hashes and sizes into the index, raise the serial, sign, check
catalog index  ./catalog --bump-serial
catalog sign   ./catalog --private-key ~/keys/acme-catalog.pem
catalog verify ./catalog --public-key <base64>

# for installations without a route to your address: one signed file
catalog pack   ./catalog --out acme-apps-7.zip
```

Upload `index.json`, `index.json.sig` and `bundles/` to the address, for example
`https://apps.acme.example/index.json`. The signature is fetched from `index.json.sig` next to the
index, the bundles from the paths in the index.

## Serving

- https with a publicly trusted certificate; no redirects (Studio follows none).
- Send an `ETag`; Studio asks with `If-None-Match` and accepts `304 Not Modified`.
- Optional licence key: Studio sends `Authorization: Bearer <key>` when the customer entered one.
  Answer `401` or `403` to refuse it.
- Limits: index 1 MiB, signature 4 KiB, a bundle 10 MiB, all bundles of a catalog 256 MiB by default.

## Keys

- A customer enters up to eight keys per catalog, each optionally with a last valid day. To rotate,
  publish the new public key, let customers add it, sign with the new key, then ask them to remove
  the old one.
- If a private key leaks, tell customers to remove its public key: every copy signed with it is
  withdrawn at once.

## Checking a catalog file

`catalog verify` checks signature, hashes and limits exactly as Studio does. The administration page
shows the result of each fetch or import with a plain problem text, for example "Der Katalog ist mit
einem Schlüssel signiert, der hier nicht eingetragen ist".
