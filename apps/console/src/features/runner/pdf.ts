/**
 * PDFs in the document dialog (ADR-0103): the shell draws every page and hands
 * it on as a JPEG, so that the gateway keeps storing one kind of file and never
 * parses a PDF.
 *
 * The reader (pdf.js) is about 2 MB. It is loaded when somebody chooses a PDF,
 * never with the console. It runs in a worker of the shell's own origin and
 * without WebAssembly and generated code, as the CSP demands. Forms, links and
 * scripts of a PDF are not carried out: only pixels leave this file.
 */
import type { PDFDocumentLoadingTask } from "pdfjs-dist";

import { encodeDrawable, MAX_SOURCE_BYTES, type PhotoDeps, PhotoPrepareError, type PreparedPhoto } from "./photo";

/** Why a PDF was not taken over; each has a message in `device.document.errors`. */
export type PdfError = "pdf_locked" | "pdf_unreadable" | "pdf_empty";

export class PdfPrepareError extends Error {
  override readonly name = "PdfPrepareError";

  constructor(readonly reason: PdfError) {
    super(reason);
  }
}

/** The PDF has more pages than fit. Nothing is taken over: a part would look like the whole. */
export class PdfTooLongError extends Error {
  override readonly name = "PdfTooLongError";

  constructor(readonly pages: number) {
    super("pdf_too_long");
  }
}

/** A drawing surface of the browser, or a stand-in in tests. */
export interface PdfCanvas {
  readonly canvas: HTMLCanvasElement;
  release(): void;
}

export interface PdfDeps extends PhotoDeps {
  /** Opens a PDF; `verbosity` and addresses are the caller's. */
  load(data: Uint8Array): Promise<PDFDocumentLoadingTask>;
  canvas(width: number, height: number): PdfCanvas;
}

/** Whether a chosen file is a PDF, by its content: the type is only what the system guessed. */
export async function isPdf(file: Blob): Promise<boolean> {
  const head = new Uint8Array(await file.slice(0, 1024).arrayBuffer());
  return new TextDecoder("latin1").decode(head).includes("%PDF-");
}

/** Options that keep the reader within the shell's CSP. */
export const SAFE_OPTIONS = {
  // Glyphs are drawn as shapes: `font-src 'self'` admits no font from memory.
  disableFontFace: true,
  useWasm: false,
  useWorkerFetch: true,
  enableXfa: false,
  // 64 million pixels: a page made of a huge picture must not take the tab down.
  maxImageSize: 64_000_000,
  verbosity: 0,
} as const;

async function loadInBrowser(data: Uint8Array): Promise<PDFDocumentLoadingTask> {
  const [pdfjs, { default: worker }] = await Promise.all([import("pdfjs-dist/legacy/build/pdf.mjs"), import("pdfjs-dist/legacy/build/pdf.worker.mjs?worker&url")]);
  pdfjs.GlobalWorkerOptions.workerSrc = worker;
  const base = `/assets/pdf-${pdfjs.version}/`;
  return pdfjs.getDocument({ data, ...SAFE_OPTIONS, standardFontDataUrl: `${base}fonts/`, wasmUrl: `${base}decoders/` });
}

export function browserCanvas(width: number, height: number): PdfCanvas {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return {
    canvas,
    // Phones run out of canvas memory quickly.
    release: () => {
      canvas.width = 0;
      canvas.height = 0;
    },
  };
}

export function browserPdfDeps(photo: PhotoDeps): PdfDeps {
  return { ...photo, load: loadInBrowser, canvas: browserCanvas };
}

/**
 * Every page of `file` as a JPEG, its longest edge `maxEdge` pixels long. Refuses
 * a PDF with more than `maxPages` pages as a whole.
 */
export async function preparePdf(file: Blob, maxPages: number, maxEdge: number, deps: PdfDeps): Promise<PreparedPhoto[]> {
  if (file.size > MAX_SOURCE_BYTES) throw new PhotoPrepareError("too_large");
  const task = await deps.load(new Uint8Array(await file.arrayBuffer()));
  try {
    const pdf = await task.promise;
    if (pdf.numPages === 0) throw new PdfPrepareError("pdf_empty");
    if (pdf.numPages > maxPages) throw new PdfTooLongError(pdf.numPages);
    const pages: PreparedPhoto[] = [];
    for (let n = 1; n <= pdf.numPages; n += 1) {
      const page = await pdf.getPage(n);
      const natural = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: maxEdge / Math.max(natural.width, natural.height) });
      const width = Math.max(1, Math.floor(viewport.width));
      const height = Math.max(1, Math.floor(viewport.height));
      const surface = deps.canvas(width, height);
      try {
        await page.render({ canvas: surface.canvas, viewport, background: "#ffffff" }).promise;
        pages.push(await encodeDrawable({ source: surface.canvas, width, height }, maxEdge, deps));
      } finally {
        surface.release();
        page.cleanup();
      }
    }
    return pages;
  } catch (error) {
    if (error instanceof PdfPrepareError || error instanceof PdfTooLongError || error instanceof PhotoPrepareError) throw error;
    throw new PdfPrepareError(error instanceof Error && error.name === "PasswordException" ? "pdf_locked" : "pdf_unreadable");
  } finally {
    await task.destroy();
  }
}
