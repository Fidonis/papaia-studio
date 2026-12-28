/**
 * The live canvas: the block runtime renders the app directly in the console,
 * in editor mode and on generated sample data.
 *
 * This is safe without the sandbox because a block app's screens contain no
 * code: the runtime renders declarative blocks with its own, vetted code, and
 * the sample client never reaches a gateway. `custom` blocks (hand-written
 * modules) are not executed here; the canvas passes placeholder modules that
 * only show a label. The real app still runs only in the sandboxed frame.
 */
import { type AppHandle, renderApp, type RenderOptions, sampleClient, type SampleClientOptions } from "@papaia-studio/blocks";
import "@papaia-studio/blocks/blocks.css";
import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from "react";
// The vetted Chart.js build, byte for byte the file block apps load (ADR-0038).
import chartScriptUrl from "../../../../../../templates/vendor-libs/chart.js@4.4.4/chart.umd.js?url";

import type { Locale } from "../../../i18n";
import { useI18n } from "../../../i18n";
import { useBlockName } from "./context";
import { type Screens, toRuntime } from "./model";

export type Device = "desktop" | "tablet" | "phone";

/**
 * Width of the screen a "desktop" preview stands for: a notebook, or the large
 * screen of a display. The preview is scaled down to the pane, so that rows and
 * widths look like in the finished app; the large preview makes it readable
 * between two wide panes.
 */
const LOGICAL_WIDTH = { app: 1280, display: 1920 } as const;
/** Scale and height of the app inside its pane. */
function useFit(width: number | undefined): { readonly pane: RefObject<HTMLDivElement | null>; readonly app: RefObject<HTMLDivElement | null>; readonly scale: number; readonly height: number | undefined } {
  const pane = useRef<HTMLDivElement>(null);
  const app = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ readonly pane: number; readonly height: number }>({ pane: 0, height: 0 });
  useEffect(() => {
    if (typeof ResizeObserver === "undefined") return undefined;
    const measure = (): void => {
      if (pane.current !== null && app.current !== null) setSize({ pane: pane.current.clientWidth, height: app.current.offsetHeight });
    };
    const observer = new ResizeObserver(measure);
    for (const element of [pane.current, app.current]) if (element !== null) observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  if (width === undefined || size.pane === 0) return { pane, app, scale: 1, height: undefined };
  const scale = Math.min(1, size.pane / width);
  return { pane, app, scale, height: Math.ceil(size.height * scale) };
}

export interface CanvasProps {
  readonly screens: Screens;
  readonly screenId: string;
  readonly selected: string | undefined;
  readonly device: Device;
  readonly onSelect: (blockId: string) => void;
  readonly onScreenChange: (screenId: string) => void;
  /** Try the preview out: sample controls become usable (otherwise inert, one tab stop). */
  readonly interactive?: boolean;
  /** Fields of the functions the app reads, by `connector/tool`, for sample rows with the right names. */
  readonly toolFields?: SampleClientOptions["toolFields"];
}

/**
 * Heading level of the app's screen title: below the page's h1 and the
 * canvas's own "Preview" h2, so the screen title is an h3.
 */
export const CANVAS_HEADING_OFFSET = 3;

/**
 * What the sample data depends on: tables, sources and the fields blocks
 * read. The canvas builds a new sample client only when this changes; other
 * edits update the rendered app in place.
 */
export function sampleKey(screens: Screens): string {
  const bindings = screens.screens.flatMap((s) =>
    s.blocks.map((b) => {
      if (b.type === "filter") return b.fields.map((f) => f.field);
      if (!("source" in b)) return [];
      const more = b.type === "kpi" ? [b.compare?.field, b.spark?.field] : b.type === "chart" ? [b.series, b.dateGroup] : b.type === "status" ? [b.labelField, b.valueField] : [];
      return [b.source, "x" in b ? b.x : "", "y" in b ? (b.y ?? "") : "", "field" in b ? (b.field ?? "") : "", ...more.map((f) => f ?? "")];
    }),
  );
  return JSON.stringify([screens.tables ?? [], screens.sources ?? {}, bindings]);
}

/**
 * Stand-ins for the modules of custom blocks: a labelled placeholder instead
 * of the hand-written code, which runs only inside the sandboxed app frame.
 */
export function placeholderModules(screens: Screens, label: (module: string) => string): NonNullable<RenderOptions["modules"]> {
  const modules: Record<string, (element: HTMLElement) => void> = {};
  for (const block of screens.screens.flatMap((s) => s.blocks)) {
    if (block.type !== "custom") continue;
    modules[block.module] = (element) => {
      const note = document.createElement("p");
      note.className = "simple-canvas__custom";
      note.textContent = label(block.module);
      element.replaceChildren(note);
    };
  }
  return modules;
}

let chartScript: Promise<boolean> | undefined;

/**
 * Loads Chart.js once as a classic script from the console's own origin, the
 * way a block app's page does, so that chart blocks draw in the preview. Without
 * it (offline, blocked) chart blocks show their figures as a table.
 */
export function loadChartLibrary(): Promise<boolean> {
  if (typeof (globalThis as { Chart?: unknown }).Chart === "function") return Promise.resolve(true);
  chartScript ??= new Promise<boolean>((resolve) => {
    const script = document.createElement("script");
    script.src = chartScriptUrl;
    script.async = true;
    script.addEventListener("load", () => {
      resolve(true);
    });
    script.addEventListener("error", () => {
      chartScript = undefined;
      resolve(false);
    });
    document.head.append(script);
  });
  return chartScript;
}

function useChartLibrary(): boolean {
  const [ready, setReady] = useState(() => typeof (globalThis as { Chart?: unknown }).Chart === "function");
  useEffect(() => {
    if (ready) return undefined;
    let active = true;
    void loadChartLibrary().then((ok) => {
      if (active && ok) setReady(true);
    });
    return () => {
      active = false;
    };
  }, [ready]);
  return ready;
}

export function Canvas({ screens, screenId, selected, device, onSelect, onScreenChange, interactive = false, toolFields }: CanvasProps): ReactNode {
  const { t, locale } = useI18n();
  const blockName = useBlockName();
  const root = useRef<HTMLDivElement>(null);
  const charts = useChartLibrary();
  const handle = useRef<AppHandle | undefined>(undefined);
  const callbacks = useRef({ onSelect, onScreenChange });
  useEffect(() => {
    callbacks.current = { onSelect, onScreenChange };
  });

  const key = `${sampleKey(screens)} ${JSON.stringify(toolFields ?? {})}`;
  // The client is rebuilt from the latest screens whenever the data bindings change.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const client = useMemo(() => sampleClient(toRuntime(screens), { locale, ...(toolFields === undefined ? {} : { toolFields }) }), [key, locale]);

  // What changes while editing goes through `update`, so the app is not remounted.
  const live = useMemo((): Partial<RenderOptions> => {
    // Frames are named like the outline ("Form: New report"), never by the internal id.
    const names = new Map(screens.screens.flatMap((s) => s.blocks.map((b) => [b.id, blockName(b)] as const)));
    const editor = {
      ...(selected === undefined ? {} : { selected }),
      interactive,
      name: (id: string) => names.get(id),
      onSelect: (id: string) => {
        callbacks.current.onSelect(id);
      },
    };
    return { screenId, editor, modules: placeholderModules(screens, (module) => t("simple.canvas.custom", { module })) };
    // blockName depends only on the language, like t.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screens, screenId, selected, interactive, t]);
  const latest = useRef({ screens, live });
  useEffect(() => {
    latest.current = { screens, live };
  });

  // Mounted once per sample client and language, and again once Chart.js is there.
  useEffect(() => {
    const element = root.current;
    if (element === null) return undefined;
    try {
      handle.current = renderApp(element, toRuntime(latest.current.screens), {
        ...latest.current.live,
        client,
        locale: locale satisfies Locale,
        headingOffset: CANVAS_HEADING_OFFSET,
        onScreenChange: (id) => {
          callbacks.current.onScreenChange(id);
        },
      });
    } catch {
      element.textContent = t("simple.canvas.renderFailed");
      handle.current = undefined;
    }
    return () => {
      handle.current?.destroy();
      handle.current = undefined;
    };
  }, [client, locale, t, charts]);

  useEffect(() => {
    try {
      handle.current?.update(toRuntime(screens), live);
    } catch {
      // The runtime renders invalid screens as a message; anything else shows on the next mount.
    }
  }, [screens, live]);

  const width = device === "desktop" ? LOGICAL_WIDTH[screens.display === undefined ? "app" : "display"] : undefined;
  const { pane, app, scale, height } = useFit(width);
  return (
    <div className={`simple-canvas__device simple-canvas__device--${device}`}>
      <div ref={pane} className="simple-canvas__pane" style={height === undefined ? undefined : { height }}>
        <div ref={app} style={width === undefined || height === undefined ? undefined : { width, transform: `scale(${String(scale)})`, transformOrigin: "0 0" }}>
          <div ref={root} className="simple-canvas__app" data-tour="simple-canvas" />
        </div>
      </div>
    </div>
  );
}
