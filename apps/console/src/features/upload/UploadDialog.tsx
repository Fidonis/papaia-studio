/**
 * "Start from files" and "Upload files" (contract §4 M5, ADR-0038).
 *
 * People who built an app with a chat assistant end up with a folder or a
 * single HTML file. This dialog takes a folder, a ZIP archive or files (drop
 * zone, plus keyboard-accessible buttons because dragging is not available to
 * everyone, WCAG 2.5.7), uploads them as one ordinary commit, and shows the
 * server's check report in plain language with one-click fixes where the
 * server says they are safe.
 *
 * The import never publishes anything: a release still goes through the
 * normal publish flow and its reviews. Fix application is a second commit;
 * the server re-runs every check and the result replaces the report, which
 * is announced in a polite live region.
 *
 * What the platform cannot fix by itself goes back to where the code came
 * from: "Copy instruction for your chat assistant" puts the build rules and
 * the open findings on the clipboard, and "Upload corrected files" returns to
 * the drop zone aimed at the same draft. After the first upload created an
 * app, every further upload goes into that app's draft rather than creating
 * a second app.
 */
import { classes } from "@papaia/kit";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type DragEvent, type ReactNode, useId, useRef, useState } from "react";

import { useApi } from "../../api/context";
import type { ImportAppFields, ImportResult } from "../../api/contract02";
import { describeError } from "../../api/errors";
import { invalidate } from "../../api/queries";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { RadioGroup, TextField } from "../../components/Form";
import { Ampel } from "../../components/Governance";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";
import { CopyInstruction, InstructionProvider } from "./AssistantCopy";
import { actionable, presentedCounts, presentedFindings } from "./findings";
import { FixList } from "./FixList";
import { IMPORT_LIMITS, pickedFromDrop, pickedFromList, type Selection, selectionOf } from "./files";
import "./upload.css";

/** Where the files go: a new app, or the current draft of an existing one. */
export type UploadTarget =
  | { readonly kind: "app"; readonly fields: ImportAppFields }
  | { readonly kind: "draft"; readonly appId: string; readonly draftId: string };

export interface UploadDialogProps {
  readonly open: boolean;
  readonly target: UploadTarget;
  readonly onClose: () => void;
  /** Called with the app id after the person chooses to continue in the builder. */
  readonly onOpenBuilder?: (appId: string) => void;
  /**
   * Called once when an upload with target `app` created the app. The page
   * that opened the dialog must not create a second app from the same form
   * (UI-04): `NewAppPage` moves to the new app when the dialog closes.
   */
  readonly onImported?: (app: { readonly id: string; readonly name: string }) => void;
}

const MIB = 1024 * 1024;

function DropZone({ onPicked, busy }: { readonly onPicked: (selection: Selection) => void; readonly busy: boolean }): ReactNode {
  const { t, number } = useI18n();
  const folder = useRef<HTMLInputElement>(null);
  const archive = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const hintId = useId();
  const onDrop = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault();
    setOver(false);
    void pickedFromDrop(event.dataTransfer).then((files) => { onPicked(selectionOf(files)); });
  };
  return (
    // The drop target is a pointer convenience; the two buttons inside are the keyboard path (WCAG 2.5.7).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      className={`dropzone${over ? " dropzone--over" : ""}`}
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => { setOver(false); }}
      onDrop={onDrop}
      aria-describedby={hintId}
      role="group"
      aria-label={t("upload.title")}
    >
      <Icon name="upload" size={28} />
      <p id={hintId} className="dropzone__hint">{t("upload.dropHint")}</p>
      <div className="btn-row dropzone__buttons">
        <Button icon="folder" disabled={busy} onClick={() => folder.current?.click()}>
          {t("upload.chooseFolder")}
        </Button>
        <Button icon="file-code" disabled={busy} onClick={() => archive.current?.click()}>
          {t("upload.chooseZip")}
        </Button>
      </div>
      <p className="meta">{t("upload.limits", { zip: number(IMPORT_LIMITS.archiveBytes / MIB), total: number(IMPORT_LIMITS.expandedBytes / MIB), files: number(IMPORT_LIMITS.entries) })}</p>
      {/* Hidden native pickers; the visible buttons above open them. */}
      <input
        ref={folder}
        type="file"
        className={classes.srOnly}
        tabIndex={-1}
        aria-hidden="true"
        multiple
        {...{ webkitdirectory: "", directory: "" }}
        onChange={(event) => {
          onPicked(selectionOf(pickedFromList(event.target.files)));
          event.target.value = "";
        }}
      />
      <input
        ref={archive}
        type="file"
        className={classes.srOnly}
        tabIndex={-1}
        aria-hidden="true"
        accept=".zip,.html,.htm,application/zip,text/html"
        onChange={(event) => {
          onPicked(selectionOf(pickedFromList(event.target.files)));
          event.target.value = "";
        }}
      />
    </div>
  );
}

function Summary({ result, fixed }: { readonly result: ImportResult; readonly fixed: boolean }): ReactNode {
  const { t } = useI18n();
  // Counts of what the list shows, so the traffic light and the list agree;
  // `blocked` stays the server's verdict.
  const counts = presentedCounts(presentedFindings(result.report.findings));
  return (
    <div className="stack-sm">
      {/* After "Fix selected" the counts belong to the fix commit, not to the import (UI-03). */}
      <p>{t(fixed ? "upload.summaryFixed" : "upload.summary", { added: result.files_added, replaced: result.files_replaced, removed: result.files_removed })}</p>
      <Ampel counts={counts} blocked={result.report.blocked} />
      {result.manifest_generated ? (
        <Alert tone="info">
          <p>{t("upload.manifestGenerated")}</p>
        </Alert>
      ) : null}
    </div>
  );
}

/** "Fix with your chat assistant": one instruction for every open finding, then back to the upload. */
function AssistantPanel({ result, onReupload }: { readonly result: ImportResult; readonly onReupload: () => void }): ReactNode {
  const { t } = useI18n();
  const open = actionable(presentedFindings(result.report.findings));
  if (open.length === 0) return null;
  const headingId = `assistant-${result.import_id}`;
  return (
    <section className="assistant-panel stack-sm" aria-labelledby={headingId}>
      <h3 id={headingId} className="assistant-panel__title">{t("upload.assistant.title")}</h3>
      <p>{t("upload.assistant.intro")}</p>
      <div className="btn-row">
        <CopyInstruction findings={open} label={t("upload.assistant.copyAll", { count: open.length })} variant="primary" />
        <Button size="sm" icon="upload" onClick={onReupload}>
          {t("upload.reupload")}
        </Button>
      </div>
    </section>
  );
}

export function UploadDialog({ open, target, onClose, onOpenBuilder, onImported }: UploadDialogProps): ReactNode {
  const tr = useI18n();
  const { t, number } = tr;
  const api = useApi();
  const client = useQueryClient();
  const [selection, setSelection] = useState<Selection | null>(null);
  const [mode, setMode] = useState<"replace" | "merge">("replace");
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [status, setStatus] = useState("");
  // Set once the first upload created the app: later uploads and every fix go
  // into its draft. Only `POST /apps:import` answers with `app`; the answers of
  // apply-fixes and of draft imports do not, so the id must not be derived from
  // the latest result (UI-03).
  const [createdApp, setCreatedApp] = useState<{ readonly id: string; readonly name: string } | null>(null);
  const appId = target.kind === "draft" ? target.appId : (createdApp?.id ?? null);
  // Whether the result on screen comes from "Fix selected" rather than an upload.
  const [fixed, setFixed] = useState(false);
  // Uploading again after "Upload corrected files": the dialog now targets a draft.
  const [again, setAgain] = useState(false);
  const intoDraft = target.kind === "draft" || again;

  const upload = useMutation({
    mutationFn: async () => {
      if (!selection?.ok) throw new Error("no selection");
      const fields = { mode, ...(message.trim() === "" ? {} : { message: message.trim() }) };
      if (target.kind === "draft") return api.importDraft(target.appId, target.draftId, fields, selection.payload);
      if (createdApp !== null) return api.importDraft(createdApp.id, (await api.draft(createdApp.id)).id, fields, selection.payload);
      return api.importApp(target.fields, selection.payload);
    },
    onSuccess: async (next) => {
      setResult(next);
      setFixed(false);
      setChosen(new Set());
      if (next.app !== undefined && createdApp === null) {
        const created = { id: next.app.id, name: next.app.name };
        setCreatedApp(created);
        onImported?.(created);
      }
      setStatus(t("upload.checked", { count: presentedFindings(next.report.findings).length }));
      await invalidate(client, target.kind === "app" ? "importApp" : "importDraft");
    },
  });
  const fix = useMutation({
    mutationFn: async () => {
      if (result === null || appId === null) throw new Error("no import");
      const draftId = target.kind === "draft" ? target.draftId : (await api.draft(appId)).id;
      return api.applyImportFixes(appId, draftId, result.import_id, [...chosen]);
    },
    onMutate: () => { setStatus(t("upload.rechecking")); },
    onSuccess: async (next) => {
      setResult(next);
      setFixed(true);
      setChosen(new Set());
      setStatus(t("upload.rechecked", { count: presentedFindings(next.report.findings).length }));
      await invalidate(client, "applyImportFixes");
    },
    onError: () => { setStatus(""); },
  });

  const close = (): void => {
    setSelection(null);
    setResult(null);
    setFixed(false);
    setChosen(new Set());
    setStatus("");
    setCreatedApp(null);
    setAgain(false);
    setMode("replace");
    setMessage("");
    upload.reset();
    fix.reset();
    onClose();
  };

  /** Back to the drop zone, aimed at the same draft; "replace" because the assistant returns the whole app. */
  const reupload = (): void => {
    setAgain(true);
    setResult(null);
    setFixed(false);
    setSelection(null);
    setChosen(new Set());
    setMode("replace");
    setStatus("");
    upload.reset();
    fix.reset();
  };

  const autoCount = result?.fixes.filter((f) => f.kind === "auto").length ?? 0;
  const footer = result === null ? (
    <Button variant="primary" icon="upload" busy={upload.isPending} disabled={selection?.ok !== true} onClick={() => { upload.mutate(); }}>
      {t("upload.start")}
    </Button>
  ) : (
    <>
      {autoCount > 0 ? (
        <Button icon="wrench" busy={fix.isPending} disabled={chosen.size === 0} onClick={() => { fix.mutate(); }}>
          {t("upload.applySelected", { count: chosen.size })}
        </Button>
      ) : null}
      {onOpenBuilder !== undefined && appId !== null ? (
        <Button variant="primary" icon="hammer" onClick={() => { const id = appId; close(); onOpenBuilder(id); }}>
          {t("upload.openBuilder")}
        </Button>
      ) : null}
    </>
  );

  return (
    <Dialog open={open} title={intoDraft ? t("upload.titleDraft") : t("upload.title")} description={t("upload.intro")} onClose={close} size="lg" footer={footer} dismissible={!upload.isPending && !fix.isPending}>
      <div className="stack">
        {result === null ? (
          <>
            <DropZone onPicked={setSelection} busy={upload.isPending} />
            {selection === null ? null : selection.ok ? (
              <p className="upload__chosen" aria-live="polite">
                <Icon name="file-text" /> {t("upload.chosen", { label: selection.label, count: selection.count, size: number(Math.max(1, Math.round(selection.bytes / 1024))) })}
              </p>
            ) : (
              <Alert tone="danger" live="assertive">
                <p>{t(`upload.problem.${selection.problem}`)}</p>
              </Alert>
            )}
            {intoDraft ? (
              <>
                <RadioGroup
                  label={t("upload.mode")}
                  value={mode}
                  onChange={(v) => { setMode(v === "merge" ? "merge" : "replace"); }}
                  options={[
                    { value: "replace", label: t("upload.modeReplace"), description: t("upload.modeReplaceHint") },
                    { value: "merge", label: t("upload.modeMerge"), description: t("upload.modeMergeHint") },
                  ]}
                />
                <TextField label={t("upload.message")} value={message} onChange={setMessage} maxLength={500} />
              </>
            ) : null}
            <p className="meta">{t("upload.notPublished")}</p>
            {upload.isError ? (
              <Alert tone="danger" live="assertive">
                <p>{describeError(tr, upload.error).text}</p>
              </Alert>
            ) : null}
          </>
        ) : (
          <>
            <Summary result={result} fixed={fixed} />
            {createdApp !== null && target.kind === "app" && onImported !== undefined ? (
              <p className="meta">{t("upload.createdNote", { name: createdApp.name })}</p>
            ) : null}
            <InstructionProvider findings={result.report.findings} fixes={result.fixes}>
              <AssistantPanel result={result} onReupload={reupload} />
              <FixList
                report={result.report}
                fixes={result.fixes}
                selected={chosen}
                disabled={fix.isPending}
                onToggle={(id, on) => {
                  setChosen((prev) => {
                    const next = new Set(prev);
                    if (on) next.add(id);
                    else next.delete(id);
                    return next;
                  });
                }}
              />
            </InstructionProvider>
            {fix.isError ? (
              <Alert tone="danger" live="assertive">
                <p>{describeError(tr, fix.error).text}</p>
              </Alert>
            ) : null}
          </>
        )}
        <p className={classes.srOnly} role="status" aria-live="polite">
          {status}
        </p>
      </div>
    </Dialog>
  );
}
