# papaia-studio-app-host

Static content server for immutable app bundles on the separate user-content origin
([spec §3](../../docs/architecture/spec.md), [ADR-0003](../../docs/adr/0003-sandboxed-iframe-postmessage-bridge.md),
[ADR-0012](../../docs/adr/0012-app-host-kill-list-and-revalidation.md)).

Import package: `papaia_studio_app_host`. Python 3.12+, Starlette response primitives, uvicorn.

## What it does

`GET|HEAD /a/<tenant>/<digest>/<path>` serves one file of a released bundle from the read-only
bundle store (`<PAPAIA_STUDIO_BUNDLE_PATH>/<tenant>/<digest>/<path>`). Everything else is refused.

| Rule | Behaviour |
|---|---|
| Paths | Parsed from the raw request target. Only `[A-Za-z0-9_.-]` segments, no leading dots, no `%` (so no encoded or double-encoded traversal, no Unicode look-alikes), at most 16 segments and 1024 bytes. Tenant `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`, digest 64 lowercase hex. Anything else: `404`. |
| Filesystem | Opened component by component without following symlinks (`O_NOFOLLOW` on every level); regular files only, size-limited; no directory listings. |
| Types | `html js mjs css json svg png jpg jpeg webp woff2 ico txt md`; everything else `404`. `Content-Type` comes from the allowlist only, never from sniffing. |
| Methods | `GET`, `HEAD`; others `405` with `Allow`. |
| Requests | Bodies refused (`413`), targets over 1024 bytes or queries over 1024 bytes `414`, header blocks over 16 KiB `431`. |
| Kill list | Killed tenants and releases: `404` with `Clear-Site-Data: "cache", "storage"`. Without a fresh kill list: `503` (fail closed). |
| Caching | HTML: `private, no-cache` + `ETag` (cheap `304`; a kill is seen on the next load). Other files: `private, max-age=31536000, immutable`. Errors: `no-store`. |

### Documents only inside the frame

HTML documents are served only when the browser says they load into an iframe
(`Sec-Fetch-Dest: iframe`); a top-level visit gets `404`. Their CSP also carries
`sandbox allow-scripts allow-forms allow-modals`, so even a client without fetch
metadata runs the page in an opaque origin. `PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA=true`
accepts requests that send no `Sec-Fetch-Dest` at all (old clients, test tools); a header with
another value is always refused.

### Response headers

Every bundle response carries exactly (ADR-0025):

```
Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; connect-src 'none';
  form-action 'none'; frame-src 'none'; child-src 'none'; worker-src 'none'; object-src 'none';
  manifest-src 'none'; base-uri 'none'; require-trusted-types-for 'script'; trusted-types 'none';
  frame-ancestors <shell origin>   [HTML documents: ; sandbox allow-scripts allow-forms allow-modals]
Permissions-Policy: accelerometer=(), ..., camera=(), clipboard-read=(), ..., usb=(), ... (48 features)
Cross-Origin-Embedder-Policy: require-corp
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Resource-Policy: cross-origin
X-DNS-Prefetch-Control: off
X-Permitted-Cross-Domain-Policies: none
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Access-Control-Allow-Origin: *
Cache-Control, ETag, Content-Type, Content-Length
```

### Platform prelude

HTML documents are served with the platform prelude (`papaia_studio_core.checks.runtime`) inserted as
their first script, directly after the doctype. The prelude is served at
`/_ty/prelude-<sha256[:24]>.js` (immutable; a new prelude or shell origin gives a new path). It
disables the browser APIs CSP cannot govern (WebRTC, nested realms), reports blocked attempts and
CSP violations to the shell, and performs the bridge handshake with the frame nonce and the bundle
id. Documents that contain frame-like markup (`iframe`, `frame`, `object`, `embed`, ...) or are
requested with a query string get `404`; neither paths nor queries are logged. See
`docs/security/data-exfiltration.md`.

SVG files get `default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors <shell>; sandbox`.
Error responses get a CSP that allows nothing to load.

### CSP templates

`PAPAIA_STUDIO_CSP_TEMPLATE` (all tenants) and `PAPAIA_STUDIO_CSP_TEMPLATES_FILE` (JSON `{tenant: template}`)
replace the default above. Templates are validated at start-up:

- allowed directives: fetch directives, `form-action`, `base-uri`, `frame-ancestors`;
  `report-uri`, `report-to` and `sandbox` are rejected;
- allowed sources: `'self'`, `'none'`, `data:`, `blob:`; `'unsafe-inline'` only in style directives;
  hosts, schemes, wildcards, nonces, hashes and `'unsafe-eval'` are rejected;
- `default-src`, `connect-src`, `form-action`, `frame-src`, `child-src`, `worker-src`,
  `object-src`, `manifest-src` and `base-uri` are forced to `'none'`; `frame-ancestors` is always
  the shell origin; `require-trusted-types-for 'script'` is always set. `trusted-types` with policy names
  (not `*`) are accepted. Forced overrides are logged.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `PAPAIA_STUDIO_SHELL_ORIGIN` | origin of `PAPAIA_STUDIO_PUBLIC_URL` | `frame-ancestors` value; `https` (plain `http` only for loopback) |
| `PAPAIA_STUDIO_BUNDLE_STORAGE` | `filesystem` | `s3` is not implemented yet (start-up fails with a clear message) |
| `PAPAIA_STUDIO_BUNDLE_PATH` | `/var/lib/papaia-studio/bundles` | Bundle store root, mounted read-only |
| `PAPAIA_STUDIO_CSP_TEMPLATE` | spec template | See above |
| `PAPAIA_STUDIO_CSP_TEMPLATES_FILE` | — | Per-tenant templates (JSON) |
| `PAPAIA_STUDIO_CONTROL_PLANE_URL` | — | Kill list over HTTP (exactly one source is required) |
| `PAPAIA_STUDIO_INTERNAL_SECRET` / `_FILE` | — | Bearer secret for internal endpoints |
| `PAPAIA_STUDIO_INTERNAL_MTLS_CERT` / `_KEY` / `_CA` | — | mTLS for internal endpoints |
| `PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE` | — | Kill list from a file instead of HTTP (no egress at all) |
| `PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL` | `1` | Seconds between polls |
| `PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS` | `30` | Seconds without a successful refresh before serving stops |
| `PAPAIA_STUDIO_APP_HOST_MAX_FILE_BYTES` | `10485760` | Largest file served |
| `PAPAIA_STUDIO_APP_HOST_HOST` / `_PORT` | `0.0.0.0` / `8080` | Listen address |
| `PAPAIA_STUDIO_LOG_LEVEL` / `PAPAIA_STUDIO_LOG_FORMAT` | `info` / `json` | Logging; paths, addresses and headers are never logged |

Kill list document (HTTP `GET /internal/v1/killswitch/releases` or file), see ADR-0012:

```json
{ "version": 42, "tenants": [], "releases": [{ "tenant": "acme", "digest": "<64 hex>" }] }
```

Probes: `/healthz` (process alive), `/readyz` (kill list fresh and bundle store readable).

## Container

```sh
docker build -f services/app-host/Dockerfile -t papaia-studio-app-host .
docker run --read-only --cap-drop ALL --security-opt no-new-privileges \
  -v bundles:/var/lib/papaia-studio/bundles:ro \
  -e PAPAIA_STUDIO_SHELL_ORIGIN=https://tools.example.com \
  -e PAPAIA_STUDIO_CONTROL_PLANE_URL=http://control-plane:8000 \
  -e PAPAIA_STUDIO_INTERNAL_SECRET_FILE=/run/secrets/internal \
  -p 8080:8080 papaia-studio-app-host
```

Runs as uid 10001, needs no writable path. Put it behind the TLS-terminating proxy of the
user-content domain; network policy: ingress from the proxy, egress only to the control plane's
internal endpoint (or none with the file source).

## Development

```sh
export UV_PROJECT_ENVIRONMENT=/tmp/papaia-studio-venv-app-host
uv sync --package papaia-studio-app-host
uv run --package papaia-studio-app-host pytest services/app-host/tests --cov=papaia_studio_app_host
uv run --package papaia-studio-app-host ruff check services/app-host
uv run --package papaia-studio-app-host mypy services/app-host/src services/app-host/tests
```

Tests cover traversal (plain, encoded, double-encoded, overlong UTF-8, full-width and other
Unicode forms, symlinks) at the parser, through the ASGI app and over a real socket, the exact
header set, the MIME allowlist, kill list handling and configuration errors.

## Licence

MIT. Copyright Fidonis GmbH and contributors.
