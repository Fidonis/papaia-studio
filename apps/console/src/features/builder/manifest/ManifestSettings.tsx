/**
 * The builder's "Settings" view: every setting of `papaia-studio.yaml` as a
 * form, so an author never has to write YAML.
 *
 * The YAML text stays the single source of truth. The form reads the parsed
 * document and writes each change back as a node-level edit
 * (`yamlDoc.ts`), so comments, order and formatting survive and the code
 * view ("Advanced: edit as file") shows exactly the same unsaved text. The
 * builder holds that text for both views.
 *
 * Feedback comes from two places and is shown next to the fields:
 *
 * - instant client checks against the manifest's JSON Schema (`schema.ts`);
 * - the server's check pipeline for the last saved state (findings located
 *   by line are mapped back to the field at that line).
 *
 * The server stays authoritative: saving runs the full checks again.
 */
import { type ReactNode, useId, useMemo, useState } from "react";

import { ApiError } from "../../../api/http";
import { useRead } from "../../../api/queries";
import type { CheckFinding, PublishPreview } from "../../../api/types";
import { approvalSentence } from "../../../components/Approval";
import { Button } from "../../../components/Button";
import { DiffView } from "../../../components/DiffView";
import { Alert, ErrorState, LoadingBlock } from "../../../components/Feedback";
import { TextField } from "../../../components/Form";
import { TierBadge } from "../../../components/Governance";
import { type Translator, useI18n } from "../../../i18n";
import { refusalOf } from "../shareText";
import { GovNote } from "./controls";
import { type FormContext, isRecord, items, MANIFEST_PATH, ManifestFormContext, pathKey, permissions, strings } from "./model";
import { AssistantSection } from "./AssistantSection";
import { HomeScreenSection } from "./HomeScreenSection";
import { PermissionsSection } from "./PermissionsSection";
import { type SchemaIssue, validateManifest } from "./schema";
import { AdvancedSection, LlmSection, classRank, GeneralSection, MediaSection, OfflineSection, RetentionSection, tableClass, VisibilitySection } from "./sections";
import { StorageSection } from "./StorageSection";
import { changedLines, lineDiff } from "./lineDiff";
import { editManifest, manifestData, openManifest, type Path, pathAtLine } from "./yamlDoc";
import "./manifest.css";

export interface ManifestSettingsProps {
  /** With it, table rights also offer the directory groups the author is not in. */
  readonly appId?: string;
  /** Current (possibly unsaved) manifest text; `undefined` when the draft has no manifest. */
  readonly text: string | undefined;
  /** The saved text, to show what changed. */
  readonly saved: string | undefined;
  readonly onChange: (text: string) => void;
  readonly onSave: (note: string) => void;
  readonly onDiscard: () => void;
  readonly saving: boolean;
  readonly saveError: unknown;
  /** Paths of the draft's files (prompt, entry and test-table pickers). */
  readonly files: readonly string[];
  /** Server check result of the saved draft head. */
  readonly preview: PublishPreview | undefined;
  readonly onEditAsFile: (line: number | null) => void;
  /**
   * Only these sections (the simple builder shows metadata, visibility and
   * retention; its permissions and storage are derived from the screens).
   */
  readonly sections?: readonly SectionId[];
  /**
   * Embedded in a workspace that saves on its own: no save bar, no "edit as
   * file" and no server status (the workspace shows its own).
   */
  readonly embedded?: boolean;
}

export type SectionId = "general" | "visibility" | "data" | "llm" | "storage" | "media" | "offline" | "assistant" | "homeScreen" | "retention" | "advanced";

interface Located {
  readonly path: Path | undefined;
  readonly message: string;
  readonly server: boolean;
}

const SECTION_OF: readonly (readonly [Path, string])[] = [
  [["metadata", "retention_days"], "retention"],
  [["metadata"], "general"],
  [["spec", "visibility"], "visibility"],
  [["spec", "permissions"], "data"],
  [["spec", "store"], "storage"],
  [["spec", "offline"], "offline"],
  [["spec", "assistant"], "assistant"],
  [["spec", "llm"], "llm"],
  [["spec", "home_screen"], "homeScreen"],
  [["spec"], "advanced"],
];

function sectionOf(path: Path | undefined): string {
  if (path === undefined) return "general";
  return SECTION_OF.find(([prefix]) => prefix.every((p, i) => path[i] === p))?.[1] ?? "general";
}

/** Moves focus to the field of `path` (or its closest marked parent). */
function focusPath(root: HTMLElement | null, path: Path | undefined): void {
  if (root === null || path === undefined) return;
  for (let end = path.length; end > 0; end -= 1) {
    const holder = root.querySelector<HTMLElement>(`[data-manifest-path="${CSS.escape(pathKey(path.slice(0, end)))}"]`);
    if (holder === null) continue;
    const target = holder.querySelector<HTMLElement>("input:not([type=hidden]), select, textarea, button") ?? holder;
    // jsdom (tests) has no scrollIntoView.
    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
    target.scrollIntoView?.({ block: "center" });
    target.focus();
    return;
  }
}

/**
 * Fields that findings about a missing value point at: a missing field has no
 * line, so without this the hint would lead into the file instead of to the
 * field that fills it (SK-8).
 */
const MISSING_FIELD: Readonly<Record<string, Path>> = {
  "manifest.retention_missing": ["metadata", "retention_days"],
  "manifest.purpose_missing": ["metadata", "purpose"],
};

/** Server findings about the manifest, located at the field of their line (or the field a missing value belongs in). */
export function locateFindings(findings: readonly CheckFinding[], text: string | undefined, message: (f: CheckFinding) => string): Located[] {
  const manifest = text === undefined ? undefined : openManifest(text);
  return findings
    .filter((f) => f.file === MANIFEST_PATH)
    .map((f) => {
      let path = f.line !== null && manifest?.problems.length === 0 ? pathAtLine(manifest, f.line) : undefined;
      // "- kind: tool" is the first line of a permission; the finding is about the permission.
      if (path?.[path.length - 1] === "kind") path = path.slice(0, -1);
      return { path: path ?? MISSING_FIELD[f.code], message: message(f), server: true };
    });
}

/** Identical messages in the same section once, with how often they occur. */
export function groupIssues(located: readonly Located[]): { entry: Located; count: number }[] {
  const groups = new Map<string, { entry: Located; count: number }>();
  for (const entry of located) {
    const key = `${sectionOf(entry.path)}\u0000${entry.message}`;
    const group = groups.get(key);
    if (group === undefined) groups.set(key, { entry, count: 1 });
    else group.count += 1;
  }
  return [...groups.values()];
}

/**
 * A specific text for a save the server refused as malformed (422
 * `validation_failed`), or `undefined` for every other failure (those keep
 * the shared error panel with its support code and step-up link).
 */
export function saveValidationText(tr: Translator, error: unknown): string | undefined {
  if (!(error instanceof ApiError) || error.status !== 422 || error.problem.code !== "validation_failed") return undefined;
  return (error.problem.invalid_fields ?? []).includes("note") ? tr.t("manifestForm.save.noteInvalid") : tr.t("manifestForm.save.invalid");
}

export function ManifestSettings({ appId, text, saved, onChange, onSave, onDiscard, saving, saveError, files, preview, onEditAsFile, sections, embedded = false }: ManifestSettingsProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const id = useId();
  const [note, setNote] = useState("");
  const [root, setRoot] = useState<HTMLElement | null>(null);
  const options = useRead("manifestOptions", []);
  const directory = useRead("shareOptions", [appId ?? ""], { enabled: appId !== undefined && (sections === undefined || sections.includes("storage")) });

  const manifest = useMemo(() => (text === undefined ? undefined : openManifest(text)), [text]);
  const data = useMemo(() => (manifest === undefined ? undefined : manifestData(manifest)), [manifest]);
  const clientIssues: readonly SchemaIssue[] = useMemo(() => (data === undefined ? [] : validateManifest(data)), [data]);
  // Only real problems: info findings ("changed since the last version") are
  // no task for the author and stay in the share dialog's details.
  const serverIssues = useMemo(
    () =>
      locateFindings(
        (preview?.check_report.findings ?? []).filter((f) => f.severity !== "info"),
        saved,
        (f) => t("manifestForm.serverFinding", { message: tr.core(f.message_key) }),
      ),
    [preview, saved, t, tr],
  );

  const refusal = preview === undefined ? undefined : refusalOf(tr, preview);
  const dirty = text !== undefined && saved !== undefined && text !== saved;
  const shows = (section: string): boolean => sections === undefined || (sections as readonly string[]).includes(section);
  const located: Located[] = [
    ...clientIssues.map((i) => ({ path: i.path, message: tr.label("manifestForm.issue", i.code, i.params), server: false })),
    ...(dirty ? [] : serverIssues),
  ].filter((entry) => shows(sectionOf(entry.path)));
  const grouped = groupIssues(located);
  const byPath = new Map<string, string>();
  for (const entry of located) {
    if (entry.path === undefined) continue;
    const key = pathKey(entry.path);
    if (!byPath.has(key)) byPath.set(key, entry.message);
  }

  if (text === undefined) {
    return (
      <Alert tone="info">
        <p>{t("manifestForm.missing")}</p>
      </Alert>
    );
  }
  if (manifest === undefined || manifest.problems.length > 0 || !isRecord(data)) {
    const line = manifest?.problems[0]?.line ?? null;
    return (
      <Alert
        tone="danger"
        actions={
          <Button size="sm" icon="file-code" onClick={() => { onEditAsFile(line); }}>
            {t("manifestForm.editAsFile")}
          </Button>
        }
      >
        <p>{line === null ? t("manifestForm.syntaxErrorNoLine") : t("manifestForm.syntaxError", { line })}</p>
      </Alert>
    );
  }

  const context: FormContext = {
    data,
    edit: (mutate) => {
      const result = editManifest(text, mutate);
      if (result !== undefined && result.text !== text) onChange(result.text);
    },
    issue: (path) => byPath.get(pathKey(path)),
    options: options.data,
    otherGroups: (directory.data?.groups ?? []).filter((group) => !group.mine).map((group) => ({ id: group.path, label: group.label[tr.locale] })),
    files,
    readOnly: saving,
    plain: embedded,
  };

  // Highest class the app touches, as far as the form can tell (store tables plus catalog classes).
  const catalogClasses = [
    ...permissions(data, ["view"]).map((p) => options.data?.views.find((v) => v.name === p.value["view"])?.data_class),
    ...permissions(data, ["tool"]).flatMap((p) => {
      const connector = options.data?.connectors.find((c) => c.name === p.value["connector"]);
      return strings(p.value, ["tools"]).map((name) => connector?.tools.find((tool) => tool.name === name)?.data_class);
    }),
  ];
  const appClassRank = Math.max(0, ...items(data, ["spec", "store", "tables"]).map(tableClass), ...catalogClasses.filter((c) => c !== undefined).map(classRank));
  const changed = dirty ? changedLines(saved, text) : 0;
  const saveInvalid = saveValidationText(tr, saveError);

  return (
    <ManifestFormContext.Provider value={context}>
      <div className="manifest-form" ref={setRoot}>
        <div className="manifest-form__head">
          <div>
            <h2 className="manifest-form__title" id={`${id}-title`}>
              {t("manifestForm.title")}
            </h2>
            <p className="meta">{embedded ? t("manifestForm.introPlain") : t("manifestForm.intro")}</p>
          </div>
          {embedded ? null : (
            <Button size="sm" icon="file-code" onClick={() => { onEditAsFile(null); }}>
              {t("manifestForm.editAsFile")}
            </Button>
          )}
        </div>

        {options.isPending ? <LoadingBlock lines={1} label={t("manifestForm.loadingOptions")} /> : null}
        {options.isError ? (
          <Alert tone="warning">
            <p>{t("manifestForm.optionsUnavailable")}</p>
          </Alert>
        ) : null}
        {manifest.reformats ? (
          <Alert tone="warning">
            <p>{t("manifestForm.reformats")}</p>
          </Alert>
        ) : null}

        {preview === undefined || embedded ? null : (
          <section className="manifest-status" aria-labelledby={`${id}-status`}>
            <h3 id={`${id}-status`} className="manifest-status__title">
              {t("manifestForm.serverChecksTitle")}
            </h3>
            <p>
              <TierBadge tier={preview.tier} />{" "}
              {preview.approval == null ? null : approvalSentence(tr, preview.approval)}
            </p>
            {preview.works_council !== "not_required" ? (
              <GovNote tone="warning">
                {t("submit.worksCouncilTitle")}: {tr.label("submit.worksCouncil", preview.works_council)}
              </GovNote>
            ) : null}
            {preview.triggers.length > 0 ? (
              <p className="meta">
                {t("submit.triggers")}: {tr.list(preview.triggers.map((trigger) => tr.label("submit.trigger", trigger)))}
              </p>
            ) : null}
            {refusal === undefined ? null : <GovNote tone="warning">{refusal.action === "deputy" ? t("share.deputyLight") : refusal.text}</GovNote>}
            {dirty ? <p className="meta">{t("manifestForm.serverChecksNote")}</p> : null}
          </section>
        )}

        {located.length > 0 ? (
          <Alert tone={clientIssues.length > 0 ? "danger" : "warning"} live="polite">
            {clientIssues.length > 0 ? <p>{t("manifestForm.clientIssues", { count: clientIssues.length })}</p> : null}
            <ul className="manifest-issues">
              {grouped.map(({ entry, count }, i) => (
                <li key={`${entry.path === undefined ? "-" : pathKey(entry.path)}-${String(i)}`}>
                  <button
                    type="button"
                    className="btn btn--link btn--sm"
                    onClick={() => {
                      if (entry.path === undefined) onEditAsFile(null);
                      else focusPath(root, entry.path);
                    }}
                  >
                    {tr.label("manifestForm.section", sectionOf(entry.path))}
                  </button>
                  {": "}
                  {entry.message}
                  {count > 1 ? <span className="meta"> {t("manifestForm.repeated", { count })}</span> : null}
                  {entry.path === undefined || embedded ? null : <code className="manifest-issues__path"> {pathKey(entry.path)}</code>}
                </li>
              ))}
            </ul>
          </Alert>
        ) : null}

        {shows("general") ? <GeneralSection /> : null}
        {shows("visibility") ? <VisibilitySection /> : null}
        {shows("data") ? <PermissionsSection /> : null}
        {shows("llm") ? <LlmSection /> : null}
        {shows("storage") ? <StorageSection /> : null}
        {shows("media") ? <MediaSection /> : null}
        {shows("offline") ? <OfflineSection /> : null}
        {shows("assistant") ? <AssistantSection simple={sections !== undefined} /> : null}
        {shows("homeScreen") ? <HomeScreenSection /> : null}
        {shows("retention") ? <RetentionSection appClassRank={appClassRank} /> : null}
        {shows("advanced") ? <AdvancedSection /> : null}

        {dirty && !embedded ? (
          <form
            className="manifest-save"
            aria-label={t("manifestForm.unsaved")}
            onSubmit={(e) => {
              e.preventDefault();
              // The note is the change's line in the audit trail. Authors who
              // leave it empty get a plain default in their language instead
              // of a refused save.
              const written = note.trim();
              onSave(written === "" ? t("manifestForm.save.defaultNote") : written);
              setNote("");
            }}
          >
            <p className="manifest-save__title">{t("manifestForm.unsaved")}</p>
            <details>
              <summary>{t("manifestForm.pendingDiff", { count: changed })}</summary>
              <DiffView files={[lineDiff(MANIFEST_PATH, saved, text)]} />
            </details>
            <div className="manifest-row manifest-row--end">
              <TextField label={t("manifestForm.save.note")} hint={t("manifestForm.save.noteHint")} value={note} onChange={setNote} maxLength={500} />
              <Button type="submit" variant="primary" icon="check" busy={saving}>
                {t("manifestForm.save.save")}
              </Button>
              <Button variant="ghost" disabled={saving} onClick={onDiscard}>
                {t("manifestForm.save.discard")}
              </Button>
            </div>
            {saveError === null || saveError === undefined ? null : saveInvalid === undefined ? (
              <ErrorState error={saveError} triggered />
            ) : (
              <Alert tone="danger" title={t("manifestForm.save.errorTitle")} live="assertive">
                <p>{saveInvalid}</p>
              </Alert>
            )}
          </form>
        ) : null}
      </div>
    </ManifestFormContext.Provider>
  );
}
