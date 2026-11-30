#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Copies the shared template files (scripts/shared/*) into every template.
//
// Templates must be self-contained: `papaia-studio init --template <name>` copies a
// single directory, and the app-host serves a bundle without access to
// anything outside it. Sharing by copy keeps that property; this script keeps
// the copies identical.
//
// Usage: node templates/scripts/sync-shared.mjs [--check]
//   --check  exit with status 1 if any copy differs (used in CI and tests)

import { readFile, readdir, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = dirname(here);
const sharedDir = join(here, "shared");

/** @returns {Promise<string[]>} template directory names (those with a manifest) */
export async function listTemplates() {
  const entries = await readdir(root, { withFileTypes: true });
  const names = [];
  for (const entry of entries) {
    if (!entry.isDirectory()) {
      continue;
    }
    const manifest = await readFile(join(root, entry.name, "papaia-studio.yaml"), "utf8").catch(() => null);
    if (manifest !== null) {
      names.push(entry.name);
    }
  }
  return names.sort();
}

async function main() {
  const check = process.argv.includes("--check");
  const shared = (await readdir(sharedDir)).sort();
  const drift = [];
  for (const template of await listTemplates()) {
    // Block apps (app.screens.json) are rendered by the block runtime and do
    // not use the hand-written helpers.
    const blockApp = await readFile(join(root, template, "app.screens.json"), "utf8").catch(() => null);
    if (blockApp !== null) {
      continue;
    }
    for (const file of shared) {
      const expected = await readFile(join(sharedDir, file), "utf8");
      const target = join(root, template, file);
      const actual = await readFile(target, "utf8").catch(() => null);
      if (actual === expected) {
        continue;
      }
      if (check) {
        drift.push(`${template}/${file}`);
      } else {
        await writeFile(target, expected);
        console.log(`updated ${template}/${file}`);
      }
    }
  }
  if (drift.length > 0) {
    console.error(`Shared template files differ from templates/scripts/shared/: ${drift.join(", ")}`);
    console.error("Run: node templates/scripts/sync-shared.mjs");
    process.exitCode = 1;
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}
