# papaia Studio console

The console is the shell of papaia Studio. It runs apps in a sandboxed frame. It
also hosts the catalog, the builder, reviews, the inventory, qualification,
administration and compliance screens. It is a static React application. All
data comes from the control-plane API through the gateway on the shell origin.

- React 18, TypeScript (strict), Vite, React Router, TanStack Query
- CodeMirror 6 in the builder
- German (default) and English, with every text in `src/i18n/`
- WCAG 2.2 AA, checked with axe in the test suite and by a contrast test on the
  design tokens
- Own design system (tokens, components, shell), light and dark mode, vendored
  Inter font and Lucide icons; see
  [docs/guides/console-design-system.md](../../docs/guides/console-design-system.md)
  and the living style guide at `/styleguide` (development builds only)
- MIT, © Fidonis GmbH and contributors

## Screens

| Route | Screen | Who sees it |
|---|---|---|
| `/a/:slug/*` | Runner: frame bar (name, owner, status, data access summary, report problem), sandboxed app frame, kill notice | everyone with access to the app |
| `/catalog` | Search by text, department, data source and purpose; duplicate hint | everyone |
| `/my-apps`, `/my-apps/new`, `/my-apps/:id/versions` | Drafts, check for similar apps, version history with before/after and restore | qualification Q1+ |
| `/builder/:appId` | File tree, editor, assistant (LLM through the gateway), preview with demo data, "Request publish" dialog (capability diff, data sheet, purpose and retention) | Q1+ |
| `/reviews`, `/reviews/:id` | Queue with SLA and check ampel; plain-language and code diff; approve or reject with reason | `reviewer` |
| `/inventory` | Apps and registered legacy tools; registration form; CSV/JSON export | `inventory_manager`, `platform_admin`, `auditor` |
| `/qualification` | Own level, modules, quiz up to Q2, expiry reminders | everyone |
| `/admin` | Connectors (tool pinning, drift), data views, presets and policy with four-eyes, kill switch with impact preview, LLM catalog, quotas | `platform_admin`, `policy_admin`, `killswitch` |
| `/compliance/works-council` | Read-only view for the works council | `works_council` |
| `/compliance/privacy` | Records of processing export; access and erasure requests with four-eyes | `privacy_coordinator` |
| `/compliance/audit` | Trail viewer with chain verification and export | `auditor` |
| `/compliance/metrics` | Aggregated metrics, small groups suppressed | `works_council`, `privacy_coordinator`, `auditor`, `platform_admin` |
| `/about/manager-visibility` | "What can my manager see?" | everyone |

The navigation hides screens a person cannot use. The server enforces every
permission again; the console never decides governance questions itself. Risk
tier, check results, approvers, SLA and four-eyes state are all computed on the
server and only displayed here.

## Architecture

```
src/
  api/          typed client (http.ts), endpoints (endpoints.ts), wire types (types.ts),
                session and CSRF context (context.tsx)
  assets/       vendored fonts with their licences
  components/   design system: buttons, form controls, combobox, data table, dialogs,
                drawers, confirm dialog, menus, popover, tooltip, command palette, toasts,
                charts, KPI tiles, timeline, stepper, code and diff views, governance pills;
                icons/ holds the vendored icon data, styleguide/ the dev-only style guide
  features/     one folder per area; runner/ holds the frame and bridge wiring;
                an optional routes.tsx per area is mounted in the shell (ADR-0024)
  i18n/         de.ts (source of keys), en.ts, core-messages.json (generated)
  layout/       application shell (sidebar, top bar, drawer) and the navigation model
  lib/          theme, command registry, page tokens, fuzzy ranking, hooks, storage
  styles/       tokens (light, dark, high contrast), fonts, base, components, shell
```

### Runner and bridge

`features/runner/AppFrame.tsx` creates the iframe imperatively, in this order:

1. Set the attributes: `sandbox="allow-scripts allow-forms allow-modals"`
   (never `allow-same-origin`, `allow-popups` or `allow-downloads`; ADR-0010),
   `referrerpolicy="no-referrer"`, an explicit `'none'` `allow` list and
   `name="ty:<nonce>"` with a fresh nonce.
2. Start the `@papaia-studio/sdk/bridge` listener (`createBridge`) for that frame,
   bound to the nonce and the bundle's `<tenant>/<digest>`, with the tenant
   link policy from the launch answer (`link_policy`; absent means every link
   is refused). `ui.openLink` requests open `LinkDialog`, which shows host and
   full address and opens confirmed links with `noopener,noreferrer`.
3. Only then set `src` to the bundle on the user-content origin.

This order means the app's first `hello` always reaches a listening bridge.
The app identity sent to the gateway (`app_id`, `app_slug`, `version`) comes
from the launch answer of the control plane, never from the app. Calls go
through `createFetchTransport` to `/gw/v1/rpc` with the CSRF header. The
runner reacts as follows:

- A `killed` answer replaces the frame with the kill notice. The notice does
  not name the switched-off resource.
- An expired session switches the console to the sign-in screen.
- A refused message is reported to `/gw/v1/security-events`, without payload.

The inner path of a deep link (`/a/<slug>/orders/17?tab=2`) is validated and
handed to the app as the fragment of the bundle URL (ADR-0015).

### Messages from `papaia_studio_core`

The texts for policy reasons (`policy.*`) and check findings (`check.*`) are
defined once in `papaia_studio_core.messages` and exported to
`src/i18n/core-messages.json`:

```sh
npm run messages:sync -w @papaia-studio/console   # regenerate
npm run messages:check -w @papaia-studio/console  # fail if out of date (CI)
```

The same command writes `src/i18n/kit-messages.json` from the vendored kit:
the fixed texts of the empty, loading and error states (patterns 6 to 8 of
the interface specification), the kit codes with their error classes, the
loading times and the forbidden patterns for visible text.

### Empty, loading and error states

- `EmptyView` (pattern 6): a symbol, one sentence what appears here, at most
  one action.
- `LoadingState`, `Loading`, `LoadingBlock` (pattern 7): visible after 0.3 s,
  "Das dauert länger als üblich." after 10 s, after 30 s a message with
  "Erneut versuchen" instead of an endless spinner. Pages that draw their own
  placeholders (the catalog's cards, `DataTable` rows) use `useLoadStages`,
  whose retry starts the stages anew. The API client gives up a GET after the
  same 30 s (`load_timeout`); writes are not cut off.
- `ErrorState` (pattern 8): what happened (with a consequence sentence of the
  kit's closed list where the person triggered something: pass `triggered` for
  write failures), exactly one action,
  and "Kennung: <correlation id>" with a copy button. `src/api/codeList.ts`
  maps module codes, server codes and HTTP statuses to kit codes; the server's
  own text is never shown. Every request sends `X-Papaia-Correlation-Id`; the
  id the gateway echoes is the one in the message and in its logs and audit
  rows. Pages that read from Flow or Data pass `target="flow"`/`"data"`, so an
  unreachable answer names the module.
- `StatePage`: "Kein Zugang" and "Nicht gefunden oder nicht erlaubt" with the
  kit texts.

`test/states.test.tsx` runs the kit's forbidden patterns over the console's
error, case and empty texts and over the kit texts it shows.

## Runtime configuration

The image serves `/config.json` from environment variables. The entrypoint
validates them and refuses to start on an invalid value.

| Variable | Required | Meaning |
|---|---|---|
| `PAPAIA_STUDIO_USERCONTENT_URL` | no | Bare origin of the app-host. Recommended on a second domain of its own, e.g. `https://example-apps.com`. Empty: `https://<PAPAIA_STUDIO_CORE_APP_DOMAIN>` when that is set; for a shell under `papaia.localhost` the core's local app host `https://<env>.papaia-apps.localhost`; otherwise the base domain at `https://apps.<base domain>` (the host of `PAPAIA_STUDIO_PUBLIC_URL` without its first label). Always with the port of `PAPAIA_STUDIO_PUBLIC_URL`. Never the shell origin or the base domain above it (default ports normalised). Plain `http` only for loopback. Also the only `frame-src` in the CSP. |
| `PAPAIA_STUDIO_CORE_APP_DOMAIN` | no | The papAIa core's second domain for apps (`INGRESS_APP_DOMAIN` of its root `.env`), where the core serves the add-on's `apps` host. Set, the app origin is that domain, and a different `PAPAIA_STUDIO_USERCONTENT_URL` is refused. |
| `PAPAIA_STUDIO_DEFAULT_LOCALE` | no | `de` (default) or `en`. A person's own choice, their profile language and their browser language take precedence, in this order. |
| `PAPAIA_STUDIO_PUBLIC_URL` | with an empty `PAPAIA_STUDIO_USERCONTENT_URL` | Shell origin; the app origin is derived from it, and an app origin equal to it is refused. |
| `PAPAIA_STUDIO_GATEWAY_UPSTREAM` | yes | `service:port` of the gateway (Helm: the full service name `<release>-gateway.<namespace>.svc.cluster.local:8080`). nginx keeps only `/assets/`, `/healthz`, `/config.json`, `/sw.js`, `/manifest.webmanifest`, `/favicon.svg`, the icons and the offline page; every other path goes to the gateway, which renders each console document in the kit frame and serves `/_kit/` (ADR-0084). The name is resolved per request through the container's DNS server (first `nameserver` of `/etc/resolv.conf`), so the console starts before the gateway and follows a recreated container. |
| `PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM` | no | `service:port` of the builder MCP server. Set, the console also passes `/gw/`, `/api/`, `/scim/v2/`, the gateway's `/.well-known/` documents and `/builder/mcp` on (`nginx/routes.conf.template`), for a proxy that serves one upstream per host name (papAIa add-on). Empty: the proxy in front routes those paths. |

## Security

- **Session.** An HttpOnly session cookie is set by the gateway. No token is
  ever stored in the browser, and every request is `same-origin` with
  `redirect: "error"`. State-changing requests send the double-submit CSRF
  header `X-Papaia-Studio-CSRF`, and POST requests send an `Idempotency-Key`.
- **Content Security Policy** (nginx):

  ```
  default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:;
  font-src 'self'; connect-src 'self'; frame-src <usercontent>; child-src <usercontent>;
  form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none';
  worker-src 'none'; manifest-src 'self'
  ```

  The build emits no inline script and no inline style. React and CodeMirror
  set styles through the CSSOM, which `style-src 'self'` permits.
- **Other headers.** The image also sends `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: no-referrer`, COOP and CORP `same-origin`, and a deny-all
  `Permissions-Policy`.
- **Untrusted input.** Problem documents are filtered to short string fields
  before display. Download URLs from apps must be gateway paths on the shell
  origin.
- **Container.** It runs as a non-root numeric user and works with a read-only
  root filesystem and a tmpfs on `/tmp`. The server only accepts `GET` and
  `HEAD`.

## Development

```sh
npm ci
PAPAIA_STUDIO_GATEWAY_URL=http://127.0.0.1:8000 \
PAPAIA_STUDIO_USERCONTENT_URL=http://127.0.0.1:8081 \
npm run dev -w @papaia-studio/console        # http://127.0.0.1:5173, /gw proxied to the gateway

npm run typecheck -w @papaia-studio/console
npm run lint -w @papaia-studio/console
npm run test -w @papaia-studio/console        # Vitest, Testing Library, vitest-axe
npm run test:coverage -w @papaia-studio/console
npm run build -w @papaia-studio/console
```

Container image (build context is the repository root):

```sh
docker build -f apps/console/Dockerfile -t papaia-studio-console .
docker run --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --user 10001:10001 -p 8080:8080 \
  -e PAPAIA_STUDIO_USERCONTENT_URL=https://papaia-studio-apps.example.com papaia-studio-console
```

## API contract

No OpenAPI document exists yet, so `src/api/types.ts` and
`src/api/endpoints.ts` are the client-side contract and are written by hand.
Paths are relative to `/api/v1` (proxied by the gateway with a signed principal assertion) unless they start with `/gw`.

The conventions are:

- Lists use `page_token` and `next_page_token` (ADR-0015).
- Custom actions use the `resource:action` form, e.g. `reviews/{id}:approve`
  or `killswitches:preview`.
- Errors are RFC 9457 problem documents with `code`, `message_key` and
  `support_code`.

Once the control plane publishes its OpenAPI document, the types will be
generated from it.
