/**
 * The shell's document dialog (ADR-0103): one or more photos, or a PDF whose
 * pages become photos. An app asks for it with `studio.media.captureDocument()`.
 *
 * The rules of the photo dialog hold for every page (ADR-0057): the camera
 * belongs to the shell, the shell re-encodes every picture without location or
 * device data, the person sees each page before it is stored, and the app gets
 * attachment ids only.
 *
 * The number of pages is limited and always shown. A document that is longer is
 * refused as a whole, because a part of it would look like all of it.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";

import { Button, IconButton } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { cameraError, type CaptureDialogProps, defaultGetUserMedia, drawPreview, stopStream } from "./CaptureDialog";
import { browserPdfDeps, isPdf, type PdfDeps, PdfPrepareError, PdfTooLongError, preparePdf } from "./pdf";
import { BROWSER_PHOTO_DEPS, encodeDrawable, PhotoPrepareError, preparePhoto, type PreparedPhoto } from "./photo";

export interface DocumentDialogProps {
  /** Open while a request is pending. */
  readonly request: { readonly maxEdge: number; readonly maxPages: number } | null;
  readonly appName: string;
  /** Translated name of the class the pages are stored under. */
  readonly className: string;
  /**
   * Stores the pages; resolves when the request is answered, rejects when the
   * person may retry (network trouble). `onPage` names the page being stored.
   */
  readonly onUse: (pages: readonly PreparedPhoto[], onPage: (page: number) => void) => Promise<void>;
  readonly onCancel: () => void;
  readonly getUserMedia?: CaptureDialogProps["getUserMedia"];
  /** Image and PDF seams; tests inject fakes (happy-dom has no canvas). */
  readonly deps?: PdfDeps;
}

type ErrorKey = "cameraDenied" | "cameraMissing" | "cameraFailed" | "too_large" | "unreadable" | "encode_failed" | "upload" | "pdf_locked" | "pdf_unreadable" | "pdf_empty";
type Problem = { readonly key: ErrorKey } | { readonly key: "too_many"; readonly pages: number };

const DEPS = browserPdfDeps(BROWSER_PHOTO_DEPS);

function problemOf(failure: unknown): Problem {
  if (failure instanceof PdfTooLongError) return { key: "too_many", pages: failure.pages };
  if (failure instanceof PdfPrepareError || failure instanceof PhotoPrepareError) return { key: failure.reason };
  return { key: "encode_failed" };
}

function PagePreview({ photo, label }: { readonly photo: PreparedPhoto; readonly label: string }): ReactNode {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (canvas.current !== null) void drawPreview(canvas.current, photo);
  }, [photo]);
  return (
    <div role="img" aria-label={label}>
      <canvas ref={canvas} className="capture__page" aria-hidden="true" />
    </div>
  );
}

export function DocumentDialog({ request, appName, className, onUse, onCancel, getUserMedia, deps = DEPS }: DocumentDialogProps): ReactNode {
  const { t } = useI18n();
  const open = request !== null;
  const maxEdge = request?.maxEdge ?? 2048;
  const maxPages = request?.maxPages ?? 1;
  const camera = getUserMedia ?? defaultGetUserMedia();
  const fileInput = useRef<HTMLInputElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  /** Counts dialogs: pages prepared for a closed one are dropped. */
  const session = useRef(0);
  const [cameraState, setCameraState] = useState<"off" | "starting" | "live">("off");
  const [pages, setPages] = useState<readonly PreparedPhoto[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState(false);
  const [storing, setStoring] = useState<number | null>(null);
  const hintId = useId();

  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    setPages([]);
    setProblem(null);
    setBusy(false);
    setStoring(null);
    setCameraState("off");
  }

  const releaseCamera = useCallback(() => {
    stopStream(stream.current);
    stream.current = null;
  }, []);
  const stopCamera = useCallback(() => {
    releaseCamera();
    setCameraState("off");
  }, [releaseCamera]);
  useEffect(() => {
    session.current += 1;
    if (!open) releaseCamera();
  }, [open, releaseCamera]);
  useEffect(() => releaseCamera, [releaseCamera]);

  const room = maxPages - pages.length;

  const startCamera = async (): Promise<void> => {
    if (camera === undefined) {
      setProblem({ key: "cameraMissing" });
      return;
    }
    const mine = session.current;
    setProblem(null);
    setCameraState("starting");
    try {
      const media = await camera({ video: { facingMode: { ideal: "environment" }, width: { ideal: 2560 }, height: { ideal: 1440 } }, audio: false });
      if (mine !== session.current) {
        stopStream(media);
        return;
      }
      stream.current = media;
      const element = video.current;
      if (element !== null) {
        element.srcObject = media;
        await element.play().catch(() => undefined);
      }
      setCameraState("live");
    } catch (failure) {
      if (mine !== session.current) return;
      setCameraState("off");
      setProblem({ key: cameraError(failure) });
    }
  };

  /** Runs one step that adds pages; a problem adds none of them. */
  const add = async (prepare: () => Promise<readonly PreparedPhoto[]>): Promise<void> => {
    const mine = session.current;
    setBusy(true);
    setProblem(null);
    try {
      const found = await prepare();
      if (mine === session.current) setPages((before) => [...before, ...found]);
    } catch (failure) {
      if (mine === session.current) setProblem(problemOf(failure));
    } finally {
      if (mine === session.current) setBusy(false);
    }
  };

  const takePhoto = async (): Promise<void> => {
    const element = video.current;
    if (element === null) return;
    await add(async () => [await encodeDrawable({ source: element, width: element.videoWidth, height: element.videoHeight }, maxEdge, deps)]);
    if (room <= 1) stopCamera();
  };

  const chooseFiles = async (files: readonly File[]): Promise<void> => {
    if (files.length === 0) return;
    stopCamera();
    await add(async () => {
      const found: PreparedPhoto[] = [];
      for (const file of files) {
        if (await isPdf(file)) {
          try {
            found.push(...(await preparePdf(file, room - found.length, maxEdge, deps)));
          } catch (failure) {
            // Counted with the pages that are already here.
            throw failure instanceof PdfTooLongError ? new PdfTooLongError(pages.length + found.length + failure.pages) : failure;
          }
        } else if (found.length >= room) throw new PdfTooLongError(pages.length + files.length);
        else found.push(await preparePhoto(file, maxEdge, deps));
      }
      return found;
    });
  };

  const use = async (): Promise<void> => {
    stopCamera();
    setProblem(null);
    setBusy(true);
    setStoring(1);
    const mine = session.current;
    try {
      await onUse(pages, (page) => {
        if (mine === session.current) setStoring(page);
      });
    } catch {
      if (mine !== session.current) return;
      setProblem({ key: "upload" });
      setBusy(false);
      setStoring(null);
    }
  };

  const cancel = (): void => {
    stopCamera();
    onCancel();
  };

  return (
    <Dialog
      open={open}
      title={t("device.document.title", { app: appName })}
      description={t("device.document.intro", { app: appName, class: className })}
      onClose={cancel}
      dismissible={false}
      closeLabel={null}
      footer={
        <>
          <Button onClick={cancel}>{t("device.capture.cancel")}</Button>
          <Button variant="primary" icon="check" busy={storing !== null} disabled={pages.length === 0 || busy} onClick={() => void use()}>
            {storing === null ? t(pages.length === 1 ? "device.document.useOne" : "device.document.use", { count: pages.length }) : t("device.document.storing", { page: storing, pages: pages.length })}
          </Button>
        </>
      }
      size="lg"
    >
      {problem === null ? null : (
        <Alert tone={problem.key === "upload" ? "danger" : "warning"} live="assertive">
          <p>{problem.key === "too_many" ? t("device.document.errors.too_many", { pages: problem.pages, count: maxPages }) : problem.key.startsWith("pdf_") || problem.key === "upload" ? t(`device.document.errors.${problem.key as "pdf_locked" | "pdf_unreadable" | "pdf_empty" | "upload"}`) : t(`device.capture.errors.${problem.key as Exclude<ErrorKey, "pdf_locked" | "pdf_unreadable" | "pdf_empty">}`)}</p>
        </Alert>
      )}
      <div className="capture">
        <p id={hintId} className="capture__hint">
          {t("device.document.hint", { count: maxPages })}
        </p>
        <div className="capture__actions">
          {cameraState === "off" ? (
            <Button icon="eye" onClick={() => void startCamera()} disabled={busy || room <= 0 || camera === undefined}>
              {t("device.capture.useCamera")}
            </Button>
          ) : (
            <>
              <Button variant="primary" icon="circle-dot" busy={busy} disabled={cameraState !== "live" || busy || room <= 0} onClick={() => void takePhoto()}>
                {t("device.document.takePage", { page: pages.length + 1 })}
              </Button>
              <Button variant="ghost" onClick={stopCamera}>
                {t("device.capture.stopCamera")}
              </Button>
            </>
          )}
          <Button
            icon="upload"
            busy={busy && cameraState === "off" && storing === null}
            disabled={busy || room <= 0}
            aria-describedby={hintId}
            onClick={() => {
              fileInput.current?.click();
            }}
          >
            {t("device.document.choose")}
          </Button>
          <input
            ref={fileInput}
            type="file"
            // Without `capture`: phones would open the camera and offer no PDF.
            accept="image/*,application/pdf,.pdf"
            multiple
            className={classes.srOnly}
            tabIndex={-1}
            aria-hidden="true"
            data-testid="document-file"
            onChange={(event) => {
              const files = [...(event.target.files ?? [])];
              // Choosing the same file again must fire `change` again.
              event.target.value = "";
              void chooseFiles(files);
            }}
          />
        </div>
        <div className="capture__stage" hidden={cameraState === "off"}>
          <video ref={video} className="capture__video" muted playsInline aria-label={t("device.capture.cameraPreview")} />
          {cameraState === "starting" ? <p role="status">{t("device.capture.cameraStarting")}</p> : null}
        </div>
        <p role="status" className="capture__count">
          {busy && storing === null ? t("device.document.preparing") : t("device.document.count", { pages: pages.length, count: maxPages })}
        </p>
        {pages.length === 0 ? null : (
          <ol className="capture__pages">
            {pages.map((page, i) => (
              // Pages are only added at the end or removed; the picture is the identity.
              <li key={`${String(i)}-${String(page.blob.size)}`}>
                <PagePreview photo={page} label={t("device.document.page", { page: i + 1 })} />
                <span>{t("device.document.page", { page: i + 1 })}</span>
                <IconButton
                  icon="trash-2"
                  size="sm"
                  label={t("device.document.remove", { page: i + 1 })}
                  disabled={busy}
                  onClick={() => {
                    setPages((before) => before.filter((_, j) => j !== i));
                    setProblem(null);
                  }}
                />
              </li>
            ))}
          </ol>
        )}
      </div>
    </Dialog>
  );
}
