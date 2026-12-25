// @vitest-environment node
/**
 * PDFs become pictures (ADR-0103), with the real reader and the PDFs of the
 * test set. Drawing uses the reader's own canvas for Node; how a browser under
 * the shell's CSP does it is shown by the end-to-end test.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";

import { isPdf, type PdfDeps, PdfTooLongError, preparePdf, SAFE_OPTIONS } from "../../src/features/runner/pdf";

interface NodeCanvas {
  readonly width: number;
  readonly height: number;
  encode(type: "jpeg", quality: number): Promise<Uint8Array<ArrayBuffer>>;
  getContext(type: "2d"): { getImageData(x: number, y: number, w: number, h: number): { data: Uint8ClampedArray } };
}

const require = createRequire(import.meta.url);
const { createCanvas } = require("@napi-rs/canvas") as { createCanvas(width: number, height: number): NodeCanvas };
const reader = dirname(require.resolve("pdfjs-dist/package.json"));
const FILES = join(fileURLToPath(new URL("../../../..", import.meta.url)), "tests", "document-check", "files");

/** Share of dark pixels per page: text was drawn, not only a white sheet. */
const ink: number[] = [];

const DEPS: PdfDeps = {
  decode: () => Promise.reject(new Error("not used")),
  encode: async ({ source }) => {
    const canvas = source as unknown as NodeCanvas;
    const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if ((data[i] ?? 255) < 128) dark += 1;
    ink.push(dark / (data.length / 4));
    return new Blob([await canvas.encode("jpeg", 85)], { type: "image/jpeg" });
  },
  load: (data) => Promise.resolve(getDocument({ data, ...SAFE_OPTIONS, useWorkerFetch: false, standardFontDataUrl: `${join(reader, "standard_fonts")}/`, wasmUrl: `${join(reader, "wasm")}/` })),
  canvas: (width, height) => ({ canvas: createCanvas(width, height) as unknown as HTMLCanvasElement, release: () => undefined }),
};

const file = (name: string): Blob => new Blob([readFileSync(join(FILES, name))]);

describe("PDF pages", () => {
  it.each([
    ["02-en-lithium.pdf", 1],
    ["09-en-last-page.pdf", 3],
    ["13-de-battery-tool.pdf", 1],
    ["05-de-un-column.pdf", 1],
    ["24-en-two-pages.pdf", 2],
  ])("%s becomes %i JPEG page(s) with something on them", async (name, count) => {
    ink.length = 0;
    const pages = await preparePdf(file(name), 8, 2048, DEPS);
    expect(pages).toHaveLength(count);
    for (const page of pages) {
      expect(Math.max(page.width, page.height)).toBeGreaterThanOrEqual(2047);
      expect(page.blob.type).toBe("image/jpeg");
      expect([...new Uint8Array(await page.blob.slice(0, 3).arrayBuffer())]).toEqual([0xff, 0xd8, 0xff]);
    }
    // Fonts that the PDF does not carry are drawn too.
    expect(Math.min(...ink)).toBeGreaterThan(0.002);
  }, 30_000);

  it("refuses a longer PDF as a whole and names its pages", async () => {
    await expect(preparePdf(file("09-en-last-page.pdf"), 2, 2048, DEPS)).rejects.toEqual(new PdfTooLongError(3));
  });

  it("says that a broken PDF cannot be read", async () => {
    await expect(preparePdf(new Blob(["%PDF-1.7 nothing here"]), 2, 2048, DEPS)).rejects.toMatchObject({ reason: "pdf_unreadable" });
  });

  it("looks at the content, not at the name or type", async () => {
    expect(await isPdf(file("02-en-lithium.pdf"))).toBe(true);
    expect(await isPdf(file("01-de-paint.jpg"))).toBe(false);
    expect(await isPdf(new Blob(["x"], { type: "application/pdf" }))).toBe(false);
  });
});
