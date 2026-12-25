/**
 * The shell's photo dialog (contract §5 S6, ADR-0042).
 *
 * An app asks for a photo with `studio.media.capturePhoto()`; the bridge
 * calls the runner's `capturePhoto` host hook, which opens this dialog. The
 * app frame never touches the camera: the iframe's `allow` attribute denies
 * it and the app-host's Permissions-Policy denies it from the inside. Only the
 * shell origin may use the camera (`camera=(self)`).
 *
 * Two ways to a photo, both keyboard operable:
 * - "Use camera": live preview from `getUserMedia` (rear camera preferred),
 *   "Take photo" grabs the current video frame.
 * - "Choose photo": a file input (`capture="environment"` lets phones open
 *   the camera app). Desktops without a camera, and browsers that refuse
 *   camera access, use this path.
 *
 * Whatever the source, the shell re-encodes the picture (`photo.ts`): scaled
 * to `maxEdge`, JPEG 0.85, no EXIF or GPS. The person sees the result before
 * it is stored. "Use photo" uploads it; the app receives only the attachment
 * id and size.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";

import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { BROWSER_PHOTO_DEPS, encodeDrawable, type PhotoDeps, PhotoPrepareError, preparePhoto, type PreparedPhoto } from "./photo";

/** What the dialog reports back. `upload` failures that may succeed later stay in the dialog. */
export type CaptureResult = { readonly status: "used"; readonly photo: PreparedPhoto } | { readonly status: "cancelled" };

export interface CaptureDialogProps {
  /** Open while a request is pending. */
  readonly request: { readonly maxEdge: number } | null;
  readonly appName: string;
  /** Translated name of the class the photo is stored under. */
  readonly className: string;
  /**
   * Stores the photo; resolves when the request is answered (success or a
   * final refusal), rejects when the person may retry (network trouble).
   */
  readonly onUse: (photo: PreparedPhoto) => Promise<void>;
  readonly onCancel: () => void;
  /** Camera access; tests inject a fake. */
  readonly getUserMedia?: ((constraints: MediaStreamConstraints) => Promise<MediaStream>) | undefined;
  /** Image seams; tests inject fakes (happy-dom has no canvas). */
  readonly deps?: PhotoDeps;
}

type CameraState = "off" | "starting" | "live";
type ErrorKey =
  | "cameraDenied"
  | "cameraMissing"
  | "cameraFailed"
  | "too_large"
  | "unreadable"
  | "encode_failed"
  | "upload";

export function defaultGetUserMedia(): CaptureDialogProps["getUserMedia"] {
  if (typeof navigator === "undefined") return undefined;
  const devices = navigator.mediaDevices as MediaDevices | undefined;
  if (devices === undefined || typeof devices.getUserMedia !== "function") return undefined;
  return (constraints) => devices.getUserMedia(constraints);
}

export function cameraError(error: unknown): ErrorKey {
  const name = error instanceof DOMException || error instanceof Error ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "cameraDenied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "cameraMissing";
  return "cameraFailed";
}

export function stopStream(stream: MediaStream | null): void {
  for (const track of stream?.getTracks() ?? []) track.stop();
}

/** Draws the prepared JPEG onto the preview canvas (the shell CSP allows no blob: images). */
export async function drawPreview(canvas: HTMLCanvasElement, photo: PreparedPhoto): Promise<void> {
  if (typeof createImageBitmap !== "function") return;
  try {
    const bitmap = await createImageBitmap(photo.blob);
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
    bitmap.close();
  } catch {
    // The preview is a convenience; the size line below still describes the photo.
  }
}

export function CaptureDialog({ request, appName, className, onUse, onCancel, getUserMedia, deps = BROWSER_PHOTO_DEPS }: CaptureDialogProps): ReactNode {
  const { t } = useI18n();
  const open = request !== null;
  const maxEdge = request?.maxEdge ?? 2048;
  const camera = getUserMedia ?? defaultGetUserMedia();
  const fileInput = useRef<HTMLInputElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const preview = useRef<HTMLCanvasElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [cameraState, setCameraState] = useState<CameraState>("off");
  const [photo, setPhoto] = useState<PreparedPhoto | null>(null);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);
  const hintId = useId();
  const fileId = useId();

  const stopCamera = useCallback(() => {
    stopStream(stream.current);
    stream.current = null;
    setCameraState("off");
  }, []);

  // Reset whenever the dialog closes (state derived during render, no effect) ...
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (!open) {
      setPhoto(null);
      setError(null);
      setBusy(false);
      setCameraState("off");
    }
  }
  // ... and the camera never stays on behind it.
  useEffect(() => {
    if (!open) {
      stopStream(stream.current);
      stream.current = null;
    }
  }, [open]);

  useEffect(() => () => {
    stopStream(stream.current);
  }, []);

  useEffect(() => {
    const canvas = preview.current;
    if (photo !== null && canvas !== null) void drawPreview(canvas, photo);
  }, [photo]);

  const startCamera = async (): Promise<void> => {
    if (camera === undefined) {
      setError("cameraMissing");
      return;
    }
    setError(null);
    setCameraState("starting");
    try {
      const media = await camera({ video: { facingMode: { ideal: "environment" } }, audio: false });
      stream.current = media;
      const element = video.current;
      if (element !== null) {
        element.srcObject = media;
        await element.play().catch(() => undefined);
      }
      setCameraState("live");
    } catch (failure) {
      setCameraState("off");
      setError(cameraError(failure));
    }
  };

  const fail = (failure: unknown): void => {
    setError(failure instanceof PhotoPrepareError ? failure.reason : "encode_failed");
  };

  const takePhoto = async (): Promise<void> => {
    const element = video.current;
    if (element === null) return;
    setBusy(true);
    try {
      const prepared = await encodeDrawable({ source: element, width: element.videoWidth, height: element.videoHeight }, maxEdge, deps);
      stopCamera();
      setPhoto(prepared);
      setError(null);
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy(false);
    }
  };

  const chooseFile = async (file: File | undefined): Promise<void> => {
    if (file === undefined) return;
    setBusy(true);
    stopCamera();
    try {
      setPhoto(await preparePhoto(file, maxEdge, deps));
      setError(null);
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy(false);
      // Choosing the same file again must fire `change` again.
      if (fileInput.current !== null) fileInput.current.value = "";
    }
  };

  const use = async (): Promise<void> => {
    if (photo === null) return;
    setBusy(true);
    setError(null);
    try {
      await onUse(photo);
    } catch {
      setError("upload");
      setBusy(false);
    }
  };

  const cancel = (): void => {
    stopCamera();
    onCancel();
  };

  const footer =
    photo === null ? (
      <Button onClick={cancel}>{t("device.capture.cancel")}</Button>
    ) : (
      <>
        <Button
          onClick={() => {
            setPhoto(null);
            setError(null);
          }}
          disabled={busy}
        >
          {t("device.capture.retake")}
        </Button>
        <Button variant="primary" icon="check" busy={busy} onClick={() => void use()}>
          {busy ? t("device.capture.saving") : t("device.capture.use")}
        </Button>
      </>
    );

  return (
    <Dialog
      open={open}
      title={t("device.capture.title", { app: appName })}
      description={t("device.capture.intro", { app: appName, class: className })}
      onClose={cancel}
      dismissible={false}
      closeLabel={photo === null ? null : t("device.capture.cancel")}
      footer={footer}
      size="lg"
    >
      {error === null ? null : (
        <Alert tone={error === "upload" ? "danger" : "warning"} live="assertive">
          <p>{t(`device.capture.errors.${error}`)}</p>
        </Alert>
      )}
      {photo === null ? (
        <div className="capture">
          <div className="capture__actions">
            {cameraState === "off" ? (
              <Button icon="eye" onClick={() => void startCamera()} disabled={busy || camera === undefined}>
                {t("device.capture.useCamera")}
              </Button>
            ) : (
              <>
                <Button variant="primary" icon="circle-dot" busy={busy} disabled={cameraState !== "live"} onClick={() => void takePhoto()}>
                  {t("device.capture.takePhoto")}
                </Button>
                <Button variant="ghost" onClick={stopCamera}>
                  {t("device.capture.stopCamera")}
                </Button>
              </>
            )}
            <Button
              icon="upload"
              busy={busy && cameraState === "off"}
              aria-describedby={hintId}
              onClick={() => {
                fileInput.current?.click();
              }}
            >
              {t("device.capture.choose")}
            </Button>
            <input
              ref={fileInput}
              id={fileId}
              type="file"
              accept="image/*"
              capture="environment"
              className={classes.srOnly}
              tabIndex={-1}
              // The visible "Choose photo" button opens it; screen readers get that button only.
              aria-hidden="true"
              data-testid="capture-file"
              onChange={(event) => void chooseFile(event.target.files?.[0])}
            />
          </div>
          <p id={hintId} className="capture__hint">
            {t("device.capture.chooseHint")}
          </p>
          <div className="capture__stage" hidden={cameraState === "off"}>
            {/* A live camera picture has no audio and no captions to offer. */}
            <video ref={video} className="capture__video" muted playsInline aria-label={t("device.capture.cameraPreview")} />
            {cameraState === "starting" ? <p role="status">{t("device.capture.cameraStarting")}</p> : null}
          </div>
        </div>
      ) : (
        <figure className="capture__result">
          <div role="img" aria-label={t("device.capture.preview")}>
            <canvas ref={preview} className="capture__preview" aria-hidden="true" />
          </div>
          <figcaption role="status">{t("device.capture.previewSize", { width: photo.width, height: photo.height })}</figcaption>
        </figure>
      )}
    </Dialog>
  );
}
