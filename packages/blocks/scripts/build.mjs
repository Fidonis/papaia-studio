#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Builds @papaia-studio/blocks into dist/:
//
//   dist/index.js     ES module for workspaces that bundle it themselves (the
//                     console's builder preview); imports "preact" and "htm".
//   dist/blocks.js    the runtime for app bundles, a single ES module that
//                     imports the vetted, hash-pinned library files next to it
//                     in the bundle: ../preact@10.24.3/preact.module.js and
//                     ../htm@3.1.1/htm.module.js (see templates/vendor-libs).
//   dist/blocks.css   the stylesheet.
//   dist/types/       type declarations.
//
// Preact and htm are not bundled into blocks.js on purpose: the check
// pipeline recognises the unchanged vetted files by SHA-384 and skips them,
// while it scans everything else. Bundled copies would be scanned as app code
// and would no longer match the vetted hashes.
//
// The JSON Schema is inlined without its annotations ($id, $schema,
// descriptions, titles, defaults): they are not needed for validation, and the
// $id URL would be reported as an external URL in every app bundle.

import { execFileSync } from "node:child_process";
import { copyFile, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { rolldown } from "rolldown";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const dist = join(root, "dist");
const pkg = JSON.parse(await readFile(join(root, "package.json"), "utf8"));

/** Vetted library files the runtime imports, as seen from vendor/papaia-studio-blocks/. */
export const VETTED_IMPORTS = {
  preact: `../preact@${pkg.dependencies.preact}/preact.module.js`,
  htm: `../htm@${pkg.dependencies.htm}/htm.module.js`,
};

const ANNOTATIONS = new Set(["$schema", "$id", "$comment", "description", "title", "default", "examples"]);

/** Removes annotation keywords from schema nodes (never from `properties` maps). */
function stripSchema(node) {
  if (Array.isArray(node)) return node.map(stripSchema);
  if (typeof node !== "object" || node === null) return node;
  const out = {};
  for (const [key, value] of Object.entries(node)) {
    if (ANNOTATIONS.has(key) && (key === "default" || key === "examples" || typeof value === "string")) continue;
    if ((key === "properties" || key === "$defs") && typeof value === "object" && value !== null) {
      out[key] = Object.fromEntries(Object.entries(value).map(([name, sub]) => [name, stripSchema(sub)]));
    } else {
      out[key] = stripSchema(value);
    }
  }
  return out;
}

const schemaPlugin = {
  name: "strip-schema-annotations",
  transform(code, id) {
    if (!id.endsWith("screens.v1.json")) return null;
    return { code: JSON.stringify(stripSchema(JSON.parse(code))), moduleType: "json" };
  },
};

async function bundle(file, rewrite) {
  const build = await rolldown({
    input: join(root, "src", "index.ts"),
    external: ["preact", "htm"],
    plugins: [schemaPlugin],
    platform: "browser",
    logLevel: "warn",
  });
  const { output } = await build.generate({ format: "es", sourcemap: false });
  await build.close();
  const chunks = output.filter((o) => o.type === "chunk");
  if (chunks.length !== 1) {
    throw new Error(`expected one chunk, got ${String(chunks.length)}`);
  }
  let code = chunks[0].code;
  if (rewrite) {
    for (const [name, path] of Object.entries(VETTED_IMPORTS)) {
      code = code.replace(new RegExp(`(from\\s*)(["'])${name}\\2`, "gu"), `$1"${path}"`);
    }
    if (/from\s*["'](?:preact|htm)["']/u.test(code)) {
      throw new Error("a bare preact/htm import is left in blocks.js");
    }
  }
  const banner = `// @papaia-studio/blocks ${String(pkg.version)} - MIT - Fidonis GmbH and contributors\n`;
  await writeFile(join(dist, file), banner + code);
  return code.length;
}

await rm(dist, { recursive: true, force: true });
await mkdir(dist, { recursive: true });
const size = await bundle("blocks.js", true);
await bundle("index.js", false);
await copyFile(join(root, "src", "blocks.css"), join(dist, "blocks.css"));
execFileSync(process.execPath, [join(root, "..", "..", "node_modules", "typescript", "bin", "tsc"), "-p", join(root, "tsconfig.build.json")], { stdio: "inherit" });
console.log(`built dist/blocks.js (${String(Math.round(size / 1024))} KiB), dist/index.js, dist/blocks.css, dist/types`);
