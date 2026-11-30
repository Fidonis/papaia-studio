#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Vendors the app-side build of @papaia-studio/sdk into templates.
//
// Apps cannot load code from a CDN or any other origin (`script-src 'self'`,
// no network at all), so the SDK ships inside every bundle at a fixed path:
//
//   <app>/vendor/papaia-studio-sdk/index.js   (ES module entry; app code imports this)
//   <app>/vendor/papaia-studio-sdk/*.js       (its relative imports)
//   <app>/vendor/papaia-studio-sdk/*.d.ts     (types for editors and `tsc --checkJs`)
//   <app>/vendor/papaia-studio-sdk/VERSION    (the SDK version, for humans and tooling)
//
// Only the app client is copied. The shell bridge (`bridge/`) and the mock
// gateway (`mock/`) never belong in an app bundle.
//
// Usage: node templates/scripts/vendor-sdk.mjs [--sdk-dist <dir>] [<template-or-app-dir> ...]
// Without directories, every template in templates/ is vendored. The SDK must
// be built first: npm run build -w @papaia-studio/sdk

import { copyFile, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { listTemplates } from "./sync-shared.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const templatesRoot = dirname(here);
const defaultDist = resolve(templatesRoot, "..", "packages", "sdk", "dist");

/** Path of the vendored SDK inside an app bundle. Part of the template contract. */
export const VENDOR_PATH = "vendor/papaia-studio-sdk";

/**
 * Copies the client build from `dist` into `<appDir>/vendor/papaia-studio-sdk`,
 * replacing an older copy completely so that removed files do not linger.
 *
 * @param {string} dist built SDK (`packages/sdk/dist`)
 * @param {string} appDir app or template directory
 */
export async function vendorInto(dist, appDir) {
  const files = (await readdir(dist, { withFileTypes: true }))
    .filter((entry) => entry.isFile() && (entry.name.endsWith(".js") || entry.name.endsWith(".d.ts")))
    .map((entry) => entry.name)
    .sort();
  if (!files.includes("index.js")) {
    throw new Error(`No SDK build in ${dist}. Run: npm run build -w @papaia-studio/sdk`);
  }
  const target = join(appDir, VENDOR_PATH);
  await rm(target, { recursive: true, force: true });
  await mkdir(target, { recursive: true });
  for (const file of files) {
    if (file.endsWith(".js")) {
      // Source maps are not shipped, so drop the reference to them.
      const text = await readFile(join(dist, file), "utf8");
      await writeFile(join(target, file), text.replace(/\n\/\/# sourceMappingURL=\S+\s*$/u, "\n"));
    } else {
      await copyFile(join(dist, file), join(target, file));
    }
  }
  const pkg = JSON.parse(await readFile(join(dist, "..", "package.json"), "utf8"));
  await writeFile(join(target, "VERSION"), `${String(pkg.version)}\n`);
  return files.length;
}

async function main() {
  const args = process.argv.slice(2);
  let dist = defaultDist;
  const dirs = [];
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === "--sdk-dist") {
      dist = resolve(args[i + 1] ?? "");
      i += 1;
    } else {
      dirs.push(resolve(args[i] ?? ""));
    }
  }
  const targets = dirs.length > 0 ? dirs : (await listTemplates()).map((name) => join(templatesRoot, name));
  for (const dir of targets) {
    const count = await vendorInto(dist, dir);
    console.log(`vendored ${String(count)} SDK files into ${dir}/${VENDOR_PATH}`);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}
