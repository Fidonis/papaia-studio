/**
 * State of a block app being edited: the screens, the manifest text, undo
 * and redo with plain-language labels, and autosave.
 *
 * Autosave writes `app.screens.json`, the generated `app.screens.js` (the
 * page imports it, an app frame cannot fetch) and the manifest (with the
 * parts derived from the screens) as one commit on the draft, a moment after
 * the last change. A state the runtime would refuse is not saved. Saves run one at a time and always against the head the previous
 * save produced; when someone else committed in between, the server answers
 * 409 and the workspace asks the person to reload instead of overwriting.
 * Drafts are never live: publishing stays a separate, reviewed step.
 */
import { SCREENS_MODULE, screensModule, validateScreens } from "@papaia-studio/blocks";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useApi } from "../../../api/context";
import { ApiError } from "../../../api/http";
import { invalidate } from "../../../api/queries";
import { MANIFEST_PATH } from "../manifest/model";
import { utf8Base64 } from "../templates";
import { syncManifest } from "./manifestSync";
import { SCREENS_PATH, type Screens, serialiseScreens, toRuntime } from "./model";

/** How long to wait after the last change before saving. */
export const AUTOSAVE_DELAY_MS = 1200;
/** Steps kept for undo. */
export const HISTORY_LIMIT = 50;
/** Changes with the same label within this time form one step. */
export const COALESCE_MS = 2000;

export interface DraftState {
  readonly screens: Screens;
  readonly manifest: string;
}

export interface Step {
  readonly label: string;
  readonly at: number;
  readonly state: DraftState;
}

export interface ChangeOptions {
  /** Never merge with the previous step of the same label (each added block is its own step). */
  readonly separate?: boolean;
  /**
   * Merge with the previous step, whatever its label and however long ago: a
   * consequence of that step, which undo must never take back on its own (the
   * personal mark a new column name brings, N1).
   */
  readonly join?: boolean;
}

export type SaveState = "saved" | "pending" | "saving" | "error" | "conflict" | "invalid";

export interface BlockDraft {
  readonly state: DraftState;
  /** Steps that can be undone, oldest first; the last one led to the current state. */
  readonly past: readonly Step[];
  readonly future: readonly Step[];
  readonly saveState: SaveState;
  readonly saveError: unknown;
  /** Head commit after the last successful save. */
  readonly head: string;
  /** One undoable step; `separate` keeps it from merging with an equal step just before (adding blocks). */
  readonly change: (label: string, fn: (screens: Screens) => Screens, options?: ChangeOptions) => void;
  readonly setManifest: (label: string, text: string) => void;
  readonly undo: () => void;
  readonly redo: () => void;
  /** Goes back to the state before step `index` of `past` (a new, undoable step). */
  readonly restore: (index: number, label: string) => void;
  /** Saves now; resolves with the head commit when everything is saved (or rejects on failure). */
  readonly flush: () => Promise<string>;
  /**
   * Edits the manifest text as one undoable step and saves it right away;
   * resolves with the new head, or `undefined` when `edit` cannot change the
   * file. Dialogs that write the manifest (audience, data sheet) go through
   * this, so the workspace never meets a commit it did not make.
   */
  readonly editManifest: (label: string, edit: (text: string) => string | undefined) => Promise<string | undefined>;
  readonly retry: () => void;
  /**
   * After a refused save: takes back the most recent unsaved step only and
   * saves the rest again (every earlier edit is kept).
   */
  readonly dropLast: () => void;
}

interface Options {
  readonly appId: string;
  readonly draftId: string;
  readonly head: string;
  readonly initial: DraftState;
  /** Commit message when no step label is pending. */
  readonly defaultMessage: string;
}

interface Saved {
  readonly screens: string;
  readonly manifest: string;
}

interface History {
  readonly past: readonly Step[];
  readonly present: DraftState;
  readonly future: readonly Step[];
}

export function useBlockDraft({ appId, draftId, head: initialHead, initial, defaultMessage }: Options): BlockDraft {
  const api = useApi();
  const client = useQueryClient();
  const [history, setHistory] = useState<History>({ past: [], present: initial, future: [] });
  const [phase, setPhase] = useState<"idle" | "saving" | "error" | "conflict">("idle");
  const [saveError, setSaveError] = useState<unknown>(undefined);
  const [head, setHead] = useState(initialHead);
  const [saved, setSaved] = useState<Saved>(() => ({ screens: serialiseScreens(initial.screens), manifest: initial.manifest }));

  // Mirrors for the asynchronous save loop, which must not read stale render values.
  const headRef = useRef(initialHead);
  const savedRef = useRef<Saved>(saved);
  const historyRef = useRef<History>(history);
  const labelsRef = useRef<string[]>([]);
  const runningRef = useRef<Promise<void> | undefined>(undefined);
  const timerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const blockedRef = useRef(false);

  const commitHistory = useCallback((next: History, label: string | undefined) => {
    if (label !== undefined) labelsRef.current.push(label);
    historyRef.current = next;
    setHistory(next);
  }, []);

  const record = useCallback(
    (label: string, next: DraftState, separate = false, join = false) => {
      const h = historyRef.current;
      const now = Date.now();
      const last = h.past[h.past.length - 1];
      // Typing into one field is one step, not one step per key.
      if (!separate && last !== undefined && h.future.length === 0 && (join || (last.label === label && now - last.at < COALESCE_MS))) {
        commitHistory({ past: [...h.past.slice(0, -1), { ...last, at: now }], present: next, future: [] }, last.label);
        return;
      }
      commitHistory({ past: [...h.past, { label, at: now, state: h.present }].slice(-HISTORY_LIMIT), present: next, future: [] }, label);
    },
    [commitHistory],
  );

  const change = useCallback(
    (label: string, fn: (screens: Screens) => Screens, options: ChangeOptions = {}) => {
      const current = historyRef.current.present;
      const screens = fn(current.screens);
      if (screens === current.screens) return;
      record(label, { screens, manifest: syncManifest(current.manifest, screens) ?? current.manifest }, options.separate === true, options.join === true);
    },
    [record],
  );

  const setManifest = useCallback(
    (label: string, text: string) => {
      const current = historyRef.current.present;
      if (text === current.manifest) return;
      // The settings form edits metadata only; the derived parts always follow the screens.
      record(label, { screens: current.screens, manifest: syncManifest(text, current.screens) ?? text });
    },
    [record],
  );

  const undo = useCallback(() => {
    const h = historyRef.current;
    const last = h.past[h.past.length - 1];
    if (last === undefined) return;
    commitHistory({ past: h.past.slice(0, -1), present: last.state, future: [{ ...last, state: h.present }, ...h.future] }, last.label);
  }, [commitHistory]);

  const redo = useCallback(() => {
    const h = historyRef.current;
    const next = h.future[0];
    if (next === undefined) return;
    commitHistory({ past: [...h.past, { ...next, state: h.present }], present: next.state, future: h.future.slice(1) }, next.label);
  }, [commitHistory]);

  const restore = useCallback(
    (index: number, label: string) => {
      const step = historyRef.current.past[index];
      if (step !== undefined) record(label, step.state);
    },
    [record],
  );

  const save = useCallback(async (): Promise<void> => {
    if (blockedRef.current) return;
    const state = historyRef.current.present;
    const screens = serialiseScreens(state.screens);
    // A state the runtime would refuse is not saved; the canvas shows what is wrong.
    if (!validateScreens(toRuntime(state.screens)).ok) return;
    const changes = [
      // The app frame cannot fetch the JSON file; it imports the generated module (same commit).
      ...(screens === savedRef.current.screens
        ? []
        : [
            { op: "put" as const, path: SCREENS_PATH, content_b64: utf8Base64(screens) },
            { op: "put" as const, path: SCREENS_MODULE, content_b64: utf8Base64(screensModule(state.screens)) },
          ]),
      ...(state.manifest === savedRef.current.manifest ? [] : [{ op: "put" as const, path: MANIFEST_PATH, content_b64: utf8Base64(state.manifest) }]),
    ];
    if (changes.length === 0) {
      labelsRef.current = [];
      return;
    }
    const labels = labelsRef.current;
    labelsRef.current = [];
    setPhase("saving");
    try {
      const message = (labels.length === 0 ? defaultMessage : [...new Set(labels)].join("; ")).slice(0, 2000);
      const commit = await api.commitDraft(appId, draftId, { parent: headRef.current, message, source: "ui", changes });
      headRef.current = commit.sha;
      savedRef.current = { screens, manifest: state.manifest };
      setHead(commit.sha);
      setSaved(savedRef.current);
      setSaveError(undefined);
      setPhase("idle");
      void invalidate(client, "commitDraft");
    } catch (error) {
      labelsRef.current = [...labels, ...labelsRef.current];
      setSaveError(error);
      if (error instanceof ApiError && error.status === 409) {
        blockedRef.current = true;
        setPhase("conflict");
      } else {
        setPhase("error");
      }
      throw error;
    }
  }, [api, appId, client, defaultMessage, draftId]);

  /** Runs saves one after another until nothing is left to save. */
  const flush = useCallback(async (): Promise<string> => {
    if (timerRef.current !== undefined) {
      clearTimeout(timerRef.current);
      timerRef.current = undefined;
    }
    const pending = (): boolean => {
      const present = historyRef.current.present;
      return !blockedRef.current && validateScreens(toRuntime(present.screens)).ok && (serialiseScreens(present.screens) !== savedRef.current.screens || present.manifest !== savedRef.current.manifest);
    };
    do {
      while (runningRef.current !== undefined) await runningRef.current.catch(() => undefined);
      const run = save().finally(() => {
        runningRef.current = undefined;
      });
      runningRef.current = run;
      await run;
    } while (pending());
    return headRef.current;
  }, [save]);

  const dirty = useMemo(() => serialiseScreens(history.present.screens) !== saved.screens || history.present.manifest !== saved.manifest, [history.present, saved]);
  const valid = useMemo(() => validateScreens(toRuntime(history.present.screens)).ok, [history.present.screens]);
  const saveState: SaveState = phase === "idle" ? (dirty ? (valid ? "pending" : "invalid") : "saved") : phase;

  // Debounced autosave after every change (not after a failure: the person retries).
  useEffect(() => {
    if (!dirty || phase !== "idle") return undefined;
    timerRef.current = setTimeout(() => {
      timerRef.current = undefined;
      flush().catch(() => undefined);
    }, AUTOSAVE_DELAY_MS);
    return () => {
      if (timerRef.current !== undefined) clearTimeout(timerRef.current);
      timerRef.current = undefined;
    };
  }, [dirty, phase, history.present, flush]);

  // Unsaved changes do not survive closing the tab; warn like the code workspace does.
  useEffect(() => {
    if (saveState === "saved") return undefined;
    const warn = (event: BeforeUnloadEvent): void => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
    };
  }, [saveState]);

  const retry = useCallback(() => {
    flush().catch(() => undefined);
  }, [flush]);

  const editManifest = useCallback(
    async (label: string, edit: (text: string) => string | undefined): Promise<string | undefined> => {
      const text = edit(historyRef.current.present.manifest);
      if (text === undefined) return undefined;
      setManifest(label, text);
      return flush();
    },
    [setManifest, flush],
  );

  const dropLast = useCallback(() => {
    if (blockedRef.current) return;
    undo();
    setSaveError(undefined);
    // Back to idle: the debounced autosave saves what is left.
    setPhase("idle");
  }, [undo]);

  return { state: history.present, past: history.past, future: history.future, saveState, saveError, head, change, setManifest, undo, redo, restore, flush, editManifest, retry, dropLast };
}
