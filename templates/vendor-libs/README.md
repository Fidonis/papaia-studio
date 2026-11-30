# Vetted libraries

Third-party libraries that are known to work inside a papaia Studio app: in the sandboxed frame,
under the app CSP (`script-src 'self'`, `connect-src 'none'`) and with Trusted Types
(`require-trusted-types-for 'script'; trusted-types 'none'`). Each directory holds the **unmodified
upstream file(s)** of one release plus that release's licence file, nothing else.

The list of record, with the SHA-384 of every file, is
`packages/core/src/papaia_studio_core/vetted/libraries.yaml` (owned by the core package). The check
pipeline recognises a bundle file under `vendor/<name>@<version>/` whose hash matches that list
(`dependency.vetted_library`, info) and exempts it from the `js.*` pattern findings. A file under
such a path whose hash differs is blocked (`dependency.vetted_hash_mismatch`). The runtime
protection (CSP, sandbox, bridge) applies to vetted files exactly as to all others; "vetted" only
means "known to work and known to be the published bytes".

| Library | Version | Licence | Files | Use it for |
|---|---|---|---|---|
| Chart.js | 4.4.4 | MIT | `chart.js@4.4.4/chart.umd.js` | Charts on canvas (classic script, global `Chart`) |
| uPlot | 1.6.31 | MIT | `uplot@1.6.31/uPlot.esm.js`, `uplot@1.6.31/uPlot.min.css` | Fast time-series charts (ES module) |
| Preact | 10.24.3 | MIT | `preact@10.24.3/preact.module.js` | Components without HTML strings (ES module) |
| htm | 3.1.1 | Apache-2.0 | `htm@3.1.1/htm.module.js` | Tagged templates that compile to `h()` calls, used with Preact |
| Pico CSS | 2.0.6 | MIT | `@picocss/pico@2.0.6/pico.min.css` | Accessible default styles, light and dark |

SHA-384 (hex) of each file as vendored here:

| File | SHA-384 |
|---|---|
| `chart.js@4.4.4/chart.umd.js` | `1b8dfaf99da7940f3e3cda1e46f59dc4a6ef39ff04ff2fa5631aa1b76881c0d1d3403579089af7f801958fc7c6662e6d` |
| `uplot@1.6.31/uPlot.esm.js` | `59f3dc11ec48168188d2e0fa0ab529bfe363bc1a01f1cb5111aef8a59024f22209d988b786af139d642002ac0fc3c497` |
| `uplot@1.6.31/uPlot.min.css` | `21f57407b308398b8ef7990ef46e7248a3f3ffce73a8534e02cf22cb8b642b9cddf62ce124007c6fb947af062aaa6604` |
| `preact@10.24.3/preact.module.js` | `b82e7084e7710962f9c2e5decb181273a6e64c45b178968677967969a20f0e1c473b8a7f9bf6ee9fd64eab2188509950` |
| `htm@3.1.1/htm.module.js` | `93bfcfcb1717390ff37c9ab5bf44ccfc27012d0da6d8dcc6836b5f1de85d8091aa718ed107020fe187beb2c1be40ad48` |
| `@picocss/pico@2.0.6/pico.min.css` | `ecfd0d55ef4b3c36d408017e7c7d91f04830cf5baa347f3736cfdb7c96347cdd9708304c508d92f601b320e21104ab00` |

Verify a copy with `openssl dgst -sha384 -r <file>` (or `shasum -a 384`).

## Using a vetted library in an app

Copy the library's directory into the app bundle under `vendor/` and reference it with a relative
path. Never load it from a CDN: the CSP blocks every external URL.

```html
<!-- Chart.js: classic script, then your module -->
<script src="vendor/chart.js@4.4.4/chart.umd.js"></script>
<script type="module" src="app.js"></script>
```

```js
// Preact with htm: no HTML strings anywhere, values stay text
import { h, render } from "./vendor/preact@10.24.3/preact.module.js";
import htm from "./vendor/htm@3.1.1/htm.module.js";
const html = htm.bind(h);
render(html`<p>${untrustedValue}</p>`, document.getElementById("root"));
```

Notes per library:

- **Chart.js**: set `animation: false` when an app is used on low-powered terminals; always give
  the canvas `role="img"` and an `aria-label`, and offer the numbers as a table as well
  (`templates/kpi-dashboard` shows the pattern without a library).
- **uPlot**: include `uPlot.min.css`; the legend is built with DOM calls and is Trusted-Types safe.
- **Preact**: never use `dangerouslySetInnerHTML`; Trusted Types refuses it at run time and the
  `js.inner_html` check reports it. Import `preact.module.js` directly: the hooks and htm
  integration builds import the bare name `preact`, which a bundle without an import map cannot
  resolve, so they are not on the list.
- **Pico CSS**: classless defaults; respects `prefers-color-scheme`. Check contrast of your own
  colours on top of it.

## Adding or updating a library

1. Take the files from the published package of a release that is at least two weeks old; do not
   rebuild or minify them yourself.
2. Put them, with the release's licence file, under `<name>@<version>/` (scoped packages keep their
   scope folder, for example `@picocss/pico@2.0.6/`). Nothing else goes into such a directory: the
   repository treats it as third-party code (ADR-0045).
3. Add a probe for it in `probe.js` and the library name to `tests/e2e/vetted-libs.spec.ts`; run
   the suite in all engines. It must render with zero CSP reports.
4. Ask the core maintainers to add the entry with its SHA-384 hashes to `libraries.yaml`; the core
   test fails until every listed file exists here with that hash.
5. Update the table above and the build rules in `templates/prompt-pack/`.

## The probe page

`index.html`, `violations.js` and `probe.js` form the sandbox probe used by
`tests/e2e/vetted-libs.spec.ts`. They are project files (MIT) and are not part of any app
bundle.
