#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Vendors the block runtime (@papaia-studio/blocks) into block apps.
//
// A block app is a static bundle like every other app: no CDN, no network.
// Next to the SDK (scripts/vendor-sdk.mjs) it carries, at fixed paths:
//
//   <app>/vendor/papaia-studio-blocks/blocks.js    the runtime (ES module)
//   <app>/vendor/papaia-studio-blocks/blocks.css   its stylesheet
//   <app>/vendor/papaia-studio-blocks/blocks.d.ts  types (+ types/), for editors and tsc --checkJs
//   <app>/vendor/papaia-studio-blocks/VERSION
//   <app>/vendor/preact@10.24.3/, htm@3.1.1/, chart.js@4.4.4/
//                                                  the vetted libraries the runtime uses,
//                                                  unchanged from templates/vendor-libs
//   <app>/app.screens.js                           app.screens.json as an ES module
//
// The vetted libraries keep their versioned folder names, so the check
// pipeline recognises them by hash and does not scan them as app code.
// app.screens.js exists because an app frame cannot read a JSON file (no
// fetch, connect-src 'none'); app.screens.json stays the file to edit.
//
// Usage: node templates/scripts/vendor-blocks.mjs [--blocks-dist <dir>] [<app-dir> ...]
// Without directories, every template with an app.screens.json is vendored.
// The runtime must be built first: npm run build -w @papaia-studio/blocks

import { access, copyFile, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { listTemplates } from "./sync-shared.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const templatesRoot = dirname(here);
const defaultDist = resolve(templatesRoot, "..", "packages", "blocks", "dist");
const vendorLibs = join(templatesRoot, "vendor-libs");

/** Path of the vendored runtime inside an app bundle. Part of the template contract. */
export const BLOCKS_VENDOR_PATH = "vendor/papaia-studio-blocks";

/** Vetted libraries a block app needs (folder names under vendor-libs/ and vendor/). */
export const BLOCK_LIBRARIES = ["preact@10.24.3", "htm@3.1.1", "chart.js@4.4.4"];

/**
 * Same text as screensModule() in packages/blocks/src/boot.ts (checked by a test there).
 *
 * @param {unknown} screens parsed app.screens.json
 * @returns {string}
 */
export function screensModuleSource(screens) {
  return `// Generated from app.screens.json. Do not edit; change app.screens.json instead.\nexport default ${JSON.stringify(screens, null, 2)};\n`;
}

/** @param {string} path */
async function exists(path) {
  return access(path).then(
    () => true,
    () => false,
  );
}

/**
 * @param {string} from
 * @param {string} to
 * @param {((text: string, file: string) => string)} [transform]
 * @returns {Promise<void>}
 */
async function copyTree(from, to, transform) {
  await mkdir(to, { recursive: true });
  for (const entry of await readdir(from, { withFileTypes: true })) {
    const source = join(from, entry.name);
    const target = join(to, entry.name);
    if (entry.isDirectory()) {
      await copyTree(source, target, transform);
    } else if (transform !== undefined) {
      await writeFile(target, transform(await readFile(source, "utf8"), target));
    } else {
      await copyFile(source, target);
    }
  }
}

/**
 * Vendors the runtime, the vetted libraries and the screens module into
 * `appDir`, replacing older copies completely.
 *
 * @param {string} dist built runtime (`packages/blocks/dist`)
 * @param {string} appDir app or template directory
 */
export async function vendorBlocksInto(dist, appDir) {
  if (!(await exists(join(dist, "blocks.js")))) {
    throw new Error(`No block runtime build in ${dist}. Run: npm run build -w @papaia-studio/blocks`);
  }
  const target = join(appDir, BLOCKS_VENDOR_PATH);
  await rm(target, { recursive: true, force: true });
  await mkdir(target, { recursive: true });
  await copyFile(join(dist, "blocks.js"), join(target, "blocks.js"));
  await copyFile(join(dist, "blocks.css"), join(target, "blocks.css"));
  // Types refer to the SDK by package name; inside a bundle it sits next door.
  await copyTree(join(dist, "types"), join(target, "types"), (text, file) => {
    const depth = relative(join(target, "types"), dirname(file)).split(sep).filter((p) => p !== "").length;
    const sdk = `${"../".repeat(depth + 2)}papaia-studio-sdk/index.js`;
    return text.replace(/(["'])@papaia-studio\/sdk\1/gu, `"${sdk}"`);
  });
  await writeFile(join(target, "blocks.d.ts"), 'export * from "./types/index.js";\n');
  const pkg = /** @type {{ version: string }} */ (JSON.parse(await readFile(join(dist, "..", "package.json"), "utf8")));
  await writeFile(join(target, "VERSION"), `${String(pkg.version)}\n`);

  for (const library of BLOCK_LIBRARIES) {
    const destination = join(appDir, "vendor", library);
    await rm(destination, { recursive: true, force: true });
    await copyTree(join(vendorLibs, library), destination);
  }

  const screensFile = join(appDir, "app.screens.json");
  if (await exists(screensFile)) {
    const screens = /** @type {unknown} */ (JSON.parse(await readFile(screensFile, "utf8")));
    await writeFile(join(appDir, "app.screens.js"), screensModuleSource(screens));
  }
}

/** Templates that are block apps (they have an app.screens.json). */
export async function listBlockTemplates() {
  const names = [];
  for (const name of await listTemplates()) {
    if (await exists(join(templatesRoot, name, "app.screens.json"))) {
      names.push(name);
    }
  }
  return names;
}

async function main() {
  const args = process.argv.slice(2);
  let dist = defaultDist;
  const dirs = [];
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === "--blocks-dist") {
      dist = resolve(args[i + 1] ?? "");
      i += 1;
    } else {
      dirs.push(resolve(args[i] ?? ""));
    }
  }
  const targets = dirs.length > 0 ? dirs : (await listBlockTemplates()).map((name) => join(templatesRoot, name));
  for (const dir of targets) {
    await vendorBlocksInto(dist, dir);
    console.log(`vendored the block runtime into ${dir}/${BLOCKS_VENDOR_PATH}`);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}
