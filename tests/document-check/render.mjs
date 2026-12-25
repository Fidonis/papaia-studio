#!/usr/bin/env node
/**
 * Turns the test set into the pages a model gets: `<id>-<page>.jpg` in one
 * folder. PDFs are drawn with the reader and the options of the shell
 * (`apps/console/src/features/runner/pdf.ts`), photos are copied.
 *
 * Usage: node tests/document-check/render.mjs <folder>
 */
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../../apps/console/package.json"));
const reader = dirname(require.resolve("pdfjs-dist/package.json"));
const { getDocument } = await import(pathToFileURL(join(reader, "legacy/build/pdf.mjs")).href);
const { createCanvas } = createRequire(join(reader, "package.json"))("@napi-rs/canvas");

const EDGE = 2048;
const [folder] = process.argv.slice(2);
if (folder === undefined) {
  process.stderr.write("usage: node tests/document-check/render.mjs <folder>\n");
  process.exit(2);
}
mkdirSync(folder, { recursive: true });

for (const entry of JSON.parse(readFileSync(join(here, "cases.json"), "utf-8"))) {
  const source = join(here, "files", entry.file);
  if (entry.format === "jpg") {
    copyFileSync(source, join(folder, `${entry.id}-1.jpg`));
    continue;
  }
  const task = getDocument({ data: new Uint8Array(readFileSync(source)), disableFontFace: true, useWasm: false, verbosity: 0, standardFontDataUrl: `${join(reader, "standard_fonts")}/`, wasmUrl: `${join(reader, "wasm")}/` });
  const pdf = await task.promise;
  for (let n = 1; n <= pdf.numPages; n += 1) {
    const page = await pdf.getPage(n);
    const natural = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: EDGE / Math.max(natural.width, natural.height) });
    const canvas = createCanvas(Math.floor(viewport.width), Math.floor(viewport.height));
    await page.render({ canvas, viewport, background: "#ffffff" }).promise;
    writeFileSync(join(folder, `${entry.id}-${String(n)}.jpg`), await canvas.encode("jpeg", 85));
  }
  await task.destroy();
}
