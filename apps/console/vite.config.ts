/**
 * Vite configuration for the console.
 *
 * The SDK is resolved from its TypeScript sources so that the console never
 * depends on a stale `dist/` build of the workspace package.
 *
 * During development, `/config.json` is served from environment variables
 * (production serves it from nginx, see `nginx/`), and `/gw` is proxied to a
 * gateway so that the session cookie stays first-party.
 */
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const sdkSource = (path: string): string => fileURLToPath(new URL(`../../packages/sdk/src/${path}`, import.meta.url));

/** The block runtime (`packages/blocks`, ADR-0058), also from its sources. */
const blocksSource = fileURLToPath(new URL("../../packages/blocks/src/index.ts", import.meta.url));

function devRuntimeConfig(): Plugin {
  return {
    name: "papaia-studio-dev-runtime-config",
    configureServer(server) {
      server.middlewares.use("/config.json", (_req, res) => {
        res.setHeader("Content-Type", "application/json");
        res.setHeader("Cache-Control", "no-store");
        res.end(
          JSON.stringify({
            usercontentOrigin: process.env["PAPAIA_STUDIO_USERCONTENT_URL"] ?? "http://127.0.0.1:8081",
            defaultLocale: process.env["PAPAIA_STUDIO_DEFAULT_LOCALE"] ?? "de",
          }),
        );
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), devRuntimeConfig()],
  resolve: {
    alias: [
      { find: /^@papaia-studio\/sdk\/bridge$/u, replacement: sdkSource("bridge/index.ts") },
      { find: /^@papaia-studio\/sdk$/u, replacement: sdkSource("index.ts") },
      { find: /^@papaia-studio\/blocks$/u, replacement: blocksSource },
      { find: /^@papaia-studio\/blocks\/blocks\.css$/u, replacement: blocksSource.replace(/index\.ts$/u, "blocks.css") },
    ],
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/gw": { target: process.env["PAPAIA_STUDIO_GATEWAY_URL"] ?? "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
  build: {
    outDir: "dist",
    // dist/.vite/manifest.json names the entry script and stylesheets; the
    // gateway image carries it and renders every document with them (ADR-0084).
    manifest: true,
    sourcemap: false,
    // No inline polyfill code: the production CSP has no 'unsafe-inline'.
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    // The editor chunk (CodeMirror with six language modes) is loaded only on the
    // builder route; the entry chunk stays well below this limit.
    chunkSizeWarningLimit: 600,
  },
});
