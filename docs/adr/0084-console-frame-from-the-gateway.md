---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia-kit maintainers (shell markup contract, catalog reader), operations
informed: operators through docs/operations and the CHANGELOG
---

# The gateway renders the console frame

## Context and problem statement

Every papaia module shows the same frame: brand, module switcher, navigation, footer and page
header from the kit (PLT-24, PLT-25, STU-30). The frame must be in the first byte of the document,
with the person's language and appearance (interface spec 3.4 and 3.7, S-24 Nr. 1): the kit
renders it on the server with `papaia_kit.ui.render_shell()` after `parse_shell_input()`.

Until now nginx in the console image answered every document path with `index.html`, and the
React application drew its own header and sidebar. nginx knows neither the person nor the
platform catalog; the gateway, which holds the browser session, knows neither the names of the
console's hashed entry files nor the catalog. Someone has to bring the three together.

## Decision drivers

- Frame, language and theme in the first byte; no flash, no second renderer next to the kit's.
- Hashed, immutable asset names (long caching; open tabs keep working across an update).
- No new trust path for the names of the scripts the console page runs.
- No new client, scope, role, network or volume beyond the read-only catalog mount.
- One routing in every edition (papaia add-on, standalone Compose, Helm).

## Considered options

1. **The gateway renders every console document; the console build's Vite manifest is copied
   into the gateway image by a build stage of the same commit.**
2. The gateway fetches the manifest from the console upstream at runtime.
3. Stable, unhashed entry names (`/assets/console.js`) that the gateway names blindly.
4. React keeps drawing the frame and only reads the catalog through an API.

## Decision outcome

Chosen option: **1**.

- **Rendering.** Every console document is `render_shell(parse_shell_input(doc), content)`. The
  shell input carries module `studio` (title from the kit glossary), the catalog of the
  platform as the kit's reader last read it, display name and roles from the session's ID token,
  the session-bound CSRF token (`pk_csrf`), language and appearance. The console bundle is the
  content of `main#pk-main`: the entry stylesheets and the entry script named by the manifest.
  The entry script moves the stylesheets into `head` and mounts React into `main#pk-main`.
- **Asset discovery** (as in papaia-flow ADR 0148). `vite build` writes
  `dist/.vite/manifest.json`. The gateway Dockerfile builds the console in a stage of the same
  build and copies only that file to `/usr/share/papaia-studio/console-manifest.json`
  (`PAPAIA_STUDIO_CONSOLE_MANIFEST`). The gateway reads it once at start and refuses to start
  without a valid one (entry `index.html`, file names below `assets/` only). The add-on action
  `doctor` (check `studio_console_manifest`) asks the console upstream for
  `HEAD /assets/<entry>` and reports `fail` when the console image does not serve the file the
  gateway's manifest names: the two images are from different builds.
- **Document route.** `GET` and `HEAD` with `Accept: text/html` on every path except `/gw/`,
  `/api/`, `/scim/`, `/.well-known/`, `/assets/`, `/_kit/` and `/builder/mcp`. A signed-in person
  gets the frame. A signed-out browser is sent to `/gw/v1/auth/login?return_to=<path>` and comes
  back to the same path. Two pages are open without a session, because a shared terminal has
  nobody yet: its start page `/kiosk` and `/kiosk/enrol` (S9). They get the console bundle
  without the frame and without any data; what they show comes from the device cookie or the
  one-time code. The return path is same-origin only; a `next` value is dropped, a
  `from` value is kept only when the kit's `resolve_from` resolves it against the catalog
  (kit vectors `from.json`). Any other request on these paths is `404`.
- **Content security policy of the document.** `script-src` names the entry script by its full
  path, the build's chunk folder `/assets/` (lazy routes of the same build, hashed names) and the
  kit's `shell.js`; no `'unsafe-inline'`, no inline script. `style-src 'self'` with a
  per-response nonce for the one style element of the code editor; the other directives are the
  console's previous policy (frames only from the app origin).
- **Kit files.** `/_kit/<kit version>/{css,js,icons,fonts}/<file>` and `/_kit/specimen` move from
  nginx to the gateway: files of the vendored wheel only, fixed folders and suffixes, immutable
  caching, as in papaia-data. `/_kit/brand/logo` serves the logo next to the catalog only when its
  SHA-256 equals `branding.logo_sha256`, PNG, JPEG or WebP, at most 1 MiB.
- **Sign-out from the frame.** The frame's account menu posts to `/auth/logout` with `pk_csrf`.
  The gateway checks the token against the session, ends the session as `/gw/v1/auth/logout`
  does and answers `303` to the identity provider's end-session address.
- **nginx.** `location /` proxies to the gateway in every edition, so
  `PAPAIA_STUDIO_GATEWAY_UPSTREAM` is required. nginx keeps `/assets/`, `/healthz`,
  `/config.json`, `/sw.js`, `/manifest.webmanifest`, `/favicon.svg` and the icons; `/index.html`
  and `/theme-init.js` are gone. The resolver is the first `nameserver` of the container's
  `/etc/resolv.conf` (Docker's embedded DNS, or the cluster DNS under Kubernetes, where the
  chart names the gateway by its full service name). The service worker no longer caches
  documents; offline navigation shows `/offline.html`.
- **Catalog.** The add-on compose file mounts the platform folder read-only into the gateway
  (`PAPAIA_STUDIO_PLATFORM_CATALOG=/run/papaia/platform/services.json`, the kit's reader, last
  valid state). Standalone (Compose, Helm) has no catalog: brand is
  `PAPAIA_STUDIO_INSTALLATION_NAME` (default `papaia Studio`), no switcher entries.

The variable names of the ticket (`STUDIO_CONSOLE_MANIFEST`, `STUDIO_PLATFORM_CATALOG`,
`STUDIO_INSTALLATION_NAME`) carry the repository's prefix `PAPAIA_STUDIO_`;
`PAPAIA_STUDIO_INSTALLATION_NAME` already names the installation in mails.

Language and appearance come from the shared cookie `pk_ui` (`<appearance>.<locale>.<etag>`;
any other value is ignored) and `Accept-Language`; token claims (`locale`, `zoneinfo`) are no
source (RE-08). The frame forms (STUDIO-036): `POST /_kit/sidebar` sets the browser's
`pk_sidebar` cookie (`HttpOnly`, `Secure`, `SameSite=Lax`) with one `papaia.audit/1` row that
names the setting, not the value (best effort, like every `record_quietly` row: a failed audit write is logged and the cookie, a per-browser convenience, is still set); `POST /_kit/appearance` and `/_kit/language` write nothing,
because the gateway has no token for `papaia-prefs` (the pairing of all modules with `prefs` is the
open point of Flow ADR 0148), and answer `303` to the `me` surface of the catalog (standalone:
`/`), as Data does. Every form needs the session (else sign-in and back to the page), its
`pk_csrf` (403), the own origin (403) and exactly one allowed value (400). The account menu's
sign-out (`POST /auth/logout` with `pk_csrf`) ends the session like `/gw/v1/auth/logout` and
sends the browser through the identity provider to the kit's page `/_kit/signed-out`, unless
`PAPAIA_STUDIO_OIDC_POST_LOGOUT_REDIRECT_URL` names another address. The document names the
profile in `<meta name="papaia-studio-profile">` (`papaia` with a catalog, else `standalone`), and names
`<meta name="papaia-studio-people">` while a manager with a user page is there; in
the platform the console's tenant branding is off and name and logo are the frame's. The
console keeps no theme or language of its own (no switch, no browser storage, no
`theme-init.js`). The page header comes from `routes.json`
(STUDIO-035, see below); the terms follow in STUDIO-038 to STUDIO-043.

The navigation groups come from the gateway's table `console_nav.py` (S-24 Nr. 3, STUDIO-037):
the same rule decides whether an entry shows and whether the document route serves its address
(otherwise `403` with the kit's state "Nicht gefunden oder nicht erlaubt"). The rows into the
manager are built from the catalog's manager surface and are left out without it; the former
page "Personen" answers `308` to the manager's user page, `404` without a manager. The console's
command palette keeps listing the console pages.

### Shell contract of kit 0.4 and the way back (2026-12-24)

Studio renders the shell of kit 0.4.1 (`contract/shell/shell.md`):

- The brand links to `/`, Studio's own start page; My area stays in the account menu.
- Studio passes its own release as `module.version`. The last line of the sidebar names the
  platform's release (from the catalog) and Studio's.
- Every row of `console_nav.py` names a symbol of the kit's sprite, each a different one: the open
  sidebar shows the symbols only when every row has one, and the narrow rail shows nothing else.
- `POST /_kit/sidebar` writes the cookie with the kit's `sidebar_set_cookie`. Studio knows no
  platform domain, so the cookie stays one of Studio's own host and the state of the sidebar is
  not shared with the other modules. A setting for the domain can follow when the platform gives
  the add-on that domain.
- The writer of the audit outbox does not set the kit's new option `source`: no quarantine, no new
  table, a refused row holds the outbox as before. Gateway migration 8 is written out in
  `platform_audit.py`, because the kit's `outbox_ddl` now also lists the quarantine's tables and a
  released migration never changes.

**Way back.** Another module opens an app or a task of Studio with `from=<module>:<target>:<key>`.
Documents below `/run/`, `/a/` and `/tasks/` then carry

```html
<meta name="papaia-way-back" content="{&quot;title&quot;: &quot;Mein Bereich&quot;, &quot;url&quot;: &quot;https://...&quot;}">
```

(JSON, HTML-escaped) in `main`, before the console's entry script; like the profile, the console
has to move it into `head` before React takes over `main`. Title and address are the
catalog's, resolved by the kit's `resolve_from`; the parameter is only a reference and none of its
text reaches the document. The element is missing without a catalog, for a missing, repeated,
unknown, foreign or malformed value and for a module that is not running: no message, no redirect.
The reference grants nothing. `from` survives the sign-in, as described above.

### Page header from the route table (STUDIO-035, UXB-P11)

The frame owns the page's one `h1`, the `<title>` and the breadcrumb, but only the console knows
its routes. Every route of the console's router carries its header in `handle` (`page(title_key,
{ crumbs, object })`, `apps/console/src/lib/routeTable.ts`). `npm run build` runs
`scripts/routes-json.mjs` afterwards: it loads the route table through Vite's module loader in
production mode and writes `dist/routes.json` (`papaia-studio.console-routes/1`: pattern, title
key, breadcrumb keys with own targets, an optional object parameter, and the German and English
text of every key). A page without a title key, a key without text or a crumb with a parameter the
path lacks fails the build. The gateway image copies the file with the manifest
(`PAPAIA_STUDIO_CONSOLE_ROUTES`) and refuses to start without a valid one (unknown fields, foreign
targets, multi-line texts and a missing catch-all `/*` are refused).

The gateway matches a document path as the router ranks routes (static segment before parameter
before splat) and renders title, `h1` and breadcrumb in the request language; the catch-all page
answers `404`. A row with an object (`kind: app`, `/apps/{app_id}` and `/build/{draft_id}`) names
the app in the title only after `GET /api/v1/apps/{id}` answers `200` for the session's principal
(the control plane's own rights check); on `/apps/...` the same read that confirms the object
(S-25) yields the name, on `/build/...` a second read with a 2 s limit follows the draft check. An
object the person may not see is refused before (`403`, "Nicht gefunden oder nicht erlaubt");
any other failure keeps the generic title, so the name of an app the person may not read never
appears. Kiosk sessions keep the generic title.

In the browser no page renders its own `h1` inside the frame: `PageHeader` and the state, runner
and kiosk screens hand their title to `window.pkShell.update({ title, focus: false })`; focus
after a route change goes to the frame's heading as before. The breadcrumb (the page's own, else
the route table's) replaces the served one above the frame's `h1` with client-side links, because
the kit's `pkShell.update` does not update the breadcrumb. A page's actions go into the
frame's `.pk-actions` by portal. Outside the frame (the Vite dev entry) the console still renders
its own heading.

### Consequences

- Good: one renderer for the frame in every module; language and theme in the first byte; the
  scripts a console page runs are named by the build that the gateway image carries.
- Good: no runtime dependency from the gateway on the console for start-up.
- Bad: the gateway image build runs the console build once more (same inputs, same output).
- Bad: images of gateway and console must come from the same commit; the doctor reports a
  mismatch, the browser would otherwise load a missing entry.

### Confirmation

Gateway tests render the kit's reference inputs through the document path and compare with
`contract/shell/expected` after `normalize_shell`; document, sign-in, catalog, kit file and
manifest tests; a repository test over the nginx templates; console tests for the layout and the
mount point.

## Pros and cons of the other options

- **Manifest from the console at runtime:** a start-order dependency between the two services and
  a second trust path for the names of the scripts the page runs.
- **Unhashed entry names:** no immutable caching; an update breaks open tabs that still load the
  old chunks.
- **React draws the frame:** no first-byte theme and language (PLT-28), a second implementation of
  the kit's renderer (PLT-24).
