#!/usr/bin/env node
/**
 * Writes dist/routes.json from the console's route table (UXB-P11, S-24):
 * pattern -> title key and breadcrumb keys of every page, with the German and
 * English texts of those keys. The gateway image carries the file next to the
 * Vite manifest and renders `h1`, `<title>` and the breadcrumb of the first
 * byte from it (ADR-0084).
 *
 * The route table (`src/routes.tsx`) is the one source: it is loaded through
 * Vite's module loader in production mode, so the file lists the routes of the
 * production build. A page without a title key, a key without text in one
 * language, or a crumb with a parameter the path lacks fails the build.
 *
 * Usage: node scripts/routes-json.mjs [--out <file>]   (default: dist/routes.json)
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));

/** The `routes.json` document of the route table, as the production build sees it. */
async function buildRoutesDocument() {
  const server = await createServer({
    root,
    mode: "production",
    configFile: resolve(root, "vite.config.ts"),
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null },
    define: { "import.meta.env.DEV": "false" },
  });
  try {
    const { routes } = await server.ssrLoadModule("/src/routes.tsx");
    const { routesDocument } = await server.ssrLoadModule("/src/lib/routeTable.ts");
    const { CATALOGS } = await server.ssrLoadModule("/src/i18n/index.tsx");
    return routesDocument(routes, CATALOGS);
  } finally {
    await server.close();
  }
}

async function main() {
  const at = process.argv.indexOf("--out");
  const out = at >= 0 && process.argv[at + 1] ? resolve(process.argv[at + 1]) : resolve(root, "dist", "routes.json");
  const doc = await buildRoutesDocument();
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`);
  process.stdout.write(`routes.json: ${String(doc.routes.length)} routes -> ${out}\n`);
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    process.stderr.write(`routes.json: ${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  });
}
