#!/usr/bin/env node
/**
 * Generates src/api/generated/control-plane.ts from the control plane's
 * committed OpenAPI document (services/control-plane/openapi.json).
 *
 * Why generated: the console used to keep hand-written copies of the response
 * shapes, and they drifted from the server (ADR-0015, ADR-0018). The OpenAPI
 * document is produced from the server's own response models and is checked
 * against the code by the control plane's tests, so types derived from it are
 * the only ones that cannot silently disagree with what the server sends.
 *
 * The generated file is committed so that a schema change shows up as a
 * reviewable diff. `--check` regenerates in memory and fails when the
 * committed file differs; CI and the contract test both run it.
 *
 * Usage:
 *   node scripts/generate-api-types.mjs          # write the file
 *   node scripts/generate-api-types.mjs --check  # fail on drift
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import openapiTS, { astToString } from "openapi-typescript";

const here = dirname(fileURLToPath(import.meta.url));
export const CONSOLE_ROOT = join(here, "..");
export const REPOSITORY_ROOT = join(CONSOLE_ROOT, "..", "..");
export const OPENAPI_PATH = join(REPOSITORY_ROOT, "services", "control-plane", "openapi.json");
export const OUTPUT_PATH = join(CONSOLE_ROOT, "src", "api", "generated", "control-plane.ts");

const HEADER = `/* eslint-disable */
/**
 * Control-plane API types, generated from services/control-plane/openapi.json
 * by apps/console/scripts/generate-api-types.mjs (openapi-typescript, pinned).
 *
 * Do not edit by hand. Regenerate with \`npm run api:generate -w @papaia-studio/console\`;
 * \`npm run api:check\` and the contract test fail when this file is stale.
 */
`;

/**
 * Renders the TypeScript source for an OpenAPI document.
 *
 * `immutable` makes every property and array readonly, matching how the
 * console treats server data (never mutated in place, only replaced through
 * query invalidation).
 *
 * @param {Record<string, unknown>} document parsed OpenAPI document
 * @returns {Promise<string>} the file content, newline terminated
 */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in generate-api-types.d.mts
export async function render(document) {
  const ast = await openapiTS(document, { immutable: true, alphabetize: false, exportType: false, defaultNonNullable: false });
  const body = astToString(ast).replace(/\r\n/gu, "\n").trimEnd();
  return `${HEADER}\n${body}\n`;
}

/** Reads the committed OpenAPI document and renders the types. */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in generate-api-types.d.mts
export async function renderCurrent() {
  return render(JSON.parse(readFileSync(OPENAPI_PATH, "utf8")));
}

async function main() {
  const check = process.argv.includes("--check");
  const expected = await renderCurrent();
  const shown = relative(REPOSITORY_ROOT, OUTPUT_PATH);
  if (check) {
    const actual = existsSync(OUTPUT_PATH) ? readFileSync(OUTPUT_PATH, "utf8") : "";
    if (actual !== expected) {
      console.error(`${shown} is out of date; run: npm run api:generate -w @papaia-studio/console`);
      process.exit(1);
    }
    console.log(`${shown} matches the OpenAPI document.`);
    return;
  }
  mkdirSync(dirname(OUTPUT_PATH), { recursive: true });
  writeFileSync(OUTPUT_PATH, expected);
  console.log(`wrote ${shown}`);
}

if (process.argv[1] !== undefined && fileURLToPath(import.meta.url) === process.argv[1]) {
  await main();
}
