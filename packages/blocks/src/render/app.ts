/** The app shell of a block app: screen navigation, the grid and editor selection. */
import type { StudioClient } from "@papaia-studio/sdk";
import { Component, render, type ComponentChild } from "preact";

import type { Block, ScreensV1 } from "../types.js";
import { validateScreens, type ValidationIssue } from "../validate.js";
import { Heading, Kpi, Text } from "./blocks-simple.js";
import { Chart } from "./chart.js";
import { Checklist } from "./checklist.js";
import { Custom } from "./custom.js";
import { html, type CustomBlockFunction, type Env, headingTag } from "./env.js";
import { Form } from "./form.js";
import { Ask, Documents, Page } from "./knowledge.js";
import { Workflow } from "./workflow.js";
import { DataHub } from "./hub.js";
import { detectLocale, translator, type Locale, type MessageKey, type Translate } from "./i18n.js";
import { Table } from "./table.js";

export interface EditorOptions {
  /** Id of the selected block; it is highlighted and marked with `aria-current`. */
  selected?: string;
  /** Called with the block id when a block is clicked or chosen with the keyboard. */
  onSelect?(blockId: string): void;
  /**
   * The block's name for people ("Formular: Neue Meldung"); the accessible
   * name of its frame. Without it, the frame is named by the block's kind.
   */
  name?(blockId: string): string | undefined;
  /**
   * Let people try the preview: the sample inputs and buttons become usable.
   * Off by default: block bodies are then `inert`, so the canvas is one tab
   * stop with arrow keys between blocks instead of every sample control.
   */
  interactive?: boolean;
}

/** Arrow keys, Home and End move focus between block frames in editor mode (roving tabindex). */
function moveFocus(event: KeyboardEvent): void {
  const current = event.currentTarget;
  if (!(current instanceof HTMLElement)) return;
  const editables = Array.from(current.closest(".pb-app")?.querySelectorAll<HTMLElement>(".pb-editable") ?? []);
  const index = editables.indexOf(current);
  let next: number;
  if (event.key === "ArrowDown" || event.key === "ArrowRight") next = Math.min(editables.length - 1, index + 1);
  else if (event.key === "ArrowUp" || event.key === "ArrowLeft") next = Math.max(0, index - 1);
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = editables.length - 1;
  else return;
  event.preventDefault();
  const target = editables[next];
  if (target === undefined || target === current) return;
  current.tabIndex = -1;
  target.tabIndex = 0;
  target.focus();
}

export interface RenderOptions {
  client: StudioClient;
  /** Screen to show; default the first one. */
  screenId?: string;
  /** Language of the runtime's own texts; default from the browser. */
  locale?: "de" | "en";
  /** Called when the person switches to another screen. */
  onScreenChange?(id: string): void;
  /**
   * Builder preview: blocks become selectable. The grid is then a plain
   * `div` instead of `main`, because the host page has its own main landmark.
   */
  editor?: EditorOptions;
  /**
   * Modules of custom blocks, keyed by the `module` path in the screens file.
   * Pages import them statically; the runtime never loads code by itself.
   */
  modules?: Readonly<Record<string, CustomBlockFunction | { default: CustomBlockFunction }>>;
  /**
   * Level of the screen title's heading; default 1 (h1). Heading blocks of
   * level 1 and 2 and the card titles follow one and two levels below, so
   * by default a level-1 heading block is an h2 and a level-2 one an h3.
   * A host page that already has its own h1 (the console's builder preview)
   * passes 2, so the app's headings continue its outline.
   */
  headingOffset?: number;
}

export interface AppHandle {
  /** Re-renders with new screens; `options` changes single options such as `editor.selected`. */
  update(screens: ScreensV1, options?: Partial<RenderOptions>): void;
  destroy(): void;
}

interface AppProps {
  readonly screens: ScreensV1;
  readonly options: RenderOptions;
  readonly hub: DataHub;
}

interface AppState {
  readonly screenId: string | undefined;
  readonly announcement: string;
  readonly killed: boolean;
  /** Seconds between automatic refreshes of Data figures; 0 is off (the default). */
  readonly auto: number;
}

/** Choices of the automatic refresh: off, 1, 5 or 15 minutes (S-16 Nr. 3). */
const AUTO_REFRESH = [0, 60, 300, 900] as const;

function blockBody(block: Block, env: Env): ComponentChild {
  switch (block.type) {
    case "heading":
      return html`<${Heading} block=${block} env=${env} />`;
    case "text":
      return html`<${Text} block=${block} env=${env} />`;
    case "kpi":
      return html`<${Kpi} block=${block} env=${env} />`;
    case "chart":
      return html`<${Chart} block=${block} env=${env} />`;
    case "table":
      return html`<${Table} block=${block} env=${env} />`;
    case "form":
      return html`<${Form} block=${block} env=${env} />`;
    case "checklist":
      return html`<${Checklist} block=${block} env=${env} />`;
    case "custom":
      return html`<${Custom} block=${block} env=${env} />`;
    case "documents":
      return html`<${Documents} block=${block} env=${env} />`;
    case "page":
      return html`<${Page} block=${block} env=${env} />`;
    case "ask":
      return html`<${Ask} block=${block} env=${env} />`;
    case "workflow":
      return html`<${Workflow} block=${block} env=${env} />`;
  }
}

class App extends Component<AppProps, AppState> {
  override state: AppState = { screenId: this.props.options.screenId, announcement: "", killed: false, auto: 0 };
  private announceTimer: ReturnType<typeof setTimeout> | undefined;
  private autoTimer: ReturnType<typeof setInterval> | undefined;
  private offKilled: (() => void) | undefined;
  /** Editor mode: id of the block frame that is in the tab order. */
  private focusId: string | undefined;

  override componentDidMount(): void {
    this.offKilled = this.props.options.client.on("killed", () => {
      this.setState({ killed: true });
    });
  }

  override componentWillUnmount(): void {
    this.offKilled?.();
    if (this.announceTimer !== undefined) clearTimeout(this.announceTimer);
    if (this.autoTimer !== undefined) clearInterval(this.autoTimer);
  }

  private announce(message: string): void {
    // Clear first so that the same text is announced again.
    this.setState({ announcement: "" });
    if (this.announceTimer !== undefined) clearTimeout(this.announceTimer);
    this.announceTimer = setTimeout(() => {
      this.setState({ announcement: message });
    }, 50);
  }

  /** Every Data figure is read again, without reloading the page (STU-18-A2). */
  private refreshData(announce: boolean): void {
    this.props.hub.refreshData();
    if (announce) this.announce(translator(this.locale())("data.refreshed"));
  }

  private setAuto(seconds: number): void {
    if (this.autoTimer !== undefined) clearInterval(this.autoTimer);
    this.autoTimer = undefined;
    const allowed = (AUTO_REFRESH as readonly number[]).includes(seconds) ? seconds : 0;
    if (allowed > 0) {
      this.autoTimer = setInterval(() => {
        this.refreshData(false);
      }, allowed * 1000);
    }
    this.setState({ auto: allowed });
  }

  private dataBar(t: Translate): ComponentChild {
    if (this.props.options.editor !== undefined || !this.props.hub.hasData()) return null;
    const id = "pb-data-auto";
    return html`<div class="pb-data-bar">
      <button type="button" class="pb-button" onClick=${() => {
        this.refreshData(true);
      }}>${t("data.refresh")}</button>
      <label for=${id}>${t("data.auto")}</label>
      <select id=${id} class="pb-input pb-data-auto" value=${String(this.state.auto)} onChange=${(event: Event) => {
        this.setAuto(Number((event.currentTarget as HTMLSelectElement).value));
      }}>
        ${AUTO_REFRESH.map((seconds) => html`<option value=${String(seconds)}>${t(`data.auto.${String(seconds)}` as MessageKey)}</option>`)}
      </select>
    </div>`;
  }

  override componentDidUpdate(previous: AppProps): void {
    const wanted = this.props.options.screenId;
    if (wanted !== undefined && wanted !== previous.options.screenId && wanted !== this.state.screenId) {
      this.setState({ screenId: wanted });
    }
  }

  private locale(): Locale {
    return this.props.options.locale ?? detectLocale();
  }

  private env(t: Translate, floor: boolean): Env {
    const { options, hub, screens } = this.props;
    return {
      hub,
      screens,
      locale: this.locale(),
      t,
      editor: options.editor !== undefined,
      floor,
      heading: (depth) => headingTag((options.headingOffset ?? 1) + depth),
      modules: options.modules ?? {},
      isKilled: this.state.killed,
      announce: (message) => {
        this.announce(message);
      },
      killed: () => {
        this.setState({ killed: true });
      },
    };
  }

  private choose(id: string): void {
    this.setState({ screenId: id });
    this.props.options.onScreenChange?.(id);
  }

  private frame(block: Block, env: Env): ComponentChild {
    const editor = this.props.options.editor;
    const width = block.width ?? "full";
    const body = blockBody(block, env);
    if (editor === undefined) {
      return html`<div class=${`pb-block pb-w-${width}`} key=${block.id} data-block-id=${block.id}>${body}</div>`;
    }
    const selected = editor.selected === block.id;
    const select = (): void => {
      editor.onSelect?.(block.id);
    };
    const name = editor.name?.(block.id) ?? env.t(`editor.kind.${block.type}`);
    const interactive = editor.interactive === true;
    return html`<div
      class=${`pb-block pb-w-${width} pb-editable${selected ? " pb-selected" : ""}`}
      key=${block.id}
      data-block-id=${block.id}
      role="group"
      aria-label=${env.t("editor.block", { name })}
      aria-current=${selected ? "true" : undefined}
      tabindex=${this.focusId === block.id ? 0 : -1}
      onClickCapture=${select}
      onKeyDown=${(event: KeyboardEvent) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          select();
          return;
        }
        moveFocus(event);
      }}
    >
      <span class="pb-block-tag" aria-hidden="true">${name}</span>
      <div class="pb-block-body" inert=${interactive ? undefined : true}>${body}</div>
    </div>`;
  }

  override render(): ComponentChild {
    const { screens } = this.props;
    const t = translator(this.locale());
    const screen = screens.screens.find((s) => s.id === this.state.screenId) ?? screens.screens[0];
    if (screen === undefined) {
      return html`<div class="pb-app"><p class="pb-state pb-state-error" role="alert">${t("error.no_screen")}</p></div>`;
    }
    const floor = screen.mode === "floor";
    const env = this.env(t, floor);
    const editor = this.props.options.editor;
    // The one block frame in the tab order: the selected one, else the first.
    this.focusId = editor?.selected !== undefined && screen.blocks.some((b) => b.id === editor.selected) ? editor.selected : screen.blocks[0]?.id;
    const classes = ["pb-app", floor ? "pb-floor" : "", this.props.options.editor === undefined ? "" : "pb-editor"].filter((c) => c !== "").join(" ");
    return html`<div class=${classes} lang=${this.locale()}>
      <header class="pb-header">
        <${env.heading(0)} class="pb-title">${screen.title}<//>
        ${screens.screens.length > 1
          ? html`<nav class="pb-nav" aria-label=${t("nav.label")}>
              <ul>
                ${screens.screens.map(
                  (s) => html`<li key=${s.id}>
                    <button type="button" class=${`pb-tab${s.id === screen.id ? " pb-tab-active" : ""}`} aria-current=${s.id === screen.id ? "page" : undefined} onClick=${() => {
                      this.choose(s.id);
                    }}>${s.title}</button>
                  </li>`,
                )}
              </ul>
            </nav>`
          : null}
      </header>
      ${this.dataBar(t)}
      ${this.state.killed ? html`<p class="pb-banner pb-state-error" role="alert">${t("error.killed")}</p>` : null}
      ${this.props.options.editor === undefined
        ? html`<main class="pb-grid" key=${screen.id}>${screen.blocks.map((block) => this.frame(block, env))}</main>`
        : html`<div class="pb-grid" key=${screen.id}>${screen.blocks.map((block) => this.frame(block, env))}</div>`}
      <p class="pb-visually-hidden" role="status" aria-live="polite">${this.state.announcement}</p>
    </div>`;
  }
}

function invalidView(errors: readonly ValidationIssue[], locale: Locale): ComponentChild {
  const t = translator(locale);
  const version = errors.some((e) => e.path === "/version");
  return html`<div class="pb-app">
    <div class="pb-card pb-state-error" role="alert">
      <p>${t(version ? "error.version" : "error.invalid_app")}</p>
      <details class="pb-details">
        <summary>${errors.length === 1 ? "1 ×" : `${String(errors.length)} ×`}</summary>
        <ul class="pb-issues">${errors.map((e) => html`<li><code>${e.path === "" ? "/" : e.path}</code> ${e.message}</li>`)}</ul>
      </details>
    </div>
  </div>`;
}

interface Mounted {
  hub: DataHub | undefined;
  options: RenderOptions;
}

const mounted = new WeakMap<HTMLElement, Mounted>();

/**
 * Renders a block app into `root`. Invalid screens render a plain-language
 * error instead of throwing.
 *
 * `update` re-renders with new screens (and, optionally, changed options such
 * as the selected block) and keeps the state of blocks that stay; the builder
 * calls it on every change. Calling `renderApp` again on the same element has
 * the same effect and keeps cached data as long as the client is the same.
 */
export function renderApp(root: HTMLElement, screens: ScreensV1, options: RenderOptions): AppHandle {
  root.classList.add("pb-root");
  const previous = mounted.get(root);
  const state: Mounted = { hub: previous?.options.client === options.client ? previous.hub : undefined, options };
  mounted.set(root, state);
  const draw = (next: ScreensV1): void => {
    const checked = validateScreens(next);
    if (!checked.ok) {
      render(invalidView(checked.errors, state.options.locale ?? detectLocale()), root);
      return;
    }
    if (state.hub === undefined) {
      state.hub = new DataHub(state.options.client, checked.value);
    } else {
      state.hub.screens = checked.value;
    }
    render(html`<${App} screens=${checked.value} options=${state.options} hub=${state.hub} />`, root);
  };
  draw(screens);
  return {
    update(next: ScreensV1, changed?: Partial<RenderOptions>): void {
      if (changed !== undefined) {
        state.options = { ...state.options, ...changed };
        if (changed.client !== undefined && changed.client !== state.hub?.client) state.hub = undefined;
      }
      draw(next);
    },
    destroy(): void {
      render(null, root);
      root.classList.remove("pb-root");
      mounted.delete(root);
    },
  };
}
