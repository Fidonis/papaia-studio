/**
 * Simple workspace for block apps (drafts with `app.screens.json`, ADR-0058).
 *
 * Left: block palette, outline and the assistant. Centre: the live canvas
 * (the block runtime on sample data, with device sizes). Right: inspector
 * for the selected block, the app's data and its settings. The header shows
 * the save state, undo and redo, one traffic light instead of check tabs,
 * "Share" (the existing publish flow) and the switch to the code view of the
 * same draft. No commit ids, no YAML, no check codes.
 */
import { type Column as RuntimeColumn, unfilledTables, validateScreens } from "@papaia-studio/blocks";
import { classes } from "@papaia/kit";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { useApi } from "../../../api/context";
import { useRead, useWrite } from "../../../api/queries";
import type { Draft } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Alert, ErrorState, LoadingBlock } from "../../../components/Feedback";
import { TextArea } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { builderPath } from "../../myapps/MyAppsPage";
import { ManifestSettings } from "../manifest/ManifestSettings";
import { PhoneButton } from "../manifest/PhoneButton";
import { MANIFEST_PATH } from "../manifest/model";
import { useProcesses } from "../processes/api";
import { readMetadata, readReach } from "../manifestEdit";
import { resumedSubmit } from "../submitResume";
import { PublishDialog } from "../PublishDialog";
import { type PlainLabels, saveRefusalOf } from "../shareText";
import { Canvas, type Device } from "./Canvas";
import { EditorContext, type Editor, useBlockName, useEditor } from "./context";
import { isStartNotice, summaryText, type StartNotice, templateName } from "./create";
import { HandoverBanner, useHandoverOrigin } from "../../handover/DataOrigin";
import { DataPanel } from "./DataPanel";
import { LeaveGuard } from "./LeaveGuard";
import { BlockInspector, ScreenInspector } from "./Inspector";
import { catalogFields, findBlock, findTable, fromRuntime, removeBlock, SCREENS_PATH, type Screens, sources, toolFields, toRuntime, unknownFields } from "./model";
import { undeclaredPersonal } from "./infer";
import { AppKind, DisplayPanel, VoicePanel } from "./ModePanels";
import { Outline, Palette } from "./Outline";
import { useProcessWarnings } from "./ProcessInspectors";
import { type Problem, screenProblems } from "./problems";
import { useWaitingText } from "../../myapps/ReleaseProgress";
import { ProblemList, useProblemText } from "./ProblemList";
import { fieldId } from "./RequiredText";
import { TrafficLight } from "./TrafficLight";
import { type BlockDraft, type SaveState, useBlockDraft } from "./useBlockDraft";
import "../builder.css";
import "./simple.css";

/** How long a block just added stays marked as new. */
const FRESH_MS = 4000;

/** Path of the code view of the same draft. */
export function codePath(appId: string, file?: string): string {
  return `/build/${encodeURIComponent(appId)}?mode=code${file === undefined ? "" : `&file=${encodeURIComponent(file)}`}`;
}

function SaveStatus({ draft }: { readonly draft: BlockDraft }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const refused = draft.saveState === "error" && saveRefusalOf(tr, draft.saveError) !== undefined;
  const labels: Readonly<Record<SaveState, string>> = {
    saved: t("simple.save.saved"),
    pending: t("simple.save.pending"),
    saving: t("simple.save.saving"),
    error: refused ? t("simple.save.refused") : t("simple.save.error"),
    conflict: t("simple.save.conflict"),
    invalid: t("simple.save.invalid"),
  };
  return (
    <span className={`simple-save simple-save--${draft.saveState}`} role="status">
      {labels[draft.saveState]}
      {draft.saveState === "error" && !refused ? (
        <Button size="sm" variant="link" onClick={draft.retry}>
          {t("simple.save.retry")}
        </Button>
      ) : null}
    </span>
  );
}

/**
 * A failed save, said where the person works (assertive, once): what was
 * refused, where to fix it, and a way to take back only the latest step.
 */
function SaveFailure({ draft }: { readonly draft: BlockDraft }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  if (draft.saveState !== "error") return null;
  const refusal = saveRefusalOf(tr, draft.saveError);
  const last = draft.past[draft.past.length - 1];
  return (
    <Alert
      tone="danger"
      live="assertive"
      actions={
        <>
          {refusal?.action === "qualification" ? <Link to="/qualification">{t("simple.save.toQualification")}</Link> : null}
          {refusal !== undefined && last !== undefined ? (
            <Button size="sm" onClick={draft.dropLast}>
              {t("simple.save.dropLast", { step: last.label })}
            </Button>
          ) : null}
          <Button size="sm" variant="ghost" onClick={draft.retry}>
            {t("simple.save.retry")}
          </Button>
        </>
      }
    >
      <p>{refusal === undefined ? t("simple.save.errorText") : refusal.text}</p>
      <p>{t("simple.save.keptText")}</p>
    </Alert>
  );
}

function StartNoticeAlert({ notice, onDismiss }: { readonly notice: StartNotice; readonly onDismiss: () => void }): ReactNode {
  const { t, locale } = useI18n();
  const kind = notice.kind === undefined || notice.kind === "lab" || notice.kind === "orders" || notice.kind === "notes" || notice.kind === "acceptance" || notice.kind === "help" ? "" : t(notice.kind === "request" ? "simple.start.kinds.request.name" : `simple.start.kinds.${notice.kind}.title`);
  let text: string;
  if (notice.source === "assistant") text = notice.summary ?? t("simple.notice.assistant");
  else if (notice.source === "starter") text = t("simple.notice.starter", { kind });
  else if (notice.source === "template") text = t("simple.notice.template", { name: templateName(notice.kind === undefined || notice.kind === "request" ? "form" : notice.kind, locale) });
  else if (notice.source === "guided") text = t("simple.notice.guided", { kind });
  else if (notice.reason === "invalid") text = t("simple.notice.invalid", { kind });
  else text = notice.matched === true ? t("simple.notice.fallback", { kind }) : t("simple.notice.fallbackNoMatch", { kind });
  return (
    <Alert
      tone={notice.source === "fallback" ? "warning" : "info"}
      live="polite"
      actions={
        <Button size="sm" variant="ghost" onClick={onDismiss}>
          {t("common.dismiss")}
        </Button>
      }
    >
      {/* "Starts as a display" would not be true for an app that got an entry page instead. */}
      {notice.source === "starter" && notice.entryPage === true ? null : <p>{text}</p>}
      {notice.entryPage === true ? <p>{t("simple.notice.entryPage")}</p> : null}
      {notice.unknownFields === true ? <p>{t("simple.notice.unknownFields")}</p> : null}
      {notice.governance === undefined ? null : <p>{notice.governance}</p>}
    </Alert>
  );
}

function AssistantBox({ disabled }: { readonly disabled: boolean }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const { screens, change } = useEditor();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "info" | "warning"; text: string } | undefined>();
  return (
    <section className="simple-pane" aria-labelledby="simple-assistant-title" data-tour="simple-assistant">
      <h2 id="simple-assistant-title" className="simple-pane__title">
        {t("simple.assistant.title")}
      </h2>
      <form
        className="stack-sm"
        onSubmit={(e) => {
          e.preventDefault();
          const description = text.trim();
          if (description === "" || busy) return;
          setBusy(true);
          setMessage(undefined);
          api
            .builderScreens({ description, current: toRuntime(screens) }, AbortSignal.timeout(45_000))
            .then((answer) => {
              const checked = validateScreens(answer.screens);
              if (!checked.ok) {
                setMessage({ tone: "warning", text: t("simple.assistant.invalid") });
                return;
              }
              change(t("simple.history.assistant", { summary: answer.summary.slice(0, 80) }), () => fromRuntime(checked.value));
              setText("");
              setMessage({ tone: "info", text: summaryText(answer) });
            })
            .catch(() => {
              setMessage({ tone: "warning", text: t("simple.assistant.unavailable") });
            })
            .finally(() => {
              setBusy(false);
            });
        }}
      >
        <TextArea label={t("simple.assistant.label")} hint={t("simple.assistant.hint")} value={text} onChange={setText} rows={3} maxLength={1000} disabled={disabled} />
        <Button type="submit" size="sm" variant="secondary" icon="pencil" busy={busy} disabled={disabled || text.trim() === ""}>
          {t("simple.assistant.submit")}
        </Button>
        {message === undefined ? null : (
          <Alert tone={message.tone} live="polite">
            <p>{message.text}</p>
          </Alert>
        )}
      </form>
    </section>
  );
}

/** A saved commit as the history shows it. */
export interface SavedStep {
  readonly sha: string;
  readonly at: string;
  /** Plain label; `undefined` for the app's creation (translated by the list). */
  readonly label: string | undefined;
}

/** Commit messages the platform writes itself (not step labels). */
const CREATED = "Create app";
const STARTED = "Start draft ";

/**
 * Saved steps up to the state the editor opened with (newest first): the
 * commit the editor started from and the ones before it. Steps of this
 * session are in the undo history already; after a reload they show here.
 */
export function savedSteps(items: readonly { readonly sha: string; readonly message: string; readonly created_at: string }[], openedAt: string, max = 15): SavedStep[] {
  const from = items.findIndex((c) => c.sha === openedAt);
  if (from < 0) return [];
  return items
    .slice(from)
    .filter((c) => !c.message.startsWith(STARTED))
    .slice(0, max)
    .map((c) => ({ sha: c.sha, at: c.created_at, label: c.message === CREATED ? undefined : c.message }));
}

function HistoryList({ draft, appId, openedAt }: { readonly draft: BlockDraft; readonly appId: string; readonly openedAt: string }): ReactNode {
  const { t, relativeTime } = useI18n();
  const commits = useRead("commits", [appId, undefined, "desc"]);
  const saved = savedSteps(commits.data?.items ?? [], openedAt);
  const steps = [...draft.past.map((s, index) => ({ ...s, index }))].reverse().slice(0, 15);
  return (
    <details className="simple-pane simple-history">
      <summary>{t("simple.history.title", { count: draft.past.length + saved.length })}</summary>
      {steps.length === 0 && saved.length === 0 ? <p className="meta">{t("simple.history.empty")}</p> : null}
      {steps.length === 0 ? null : (
        <ol className="simple-history__list" aria-label={t("simple.history.session")}>
          {steps.map((step) => (
            <li key={`${String(step.index)}-${String(step.at)}`}>
              <span className="simple-history__label">{step.label}</span>
              <span className="meta">{relativeTime(new Date(step.at))}</span>
              <Button
                size="sm"
                variant="link"
                aria-label={t("simple.history.restoreBefore", { step: step.label })}
                onClick={() => {
                  draft.restore(step.index, t("simple.history.restored", { step: step.label }));
                }}
              >
                {t("simple.history.restore")}
              </Button>
            </li>
          ))}
        </ol>
      )}
      {saved.length === 0 ? null : (
        <>
          <h3 className="simple-history__heading">{t("simple.history.saved")}</h3>
          <ol className="simple-history__list" aria-label={t("simple.history.saved")}>
            {saved.map((step) => (
              <li key={step.sha}>
                <span className="simple-history__label">{step.label ?? t("simple.history.created")}</span>
                <span className="meta">{relativeTime(new Date(step.at))}</span>
              </li>
            ))}
          </ol>
          <p className="meta">
            {t("simple.history.savedNote")} <Link to={`/apps/${encodeURIComponent(appId)}/versions`}>{t("simple.history.versions")}</Link>
          </p>
        </>
      )}
    </details>
  );
}

type SideTab = "block" | "data" | "mode" | "settings";

/** Table and field names as the author gave them, for the share dialog's plain sentences. */
function plainLabels(screens: Screens, teams: readonly { readonly name: string; readonly display_name: string }[] = []): PlainLabels {
  const tables: Record<string, string> = {};
  const columns: Record<string, string> = {};
  for (const table of screens.tables ?? []) {
    tables[table.name] = table.label ?? table.name;
    for (const column of table.columns) {
      if (column.label !== undefined) columns[`${table.name}.${column.name}`] = column.label;
    }
  }
  return { tables, columns, teams: Object.fromEntries(teams.map((team) => [team.name, team.display_name])) };
}

/** The reach a submitted release asks for (its capability diff), else `fallback`. */
export function submittedReach(diff: readonly Readonly<Record<string, unknown>>[], fallback: string): string {
  const change = diff.find((c) => c["kind"] === "visibility" && c["subject"] === "reach");
  return typeof change?.["after"] === "string" ? change["after"] : fallback;
}

function SimpleEditor({ draft, initial }: { readonly draft: Draft; readonly initial: { screens: Screens; manifest: string } }): ReactNode {
  const { t, label } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  const block = useBlockDraft({ appId: draft.app_id, draftId: draft.id, head: draft.head_commit_id, initial, defaultMessage: t("simple.save.defaultMessage") });
  const { screens } = block.state;
  const [selected, setSelected] = useState<string | undefined>();
  const [screenId, setScreenId] = useState(initial.screens.screens[0]?.id ?? "main");
  const [device, setDevice] = useState<Device>("desktop");
  // Off by default: the sample controls stay out of the tab order (one tab stop for the canvas).
  const [tryOut, setTryOut] = useState(false);
  /** The preview has the whole width; palette and settings step aside. */
  const [wide, setWide] = useState(false);
  const [side, setSide] = useState<SideTab>("block");
  // Back from a fresh sign-in the submit dialog asked for: open it again (submitResume).
  const [publishOpen, setPublishOpen] = useState(() => resumedSubmit(draft.id) !== undefined);
  const [announcement, setAnnouncement] = useState("");
  const [notice, setNotice] = useState<StartNotice | undefined>(() => {
    const state = location.state as { notice?: unknown } | null;
    return isStartNotice(state?.notice) ? state.notice : undefined;
  });
  const checks = useRead("publishPreview", [draft.app_id, draft.id]);
  // No describe assistant on this platform: its box is not offered (M2).
  const assistantOff = useRead("builderStatus", []).data?.available === false;
  const options = useRead("manifestOptions", []);
  // A submission waiting for approval: the light shows it and offers to withdraw it.
  const releases = useRead("releases", [draft.app_id, undefined, "desc"]);
  const withdraw = useWrite("withdrawRelease");
  const waiting = releases.data?.items.find((r) => r.status === "pending_review");
  const waitingText = useWaitingText();

  const currentScreen = screens.screens.find((s) => s.id === screenId) ?? screens.screens[0];
  const selectedExists = selected !== undefined && screens.screens.some((s) => s.blocks.some((b) => b.id === selected));
  const select = useCallback((id: string | undefined) => {
    setSelected(id);
    if (id !== undefined) setSide("block");
  }, []);

  /** Chosen in the outline: the block also comes into view, whole or from its top. */
  const selectAndShow = useCallback(
    (id: string | undefined) => {
      select(id);
      if (id === undefined) return;
      window.setTimeout(() => {
        const element = document.querySelector(`.simple-canvas__app [data-block-id="${CSS.escape(id)}"]`);
        if (element === null || typeof element.scrollIntoView !== "function") return;
        const still = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        element.scrollIntoView({ block: element.getBoundingClientRect().height > window.innerHeight / 2 ? "start" : "nearest", behavior: still ? "auto" : "smooth" });
      }, 50);
    },
    [select],
  );

  // What keeps the state on screen from being saved, each leading to its field (M3).
  const problems = useMemo(() => screenProblems(screens), [screens]);
  // A column that names people is marked personal or declared not personal before submitting (N1).
  const undeclared = useMemo(() => undeclaredPersonal(screens.tables ?? []), [screens]);
  const problemText = useProblemText(screens);
  const goToProblem = useCallback(
    (problem: Problem) => {
      const { target } = problem;
      const ids: string[] = [];
      if (target.kind === "block") {
        setScreenId(target.screenId);
        select(target.blockId);
        if (target.field !== undefined) ids.push(target.index === undefined ? fieldId(target.blockId, target.field) : fieldId(target.blockId, target.field, target.index));
      } else if (target.kind === "screen") {
        setScreenId(target.screenId);
        select(undefined);
        setSide("block");
        ids.push(fieldId("screen", target.screenId, "title"));
      } else if (target.kind === "table") {
        setSide("data");
        if (target.column !== undefined) ids.push(fieldId("table", target.table, "col", target.column, target.field ?? "label"), fieldId("table", target.table, "col", target.column, "label"));
        else ids.push(fieldId("table", target.table, "label"));
      } else if (target.kind === "voice" || target.kind === "display") {
        setSide("mode");
        if (target.kind === "voice" && target.command !== undefined) ids.push(fieldId("voice", target.command, target.field ?? "phrases"), fieldId("voice", target.command, "phrases"));
      } else {
        setSide("data");
      }
      // After the inspector shows the place: the named field, else the first field marked invalid, else the first field.
      window.setTimeout(() => {
        const pane = document.querySelector<HTMLElement>(".simple-ws__right");
        const field =
          ids.map((id) => document.getElementById(id)).find((el) => el !== null) ??
          pane?.querySelector<HTMLElement>("[aria-invalid='true']") ??
          pane?.querySelector<HTMLElement>("input, select, textarea, button");
        // A voice command is folded away until someone works on it.
        field?.closest("details")?.setAttribute("open", "");
        field?.focus();
      }, 0);
    },
    [select],
  );

  const reach = useMemo(() => readReach(block.state.manifest), [block.state.manifest]);
  const team = useMemo(() => readMetadata(block.state.manifest, "team") ?? "", [block.state.manifest]);
  // The name as the author last wrote it in the settings; the app's record follows with the next release.
  const appName = useMemo(() => {
    const written = readMetadata(block.state.manifest, "name")?.trim() ?? "";
    return written === "" ? draft.app_name : written;
  }, [block.state.manifest, draft.app_name]);
  const teamLabel = options.data?.teams.find((x) => x.name === team)?.display_name ?? team;
  // A block just added: marked as new for a moment, scrolled into view, and a toast to take it back (M5).
  const toast = useToast();
  const [fresh, setFresh] = useState<string | undefined>();
  const latest = useRef(block);
  useEffect(() => {
    latest.current = block;
  });
  const freshTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(
    () => () => {
      if (freshTimer.current !== undefined) clearTimeout(freshTimer.current);
    },
    [],
  );
  const blockName = useBlockName();
  const added = useCallback(
    (id: string, step: string) => {
      setFresh(id);
      if (freshTimer.current !== undefined) clearTimeout(freshTimer.current);
      freshTimer.current = setTimeout(() => {
        setFresh(undefined);
      }, FRESH_MS);
      // After the new state has rendered: its name, the block in view, and the toast.
      window.setTimeout(() => {
        const found = findBlock(latest.current.state.screens, id);
        if (found === undefined) return;
        const name = blockName(found.block);
        const element = document.querySelector(`.simple-canvas__app [data-block-id="${CSS.escape(id)}"]`);
        if (element !== null && typeof element.scrollIntoView === "function") element.scrollIntoView({ block: "nearest" });
        toast.show(t("simple.palette.addedToast", { name: name }), "success", {
          action: {
            label: t("simple.undo"),
            onClick: () => {
              const draftNow = latest.current;
              if (findBlock(draftNow.state.screens, id) === undefined) return;
              const last = draftNow.past[draftNow.past.length - 1];
              // Still the latest step: undo it (also removes a table it created); else remove only the block.
              if (last?.label === step && findBlock(last.state.screens, id) === undefined) draftNow.undo();
              else draftNow.change(t("simple.history.removed", { name: name }), (s) => removeBlock(s, id), { separate: true });
              setSelected(undefined);
              setAnnouncement(t("simple.undoneAnnounce", { step }));
            },
          },
        });
      }, 0);
    },
    [blockName, t, toast],
  );
  // A draft from papaia Data names its origin and the way back (S-15, STU-16-A2).
  const origin = useHandoverOrigin(draft.app_id, Object.values(sources(screens)).some((s) => s.kind === "data"));
  const processes = useProcesses();
  const processWarnings = useProcessWarnings();
  const viewFields = useMemo(() => catalogFields(options.data), [options.data]);
  const editor: Editor = useMemo(
    () => ({ screens, change: block.change, options: options.data, viewFields, select: selectAndShow, announce: setAnnouncement, reach, added, fresh, processes, appId: draft.app_id }),
    [screens, block.change, options.data, viewFields, selectAndShow, reach, added, fresh, processes, draft.app_id],
  );
  // The preview fills functions with sample rows under the names the catalog gives.
  const sampleFields = useMemo(
    () =>
      Object.fromEntries(
        Object.values(sources(screens)).flatMap((source) =>
          source.kind === "tool" ? [[`${source.connector}/${source.tool}`, toolFields(options.data, source).map((f): RuntimeColumn => ({ name: f.name, type: f.type ?? "text", ...(f.options === undefined ? {} : { options: [...f.options] }) }))] as const] : [],
        ),
      ),
    [screens, options.data],
  );
  // What nothing forbids but leaves the app empty.
  const warnings = useMemo(
    () => [
      ...unfilledTables(toRuntime(screens)).map((name) => t("simple.light.displayEmpty", { table: findTable(screens, name)?.label ?? name })),
      ...unknownFields(screens, viewFields).map((u) => t("simple.light.unknownField", { name: blockName(u.block), field: u.field })),
    ],
    [screens, viewFields, blockName, t],
  );

  // Undo and redo say what they did (screen readers do not see the canvas change).
  const undoStepLabel = block.past[block.past.length - 1]?.label;
  const redoStepLabel = block.future[0]?.label;
  const { undo: undoStep, redo: redoStep } = block;
  const undo = useCallback(() => {
    if (undoStepLabel === undefined) return;
    undoStep();
    setAnnouncement(t("simple.undoneAnnounce", { step: undoStepLabel }));
  }, [undoStep, undoStepLabel, t]);
  const redo = useCallback(() => {
    if (redoStepLabel === undefined) return;
    redoStep();
    setAnnouncement(t("simple.redoneAnnounce", { step: redoStepLabel }));
  }, [redoStep, redoStepLabel, t]);

  // Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z (or Ctrl+Y) outside text fields.
  useEffect(() => {
    const onKey = (event: KeyboardEvent): void => {
      const target = event.target as HTMLElement | null;
      if (target !== null && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      if (!(event.ctrlKey || event.metaKey)) return;
      const key = event.key.toLowerCase();
      if (key === "z" && !event.shiftKey) {
        event.preventDefault();
        undo();
      } else if ((key === "z" && event.shiftKey) || key === "y") {
        event.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [undo, redo]);

  // The sticky bar's height, for the inspector's sticky offset and the scroll padding that keeps focus visible (WCAG 2.4.11).
  const barRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const bar = barRef.current;
    const root = document.documentElement;
    if (bar === null || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => {
      root.style.setProperty("--simple-bar-height", `${String(Math.ceil(bar.getBoundingClientRect().height))}px`);
    });
    observer.observe(bar);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--simple-bar-height");
    };
  }, []);

  const toCode = (file?: string): void => {
    block
      .flush()
      .catch(() => undefined)
      .finally(() => {
        void navigate(codePath(draft.app_id, file));
      });
  };

  const lastUndo = block.past[block.past.length - 1];
  const nextRedo = block.future[0];
  const unsaved = block.saveState !== "saved";
  const conflict = block.saveState === "conflict";

  const sideTabs = [
    {
      id: "block",
      label: t("simple.tabs.block"),
      content:
        selectedExists ? (
          <BlockInspector
            blockId={selected}
            onOpenCode={() => {
              toCode();
            }}
          />
        ) : currentScreen === undefined ? null : (
          <ScreenInspector screen={currentScreen} />
        ),
    },
    { id: "data", label: t("simple.tabs.data"), content: <DataPanel /> },
    // A display takes no voice commands: one place for how the app is used, by voice or on a screen.
    screens.display === undefined
      ? { id: "mode", label: t("simple.tabs.voice"), content: <VoicePanel announce={setAnnouncement} /> }
      : { id: "mode", label: t("simple.tabs.display"), content: <DisplayPanel display={screens.display} /> },
    {
      id: "settings",
      label: t("simple.tabs.settings"),
      content: (
        <>
          <AppKind
            onDone={() => {
              setSide("mode");
            }}
          />
          <ManifestSettings
            text={block.state.manifest}
            saved={block.state.manifest}
            onChange={(text) => {
              block.setManifest(t("simple.history.settings"), text);
            }}
            onSave={() => undefined}
            onDiscard={() => undefined}
            saving={false}
            saveError={undefined}
            files={draft.files.map((f) => f.path)}
            preview={checks.data}
            onEditAsFile={() => {
              toCode(MANIFEST_PATH);
            }}
            sections={["general", "visibility", "homeScreen", "assistant", "retention"]}
            embedded
          />
        </>
      ),
    },
  ];

  return (
    <EditorContext.Provider value={editor}>
      <LeaveGuard unsaved={unsaved} save={block.flush} />
      <PageHeader
        title={appName}
        breadcrumbs={[
          { label: t("myApps.title"), to: "/apps" },
          { label: appName, to: `/apps/${encodeURIComponent(draft.app_id)}` },
          { label: t("simple.title") },
        ]}
      />
      {origin === undefined ? null : <HandoverBanner origin={origin} />}
      {/* Stays in view while the person scrolls through the panes (M4): save state, undo, submit, failures. */}
      <section ref={barRef} className="simple-bar" aria-label={t("simple.bar.label")}>
        <div className="simple-bar__row">
          <SaveStatus draft={block} />
          <div className="btn-row simple-bar__actions">
            <Button
              size="sm"
              icon="chevron-left"
              title={lastUndo === undefined ? t("simple.undoShortcut") : `${t("simple.undoStep", { step: lastUndo.label })} (${t("simple.undoShortcut")})`}
              aria-keyshortcuts="Control+Z Meta+Z"
              disabled={lastUndo === undefined || conflict}
              onClick={undo}
            >
              {t("simple.undo")}
            </Button>
            <Button
              size="sm"
              iconEnd="chevron-right"
              title={nextRedo === undefined ? t("simple.redoShortcut") : `${t("simple.redoStep", { step: nextRedo.label })} (${t("simple.redoShortcut")})`}
              aria-keyshortcuts="Control+Shift+Z Control+Y Meta+Shift+Z"
              disabled={nextRedo === undefined || conflict}
              onClick={redo}
            >
              {t("simple.redo")}
            </Button>
            <Button
              size="sm"
              icon="file-code"
              onClick={() => {
                toCode();
              }}
            >
              {t("simple.codeToggle")}
            </Button>
          </div>
        </div>
        <TrafficLight
          preview={checks.data}
          loading={checks.isPending || checks.isFetching}
          stale={unsaved}
          shareDisabled={unsaved || undeclared.length > 0}
          problems={[...problems.map(problemText), ...undeclared.map((c) => t("simple.data.notPersonal.undeclared", { column: c.label }))]}
          warnings={[...warnings, ...processWarnings(screens.screens.flatMap((s) => s.blocks), processes.items)]}
          onShare={() => {
            setPublishOpen(true);
          }}
          pending={
            waiting === undefined
              ? undefined
              : {
                  createdAt: waiting.created_at,
                  audience: label("share.audience.who", submittedReach(waiting.diff, reach)),
                  progress: waitingText(waiting),
                  withdraw: () => withdraw.mutateAsync([draft.app_id, waiting.id]),
                }
          }
        />
        <SaveFailure draft={block} />
        {conflict ? (
          <Alert
            tone="danger"
            live="assertive"
            actions={
              <Button
                size="sm"
                onClick={() => {
                  window.location.reload();
                }}
              >
                {t("simple.save.reload")}
              </Button>
            }
          >
            <p>{t("simple.save.conflictText")}</p>
          </Alert>
        ) : null}
      </section>
      {notice === undefined ? null : (
        <StartNoticeAlert
          notice={notice}
          onDismiss={() => {
            setNotice(undefined);
          }}
        />
      )}
      <p className={classes.srOnly} role="status" aria-live="polite">
        {announcement}
      </p>
      <div className={wide ? "simple-ws simple-ws--wide" : "simple-ws"} data-tour="builder-workspace">
        {/* Phones show the columns in DOM order (WCAG 1.3.2); this link leads straight to the preview. */}
        <a className="simple-ws__jump" href="#simple-canvas">
          {t("simple.canvas.jump")}
        </a>
        <div className="simple-ws__left">
          <Palette screenId={currentScreen?.id ?? screenId} selected={selected} announce={setAnnouncement} />
          <Outline screenId={currentScreen?.id ?? screenId} selected={selected} onScreen={setScreenId} announce={setAnnouncement} />
          {assistantOff ? null : <AssistantBox disabled={conflict} />}
          <HistoryList draft={block} appId={draft.app_id} openedAt={draft.head_commit_id} />
        </div>
        <section id="simple-canvas" className="simple-ws__center simple-canvas" aria-labelledby="simple-canvas-title" tabIndex={-1}>
          <div className="simple-canvas__bar">
            <h2 id="simple-canvas-title" className="simple-pane__title">
              {t("simple.canvas.title", { screen: currentScreen?.title ?? "" })}
            </h2>
            <div className="simple-device" role="group" aria-label={t("simple.canvas.device")}>
              {(["desktop", "tablet", "phone"] as const).map((d) => (
                <button
                  key={d}
                  type="button"
                  className="simple-device__item"
                  aria-pressed={device === d}
                  onClick={() => {
                    setDevice(d);
                  }}
                >
                  {t(`simple.canvas.devices.${d}`)}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="simple-device__item simple-canvas__try"
              aria-pressed={tryOut}
              onClick={() => {
                setTryOut(!tryOut);
              }}
            >
              {t("simple.canvas.tryOut")}
            </button>
            <button
              type="button"
              className="simple-device__item simple-canvas__try"
              aria-pressed={wide}
              onClick={() => {
                setWide(!wide);
              }}
            >
              {t("simple.canvas.wide")}
            </button>
            <PhoneButton appId={draft.app_id} appSlug={draft.app_slug} manifest={block.state.manifest} appName={appName} />
          </div>
          <ProblemList problems={problems} screens={screens} onGo={goToProblem} />
          <p className="meta">{tryOut ? t("simple.canvas.tryOutNote") : t("simple.canvas.note")}</p>
          <Canvas screens={screens} screenId={currentScreen?.id ?? screenId} selected={selectedExists ? selected : undefined} device={device} onSelect={select} onScreenChange={setScreenId} interactive={tryOut} toolFields={sampleFields} />
        </section>
        <section className="simple-ws__right" aria-label={t("simple.tabs.label")} data-tour="simple-inspector">
          <Tabs
            label={t("simple.tabs.label")}
            selected={side}
            onSelect={(id) => {
              setSide(id as SideTab);
            }}
            items={sideTabs}
          />
        </section>
      </div>
      <PublishDialog
        open={publishOpen}
        appId={draft.app_id}
        draftId={draft.id}
        headCommitId={block.head}
        onClose={() => {
          setPublishOpen(false);
        }}
        onOpenFile={(path) => {
          setPublishOpen(false);
          toCode(path);
        }}
        onOpenSettings={() => {
          setPublishOpen(false);
          setSide("settings");
        }}
        simple
        labels={plainLabels(screens, options.data?.teams)}
        appSlug={draft.app_slug}
        reach={reach}
        writeManifest={block.editManifest}
        teamLabel={teamLabel}
      />
    </EditorContext.Provider>
  );
}

/** Loads `app.screens.json` and the manifest, then opens the editor. */
export function SimpleWorkspace({ draft }: { readonly draft: Draft }): ReactNode {
  const { t } = useI18n();
  const screensFile = useRead("readFile", [draft.app_id, draft.id, SCREENS_PATH]);
  const manifestFile = useRead("readFile", [draft.app_id, draft.id, MANIFEST_PATH]);
  // The first answer is the starting point; later refetches (after saves) must not reset the editor.
  const [initial, setInitial] = useState<{ screens: Screens; manifest: string } | { error: "screens" | "manifest" } | undefined>();
  const screensText = screensFile.data?.content;
  const manifestText = manifestFile.data?.content;
  if (initial === undefined && screensFile.isSuccess && manifestFile.isSuccess) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(screensText ?? "");
    } catch {
      parsed = undefined;
    }
    const checked = validateScreens(parsed);
    if (!checked.ok) setInitial({ error: "screens" });
    else if (manifestText === null || manifestText === undefined) setInitial({ error: "manifest" });
    else setInitial({ screens: fromRuntime(checked.value), manifest: manifestText });
  }

  const header = (
    <PageHeader
      title={draft.app_name}
      breadcrumbs={[
        { label: t("myApps.title"), to: "/apps" },
        { label: draft.app_name, to: `/apps/${encodeURIComponent(draft.app_id)}` },
        { label: t("simple.title") },
      ]}
    />
  );
  if (screensFile.isError || manifestFile.isError) {
    return (
      <>
        {header}
        <ErrorState
          error={screensFile.error ?? manifestFile.error}
          onRetry={() => {
            void screensFile.refetch();
            void manifestFile.refetch();
          }}
        />
      </>
    );
  }
  if (initial === undefined) {
    return (
      <>
        {header}
        <LoadingBlock lines={8} label={t("common.loading")} />
      </>
    );
  }
  if ("error" in initial) {
    return (
      <>
        {header}
        <Alert tone="danger" actions={<Link to={codePath(draft.app_id, initial.error === "screens" ? SCREENS_PATH : MANIFEST_PATH)}>{t("simple.openInCode")}</Link>}>
          <p>{initial.error === "screens" ? t("simple.invalidScreens") : t("simple.invalidManifest")}</p>
        </Alert>
      </>
    );
  }
  return <SimpleEditor draft={draft} initial={initial} />;
}

/** Link from the code view back to the simple workspace. */
export function simplePath(appId: string): string {
  return builderPath(appId);
}
