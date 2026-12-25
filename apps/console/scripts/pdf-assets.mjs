#!/usr/bin/env node
/**
 * Copies what the PDF reader (pdfjs-dist, ADR-0103) loads by address to
 * public/assets/pdf-<version>/: the fonts for PDFs that do not carry their
 * own, and the decoders for scans in JBIG2 and JPEG 2000 as plain script,
 * because the shell's CSP allows no WebAssembly. Runs before `vite` and
 * `vite build`; the folder is not committed. The browser asks for a file only
 * when a PDF needs it.
 */
import { copyFileSync, mkdirSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const assets = fileURLToPath(new URL("../public/assets", import.meta.url));
const source = dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"));
const { version } = JSON.parse(readFileSync(join(source, "package.json"), "utf-8"));

const files = [
  ["LICENSE", "LICENSE"],
  ...readdirSync(join(source, "standard_fonts")).map((name) => [`standard_fonts/${name}`, `fonts/${name}`]),
  ...["jbig2_nowasm_fallback.js", "openjpeg_nowasm_fallback.js", "LICENSE_JBIG2", "LICENSE_OPENJPEG", "LICENSE_PDFJS_JBIG2", "LICENSE_PDFJS_OPENJPEG"].map((name) => [`wasm/${name}`, `decoders/${name}`]),
];

mkdirSync(assets, { recursive: true });
for (const name of readdirSync(assets)) if (name.startsWith("pdf-")) rmSync(join(assets, name), { recursive: true });
for (const [from, to] of files) {
  const target = join(assets, `pdf-${version}`, to);
  mkdirSync(dirname(target), { recursive: true });
  copyFileSync(join(source, from), target);
}
process.stdout.write(`pdf-assets: ${String(files.length)} files of pdfjs-dist ${version}\n`);
