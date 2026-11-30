# App domain: second domain or single domain

Studio apps run in a sandboxed frame on the app host. Where the app host lives decides how strongly
apps are separated from sign-in and administration.

| Operating mode | App host | Status |
|---|---|---|
| Two origins (recommended) | A second registrable domain only for apps, e.g. `example-apps.com` (papAIa add-on: the core's `INGRESS_APP_DOMAIN`) | Apps are a site of their own; no platform cookie can reach them |
| Single domain (allowed) | Below the base domain of the console, `apps.<base domain>` and `<app>.apps.<base domain>` | Apps share the site with the platform; compensating controls below apply, and every console page shows a permanent notice |

Studio derives the mode itself: the app host is the `apps` host the core assigns (second domain, or
`apps.<base domain>` without one) or `PAPAIA_STUDIO_USERCONTENT_URL`. When it lies below the base
domain of `PAPAIA_STUDIO_PUBLIC_URL`, the installation runs in single-domain mode. No check refuses
an installation for lack of a second domain.

## What applies in both modes

- Sandbox frame without `allow-same-origin`, CSP with `connect-src 'none'`, the checked bridge and
  the review pipeline (see [data exfiltration](../security/data-exfiltration.md)).
- The app host drops every incoming `Cookie` header and never sets a cookie.
- The gateway refuses every write (any method other than `GET`, `HEAD`, `OPTIONS`) whose `Origin`
  is the app host, a per-app host below it or `null` (a sandboxed frame), and every write without
  `Origin` that a browser marks `Sec-Fetch-Site: same-site`. Each refusal is the security event
  `app_origin_write` in **Administration → Security events**.

## Single-domain mode

Every page of the console shows this notice at the top. It has the role `status` and cannot be
closed:

> **Studio-Apps laufen unter Ihrer Hauptdomain**
>
> Apps teilen sich die Website mit papaia. Sandbox und Sicherheitsrichtlinie schützen weiter, doch
> Apps sind von Anmeldung und Verwaltung schwächer getrennt als mit einer eigenen Domain.
>
> Richten Sie eine zweite Domain nur für Studio-Apps ein (z. B. `<name>-apps.<tld>`) und tragen Sie
> sie in der Installation als Domain für Studio-Apps ein.

In this mode, no platform cookie may carry a `Domain` attribute that covers the app hosts: the
identity provider, the edge proxy and its sign-in proxy, and every module set host-only cookies
(no `Domain`, with the `__Host-` prefix where possible). A cookie with `Domain=<base domain>` would
be sent to every app host.

### Remedy

1. Register a second domain only for Studio apps, e.g. `<name>-apps.<tld>`, and point it (and
   `*.<that domain>`) to the edge.
2. papAIa add-on: enter it as the core's domain for Studio apps (`INGRESS_APP_DOMAIN`) and leave
   `PAPAIA_STUDIO_USERCONTENT_URL` empty. Standalone: set `PAPAIA_STUDIO_USERCONTENT_URL` to
   `https://<that domain>` and route it to the app host.
3. Restart the console and the gateway. The notice disappears; `doctor` reports `ok`.

## Check: `doctor studio_app_domain`

```sh
papaia-ctl addon run papaia-studio doctor
```

The action runs once in a container of the gateway image, reads only, and uses no credential.

| Result | Meaning |
|---|---|
| `ok` | The app host is on a second domain |
| `warn` | Single-domain mode; the message is the notice text above, the hint names the remedy |
| `fail` | A platform cookie carries a `Domain` that covers the app hosts (the message names the cookie, the host that set it and its `Domain`, never its value), or the app origin cannot be derived |

In single-domain mode the doctor reads the cookies an anonymous browser gets from the platform:
the Studio sign-in (`/gw/v1/auth/login`) with every redirect to the identity provider, and every
surface (`ui[].public_url`) of the core's platform catalog with its redirects. Redirects are
followed on `https` only, five at most. Requests go to the edge proxy on the app network
(`PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN`, default `https://nginx-proxy-manager:443`) with the public
host name as `Host` and TLS name. A host that does not answer is named in the message; it never
turns the result into `ok`. Exit code `0` for `ok` and `warn`, `1` for `fail`.

Outside the add-on (standalone, Helm) the same check runs with
`papaia-studio-doctor --json`, with `PAPAIA_STUDIO_PUBLIC_URL`, `PAPAIA_STUDIO_USERCONTENT_URL`
and, if no DNS name of the platform resolves from where it runs, `PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN`.
