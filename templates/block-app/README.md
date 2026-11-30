# Template: block-app

A defect report assembled from blocks instead of written by hand (ADR-0058):
a short introduction, a form with an optional photo, and the latest reports
as a searchable table. It is `starterScreens("form")` of
`@papaia-studio/blocks`.

| | |
|---|---|
| Permissions | `store:reports`, `media` (photo, class `internal`) |
| Store | `reports` (internal, no personal columns) |
| Risk tier as shipped | G, private reach |
| SDK calls | `user.me`, `store.query`, `store.insert`, `media.capture`, `ui.setTitle`, `ui.navigate` |

## Files

| File | What it is |
|---|---|
| `app.screens.json` | The app: data sources, tables, screens and blocks. Edit this file (or let the builder edit it). |
| `papaia-studio.yaml` | The manifest. `spec.permissions` and `spec.store` are derived from `app.screens.json` by `deriveManifestSpec`; do not edit them by hand. |
| `index.html`, `app.js`, `app.css` | The same for every block app: load the runtime, boot it with the real SDK client. |
| `app.screens.js` | Generated from `app.screens.json` (not committed). An app frame has no network access at all (`connect-src 'none'`), so the page cannot read a JSON file; it imports this module instead. |
| `vendor/` | Generated: the SDK, the block runtime and the vetted Preact, htm and Chart.js files (not committed). |

Create the generated files with:

```sh
npm run build -w @papaia-studio/sdk && npm run build -w @papaia-studio/blocks
node templates/scripts/vendor-sdk.mjs templates/block-app
node templates/scripts/vendor-blocks.mjs templates/block-app
```

## How the runtime stays inside the sandbox

- Preact and htm render every block; text from data is always text. The
  runtime contains no `innerHTML`, no `eval`, no dynamic `import()` and no
  style attributes, so it runs under the app CSP with Trusted Types.
- Preact, htm and Chart.js are the unchanged vetted files under
  `vendor/<name>@<version>/`; the check pipeline recognises them by hash.
- Every data access goes through the SDK; the gateway enforces the manifest
  exactly as for hand-written apps.

## Custom blocks

A `custom` block names a module of the bundle, for example
`"module": "custom/map.js"`. Import it in `app.js` and pass it to the
runtime; the runtime never loads code by itself:

```js
import map from "./custom/map.js";
void bootBlockApp({ root, client: studio, screens, modules: { "custom/map.js": map } });
```

The module's default export receives `(element, ctx)`; `ctx` offers only the
sources and tables the block declares.
