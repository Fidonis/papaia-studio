/**
 * What every pane of the simple workspace shares: the current screens, the
 * one way to change them (with a plain-language label for the history), and
 * what the author may bind to (manifest options).
 */
import { createContext, useCallback, useContext } from "react";

import type { ManifestOptions } from "../../../api/types";
import { useI18n } from "../../../i18n";
import type { Reach } from "../manifestEdit";
import { firstStart, NO_PROCESSES, type ProcessStart, type Processes } from "../processes/api";
import { type Block, type DefaultTexts, type FieldsOf, imageModel, type PaletteType, processTargets, type Screens } from "./model";

export interface Editor {
  readonly screens: Screens;
  readonly change: (label: string, fn: (screens: Screens) => Screens, options?: { readonly separate?: boolean; readonly join?: boolean }) => void;
  readonly options: ManifestOptions | undefined;
  /** Known fields of a data view or function (empty when the catalog does not say). */
  readonly viewFields: FieldsOf;
  readonly select: (blockId: string | undefined) => void;
  /** Tells screen readers what a step did when the place it was done at is gone. */
  readonly announce?: ((message: string) => void) | undefined;
  /** Who can use the app (manifest reach); decides which data classes the author may mark. */
  readonly reach: Reach;
  /**
   * A block was just added (palette click or drop): the workspace shows it,
   * marks it as new and offers to take it back. `step` is the history label.
   */
  readonly added?: ((blockId: string, step: string) => void) | undefined;
  /** The block added last, while it is marked as new. */
  readonly fresh?: string | undefined;
  /** Processes of papaia Flow the author may start; left out where nobody asked. */
  readonly processes?: Processes | undefined;
  /** The app being edited (asks where a draft from papaia Data came from, S-15). */
  readonly appId?: string | undefined;
}

/** Level that personal data needs from its author (spec 6.1: personal and above need Q3). */
export const PERSONAL_DATA_LEVEL = 3;

/** Numeric qualification level ("Q2" → 2); 0 when unknown. */
export function levelNumber(level: string | undefined): number {
  const match = /^Q([0-4])$/u.exec(level ?? "");
  return match === null ? 0 : Number(match[1]);
}

export const EditorContext = createContext<Editor | null>(null);

export function useEditor(): Editor {
  const value = useContext(EditorContext);
  if (value === null) throw new Error("useEditor outside the simple workspace");
  return value;
}

/** What the process entries of the palette start with, and why one cannot be used right now. */
export function useProcessEntries(): { readonly start: ProcessStart | undefined; readonly reasonFor: (type: PaletteType) => string | undefined } {
  const { t, locale } = useI18n();
  const { screens, processes = NO_PROCESSES } = useEditor();
  const start = firstStart(processes.items, locale);
  const reason = start !== undefined ? undefined : t(processes.state !== "ready" ? `simple.process.reasons.${processes.state}` : processes.items.length === 0 ? "simple.process.reasons.none" : "simple.process.reasons.unfit");
  return {
    start,
    // "My requests" of a process the app starts already needs no answer from Flow.
    reasonFor: (type) => (type === "workflow" || (type === "requests" && processTargets(screens).length === 0) ? reason : undefined),
  };
}

/** Longest own text in a block's name; longer texts end at a word with "…". */
const NAME_MAX = 60;

export function shorten(text: string): string {
  if (text.length <= NAME_MAX) return text;
  const cut = text.slice(0, NAME_MAX);
  const space = cut.lastIndexOf(" ");
  return `${(space > NAME_MAX / 2 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

/** A block's name for people: its title or label, else its kind ("Diagramm"). Never cut mid-word. */
export function useBlockName(): (block: Block) => string {
  const { t } = useI18n();
  return useCallback((block: Block) => {
    const kind = t(`simple.blocks.${block.type}`);
    let own: string | undefined;
    if (block.type === "heading" || block.type === "text") own = block.text.split("\n")[0];
    else if (block.type === "kpi") own = block.label;
    else if (block.type === "ask") own = block.label;
    else if (block.type === "workflow") own = block.title ?? block.label;
    else if (block.type !== "custom") own = block.title;
    own = own === undefined ? undefined : shorten(own.trim());
    return own === undefined || own === "" ? kind : `${kind}: ${own}`;
  }, [t]);
}

/** Texts that new blocks and rules start with, in the author's language. */
export function useDefaultTexts(): DefaultTexts {
  const { t } = useI18n();
  const options = useContext(EditorContext)?.options;
  return {
    heading: t("simple.defaults.heading"),
    text: t("simple.defaults.text"),
    kpi: t("simple.defaults.kpi"),
    chart: t("simple.defaults.chart"),
    table: t("simple.defaults.table"),
    form: t("simple.defaults.form"),
    checklist: t("simple.defaults.checklist"),
    item: t("simple.defaults.item"),
    entries: t("simple.defaults.entries"),
    submit: t("simple.defaults.submit"),
    status: t("simple.defaults.status"),
    statusGood: t("simple.defaults.statusGood"),
    statusOther: t("simple.defaults.statusOther"),
    statusHigh: t("simple.defaults.statusHigh"),
    document: t("simple.defaults.document"),
    imageModel: imageModel(options),
    accepted: t("simple.assign.accepted"),
    done: t("simple.assign.done"),
  };
}

/**
 * After an entry of a list was removed (its button is gone), the keyboard goes on
 * at the next entry, else the one before, else at `fallback`.
 */
export function focusEntry(list: () => Element | null | undefined, index: number, fallback: () => HTMLElement | null | undefined): void {
  window.setTimeout(() => {
    const entries = [...(list()?.children ?? [])];
    const entry = entries[index] ?? entries[entries.length - 1];
    (entry?.querySelector<HTMLElement>("summary, select:not(:disabled), input:not(:disabled), textarea:not(:disabled)") ?? fallback())?.focus();
  }, 0);
}
