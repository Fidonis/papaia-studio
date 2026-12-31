/**
 * The shell's file dialog (ADR-0117).
 *
 * An app asks for a file with `studio.files.pick()`; the bridge calls the
 * runner's `pickFile` host hook, which opens this dialog. The app frame never
 * gets a file input that reaches the device: the person chooses the file here,
 * on the shell origin, sees its name and size and uploads it. The app receives
 * only the stored attachment (id, name, size, type and check status).
 *
 * `accept` narrows the chooser as a convenience. What counts is the gateway's
 * check by content: a refusal (wrong type, macro, script, too large, malware,
 * no scanner) is shown here with the gateway's own text, and the person may
 * choose another file.
 */
import { classes } from "@papaia/kit";
import type { FileKind } from "@papaia-studio/sdk";
import { type ReactNode, useId, useRef, useState } from "react";

import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";

/** Extensions and types the chooser offers per kind; the gateway decides by content. */
const ACCEPT: Readonly<Record<FileKind, readonly string[]>> = {
  pdf: [".pdf", "application/pdf"],
  image: [".png", ".jpg", ".jpeg", ".webp", "image/png", "image/jpeg", "image/webp"],
  text: [".txt", ".csv", "text/plain", "text/csv"],
  office: [
    ".docx",
    ".xlsx",
    ".pptx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ],
};

const ALL_KINDS: readonly FileKind[] = ["pdf", "image", "text", "office"];

/** The `accept` attribute of the file input for the asked kinds (all when empty). */
export function acceptAttribute(kinds: readonly FileKind[]): string {
  return (kinds.length === 0 ? ALL_KINDS : kinds).flatMap((kind) => ACCEPT[kind]).join(",");
}

/** What the upload reported: stored (the dialog closes) or a refusal of this file (it stays open). */
export type FileUploadResult = { readonly status: "stored" } | { readonly status: "rejected"; readonly messageKey: string };

export interface FileDialogProps {
  /** Open while a request is pending. */
  readonly request: { readonly accept: readonly FileKind[] } | null;
  readonly appName: string;
  /** Translated name of the class the file is stored under. */
  readonly className: string;
  /**
   * Stores the file. Resolves `stored` when the request is answered (success or
   * a final refusal the app gets), `rejected` when the gateway refused this file;
   * rejects when the person may retry (network trouble).
   */
  readonly onUpload: (file: File) => Promise<FileUploadResult>;
  readonly onCancel: () => void;
}

/** File size in words: bytes, KB or MB with the person's number format. */
export function sizeText(bytes: number, locale: string): string {
  const format = (value: number, digits: number): string => new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value);
  if (bytes < 1024) return `${format(bytes, 0)} B`;
  if (bytes < 1024 * 1024) return `${format(bytes / 1024, 0)} KB`;
  return `${format(bytes / (1024 * 1024), 1)} MB`;
}

export function FileDialog({ request, appName, className, onUpload, onCancel }: FileDialogProps): ReactNode {
  const { t, core, locale } = useI18n();
  const open = request !== null;
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<{ readonly kind: "upload" } | { readonly kind: "rejected"; readonly messageKey: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const hintId = useId();

  // Reset whenever the dialog closes (state derived during render, no effect).
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (!open) {
      setFile(null);
      setError(null);
      setBusy(false);
    }
  }

  const choose = (chosen: File | undefined): void => {
    if (chosen === undefined) return;
    setFile(chosen);
    setError(null);
    // Choosing the same file again must fire `change` again.
    if (fileInput.current !== null) fileInput.current.value = "";
  };

  const upload = async (): Promise<void> => {
    if (file === null) return;
    setBusy(true);
    setError(null);
    try {
      const result = await onUpload(file);
      if (result.status === "rejected") {
        setError({ kind: "rejected", messageKey: result.messageKey });
        setFile(null);
        setBusy(false);
      }
    } catch {
      setError({ kind: "upload" });
      setBusy(false);
    }
  };

  const footer = (
    <>
      <Button onClick={onCancel} disabled={busy}>
        {t("device.file.cancel")}
      </Button>
      <Button variant="primary" icon="upload" busy={busy} disabled={file === null} onClick={() => void upload()}>
        {busy ? t("device.file.uploading") : t("device.file.upload")}
      </Button>
    </>
  );

  return (
    <Dialog
      open={open}
      title={t("device.file.title", { app: appName })}
      description={t("device.file.intro", { app: appName, class: className })}
      onClose={onCancel}
      dismissible={!busy}
      // One cancel action in the footer: no extra "Close" next to "Cancel" (usability review).
      closeLabel={null}
      footer={footer}
    >
      {error === null ? null : (
        <Alert tone={error.kind === "upload" ? "danger" : "warning"} live="assertive">
          <p>{error.kind === "upload" ? t("device.file.errors.upload") : core(error.messageKey)}</p>
        </Alert>
      )}
      <div className="capture">
        <div className="capture__actions">
          <Button
            icon="upload"
            disabled={busy}
            aria-describedby={hintId}
            onClick={() => {
              fileInput.current?.click();
            }}
          >
            {file === null ? t("device.file.choose") : t("device.file.chooseOther")}
          </Button>
          <input
            ref={fileInput}
            type="file"
            accept={acceptAttribute(request?.accept ?? [])}
            className={classes.srOnly}
            tabIndex={-1}
            // The visible "Choose file" button opens it; screen readers get that button only.
            aria-hidden="true"
            data-testid="file-input"
            onChange={(event) => {
              choose(event.target.files?.[0]);
            }}
          />
        </div>
        <p id={hintId} className="capture__hint">
          {t("device.file.hint")}
        </p>
        {file === null ? null : (
          <p role="status">{t("device.file.chosen", { name: file.name, size: sizeText(file.size, locale) })}</p>
        )}
      </div>
    </Dialog>
  );
}
