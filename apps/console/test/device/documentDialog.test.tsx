/** The document dialog (ADR-0103): several photos or a PDF, a limit that is said, nothing taken over in part. */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DocumentDialog, type DocumentDialogProps } from "../../src/features/runner/DocumentDialog";
import { type PdfDeps, PdfPrepareError } from "../../src/features/runner/pdf";
import type { PreparedPhoto } from "../../src/features/runner/photo";
import { axe, renderWithProviders } from "../utils";

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xdb, 0, 4, 0, 0]);
const photo = (name = "note.png"): File => new File(["picture"], name, { type: "image/png" });
const pdf = (): File => new File(["%PDF-1.7"], "note.pdf", { type: "application/pdf" });

function deps(pdfPages: number | Error = 2): PdfDeps {
  return {
    decode: () => Promise.resolve({ source: document.createElement("canvas"), width: 100, height: 200 }),
    encode: () => Promise.resolve(new Blob([JPEG], { type: "image/jpeg" })),
    canvas: () => ({ canvas: document.createElement("canvas"), release: () => undefined }),
    load: () =>
      pdfPages instanceof Error
        ? Promise.reject(pdfPages)
        : Promise.resolve({
            promise: Promise.resolve({
              numPages: pdfPages,
              getPage: () => Promise.resolve({ getViewport: ({ scale }: { scale: number }) => ({ width: 100 * scale, height: 200 * scale }), render: () => ({ promise: Promise.resolve() }), cleanup: () => undefined }),
            }),
            destroy: () => Promise.resolve(),
          } as unknown as Awaited<ReturnType<PdfDeps["load"]>>),
  };
}

function open(props: Partial<DocumentDialogProps> = {}) {
  const onUse = vi.fn((_pages: readonly PreparedPhoto[], _onPage: (page: number) => void) => Promise.resolve());
  const onCancel = vi.fn();
  renderWithProviders(<DocumentDialog request={{ maxEdge: 2048, maxPages: 3 }} appName="Notes" className="Internal" onUse={onUse} onCancel={onCancel} deps={deps()} {...props} />);
  return { onUse, onCancel };
}

const choose = async (...files: File[]): Promise<void> => {
  await userEvent.upload(await screen.findByTestId("document-file"), files);
};
const pages = (): number => screen.queryAllByRole("listitem").length;

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("document dialog", () => {
  it("says the limit, takes photos and PDFs together and hands over all pages", async () => {
    const { onUse } = open();
    const dialog = await screen.findByRole("dialog", { name: "Document for Notes" });
    expect(dialog).toHaveTextContent("At most 3 pages");
    expect(screen.getByRole("button", { name: "Use 0 pages" })).toBeDisabled();
    // Phones open the camera for `capture` and then offer no PDF.
    expect(screen.getByTestId("document-file")).not.toHaveAttribute("capture");
    await choose(photo());
    await screen.findByRole("button", { name: "Use 1 page" });
    await choose(pdf());
    await waitFor(() => { expect(pages()).toBe(3); });
    expect(within(dialog).getByText("3 of at most 3 pages")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose file" })).toBeDisabled();
    expect(await axe(document.body)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Use 3 pages" }));
    expect(onUse.mock.calls[0]?.[0]).toHaveLength(3);
  });

  it("takes nothing of a PDF that is too long, and keeps what was there", async () => {
    open({ deps: deps(3) });
    await choose(photo());
    await screen.findByRole("button", { name: "Use 1 page" });
    await choose(pdf());
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The document has 4 pages, this app reads at most 3. Nothing was taken over.");
    expect(pages()).toBe(1);
  });

  it("counts chosen pictures the same way", async () => {
    open();
    await choose(photo("1.png"), photo("2.png"), photo("3.png"), photo("4.png"));
    expect(await screen.findByRole("alert")).toHaveTextContent("4 pages");
    expect(pages()).toBe(0);
  });

  it("names a PDF with a password", async () => {
    open({ deps: { ...deps(), load: () => Promise.reject(new PdfPrepareError("pdf_locked")) } });
    await choose(pdf());
    expect(await screen.findByRole("alert")).toHaveTextContent("protected with a password");
  });

  it("removes a page again", async () => {
    open();
    await choose(photo("1.png"), photo("2.png"));
    await userEvent.click(await screen.findByRole("button", { name: "Remove page 1" }));
    expect(pages()).toBe(1);
  });

  it("stays open with every page when saving fails, and says which page is being saved", async () => {
    let fail: () => void = () => undefined;
    const onUse = vi.fn((_: readonly PreparedPhoto[], onPage: (page: number) => void) => {
      onPage(2);
      return new Promise<void>((_resolve, reject) => { fail = () => { reject(new Error("offline")); }; });
    });
    open({ onUse });
    await choose(photo("1.png"), photo("2.png"));
    await userEvent.click(await screen.findByRole("button", { name: "Use 2 pages" }));
    expect(await screen.findByRole("button", { name: "Saving page 2 of 2 …" })).toBeInTheDocument();
    act(() => { fail(); });
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be saved");
    expect(pages()).toBe(2);
  });

  it("takes one page after the other with the camera and releases it", async () => {
    const stop = vi.fn();
    const media = { getTracks: () => [{ stop }] } as unknown as MediaStream;
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    vi.spyOn(HTMLVideoElement.prototype, "videoWidth", "get").mockReturnValue(100);
    vi.spyOn(HTMLVideoElement.prototype, "videoHeight", "get").mockReturnValue(200);
    open({ request: { maxEdge: 2048, maxPages: 2 }, getUserMedia: () => Promise.resolve(media) });
    await userEvent.click(await screen.findByRole("button", { name: "Use camera" }));
    await userEvent.click(await screen.findByRole("button", { name: "Take page 1" }));
    await userEvent.click(await screen.findByRole("button", { name: "Take page 2" }));
    await waitFor(() => { expect(pages()).toBe(2); });
    expect(stop).toHaveBeenCalled();
  });
});
