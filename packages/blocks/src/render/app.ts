/** The app shell of a block app: screen navigation, the grid and editor selection. */
import type { StudioClient } from "@papaia-studio/sdk";
import { Component, render, type ComponentChild } from "preact";

import { sourcesOf } from "../derive.js";
import type { Block, Screen, ScreensV1 } from "../types.js";
import { validateScreens, type ValidationIssue } from "../validate.js";
import { formatAsOf } from "./data-facts.js";
import { Heading, Kpi, Text } from "./blocks-simple.js";
import { Chart } from "./chart.js";
import { Checklist } from "./checklist.js";
import { Custom } from "./custom.js";
import { DisplayBar } from "./display.js";
import { DocumentReader } from "./document.js";
import { html, type CustomBlockFunction, type Env, type FilterValue, type FilterValues, type Heard, headingTag, type VoiceOutcome, type VoiceRequest, type VoiceTarget } from "./env.js";
import { applyFilters, Filter, startValues } from "./filter.js";
import { Form } from "./form.js";
import { Ask, Documents, Page } from "./knowledge.js";
import { Assignments } from "./assignments.js";
import { Entries } from "./entries.js";
import { Requests } from "./requests.js";
import { Workflow } from "./workflow.js";
import { DataHub } from "./hub.js";
import { errorKey, isKilled } from "./format.js";
import { detectLocale, translator, type Locale, type MessageKey, type Translate } from "./i18n.js";
import { BarMark } from "./marks.js";
import { Status } from "./status.js";
import { Table } from "./table.js";
import { VoiceBar } from "./voice.js";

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
   * The voice bar then appears with its text field, never with the microphone.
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
  /** Entry to open in the list of entries of that screen (a link to one entry, ADR-0104). */
  entryId?: string | undefined;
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
  /** Seconds between automatic refreshes; 0 is off (the default). */
  readonly auto: number;
  readonly refreshing: boolean;
  /** The last reading did not bring every source. */
  readonly failed: boolean;
  /** When the oldest of the figures was read; `undefined` until all were there once. */
  readonly asOf: Date | undefined;
  /** False once the platform said that speech recognition is not set up. */
  readonly speech: boolean;
  /** The person's rights per table; `undefined` until the platform answered, `null` when it does not say. */
  readonly rights: Readonly<Record<string, readonly string[]>> | null | undefined;
  /** False when the session can neither assign nor list assigned entries (a shared terminal). */
  readonly assignments: boolean;
  /** Filter choices by screen id; a screen without an entry has its start values. In memory only. */
  readonly filters: Readonly<Record<string, FilterValues>>;
  /** Phones: the screens that do not fit into the bar are listed above it. */
  readonly moreOpen: boolean;
  /** Phones: the choice of the automatic refresh is shown. */
  readonly autoOpen: boolean;
}

/**
 * Entries of the navigation bar on phones (ADR-0105). With more screens the
 * last place belongs to "More", so four screens stay in the bar.
 */
export const BAR_PLACES = 5;

/** Choices of the automatic refresh: off, 1, 5 or 15 minutes (S-16 Nr. 3). */
const AUTO_REFRESH = [0, 60, 300, 900] as const;
/** How long an announcement stays in the live region after it was said. */
export const ANNOUNCEMENT_HOLD_MS = 5000;

/**
 * A title in words, each a box of its own on phones: a line of the narrow bar
 * then ends between words, and a word is hyphenated only when it is wider than its place.
 */
function words(title: string): ComponentChild {
  return html`<span class="pb-tab-words">${title.trim().split(/\s+/u).map((word, i) => html`${i === 0 ? "" : " "}<span class="pb-tab-word">${word}</span>`)}</span>`;
}

/** Whether a screen lists assigned entries, which a shared terminal refuses. */
function listsAssignments(screen: Screen): boolean {
  return screen.blocks.some((b) => b.type === "assignments");
}

/** Whether some block of the screen shows figures of a source, or a list of its own, that can be read again. */
function showsSources(screen: Screen): boolean {
  return screen.blocks.some((b) => b.type === "requests" || b.type === "assignments" || (b.type !== "ask" && sourcesOf(b).length > 0));
}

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
    case "assignments":
      return html`<${Assignments} block=${block} env=${env} />`;
    case "requests":
      return block.table === undefined ? html`<${Requests} block=${block} env=${env} />` : html`<${Entries} block=${block} env=${env} />`;
    case "document":
      return html`<${DocumentReader} block=${block} env=${env} />`;
    case "filter":
      return html`<${Filter} block=${block} env=${env} />`;
    case "status":
      return html`<${Status} block=${block} env=${env} />`;
  }
}

class App extends Component<AppProps, AppState> {
  override state: AppState = { screenId: this.props.options.screenId, announcement: "", killed: false, auto: 0, refreshing: false, failed: false, asOf: undefined, speech: true, rights: undefined, assignments: true, filters: {}, moreOpen: false, autoOpen: false };
  private announceTimer: ReturnType<typeof setTimeout> | undefined;
  private autoTimer: ReturnType<typeof setInterval> | undefined;
  private offKilled: (() => void) | undefined;
  /** A refresh is running (`state.refreshing` follows with the next render). */
  private refreshing = false;
  /** An automatic refresh fell due while the page was hidden. */
  private missed = false;
  private listening = false;
  private mounted = false;
  /** Editor mode: id of the block frame that is in the tab order. */
  private focusId: string | undefined;
  /** What the mounted blocks offer to voice commands, by block id. */
  private readonly targets = new Map<string, VoiceTarget>();

  override componentDidMount(): void {
    this.mounted = true;
    document.addEventListener("visibilitychange", this.onVisible);
    void this.watchLoading();
    void this.askForSpeech();
    void this.askForRights();
    this.offKilled = this.props.options.client.on("killed", () => {
      this.setState({ killed: true });
    });
  }

  override componentWillUnmount(): void {
    this.mounted = false;
    document.removeEventListener("visibilitychange", this.onVisible);
    this.offKilled?.();
    if (this.announceTimer !== undefined) clearTimeout(this.announceTimer);
    if (this.autoTimer !== undefined) clearInterval(this.autoTimer);
  }

  private announce(message: string): void {
    // Clear first so that the same text is announced again.
    this.setState({ announcement: "" });
    if (this.announceTimer !== undefined) clearTimeout(this.announceTimer);
    this.announceTimer = undefined;
    if (message === "") return;
    this.announceTimer = setTimeout(() => {
      this.setState({ announcement: message });
      // Said once, then gone: a status such as "the fields are being filled in" must not stay
      // behind for whoever reads the page later. Emptying a polite region announces nothing.
      this.announceTimer = setTimeout(() => {
        this.announceTimer = undefined;
        this.setState({ announcement: "" });
      }, ANNOUNCEMENT_HOLD_MS);
    }, 50);
  }

  /** Asks once whether speech is set up, so that nobody presses a microphone that cannot work. */
  private async askForSpeech(): Promise<void> {
    const { options, screens } = this.props;
    if (options.editor !== undefined || screens.voice === undefined) return;
    try {
      const { speech } = await options.client.app.info();
      if (speech === false && this.mounted) this.setState({ speech: false });
    } catch {
      // Not known: the answer to the first recording tells.
    }
  }

  /**
   * Asks what the person may do, when some screen is only of use with a right
   * or lists assigned entries. Every call is decided by the platform anyway.
   */
  private async askForRights(): Promise<void> {
    const { options, screens } = this.props;
    if (options.editor !== undefined || !screens.screens.some((s) => s.onlyFor !== undefined || listsAssignments(s))) return;
    let rights: AppState["rights"] = null;
    let assignments = true;
    try {
      const info = await options.client.app.info();
      rights = info.tables ?? null;
      assignments = info.assignments !== false;
    } catch {
      // Not known: the screen is shown, and the platform refuses what the person may not do.
    }
    if (this.mounted) this.setState({ rights, assignments });
  }

  /**
   * The screens that are of use to the person; the builder and a platform that names no rights show all.
   * A shared terminal leaves out the screens with assigned entries: it refuses them (ADR-0115).
   */
  private shown(): readonly Screen[] {
    const { options, screens } = this.props;
    const { rights, assignments } = this.state;
    if (options.editor !== undefined) return screens.screens;
    const allowed = rights === null ? screens.screens : screens.screens.filter(({ onlyFor }) => onlyFor === undefined || rights?.[onlyFor.table]?.includes(onlyFor.right) === true);
    if (assignments) return allowed;
    const here = allowed.filter((s) => !listsAssignments(s));
    return here.length > 0 ? here : allowed;
  }

  /** Whether some block shows figures of a source that can be read again. */
  private readsSources(): boolean {
    return this.props.screens.screens.some(showsSources);
  }

  /** Notes when the sources of a screen that has just appeared are there, or that some failed. */
  private async watchLoading(): Promise<void> {
    const { hub } = this.props;
    if (this.props.options.editor !== undefined || !this.readsSources()) return;
    await hub.settled();
    // A refresh that started in the meantime reports for itself.
    if (!this.mounted || this.refreshing || hub !== this.props.hub) return;
    this.setState(hub.complete ? { asOf: hub.oldest, failed: false } : { failed: true });
  }

  /** Reads every source again, without reloading the page (STU-18-A2). Never two at a time. */
  private async refresh(announce: boolean): Promise<void> {
    if (this.refreshing || this.state.killed) return;
    this.refreshing = true;
    this.missed = false;
    this.setState({ refreshing: true });
    const complete = await this.props.hub.refreshAll();
    this.refreshing = false;
    if (!this.mounted) return;
    this.setState(complete ? { refreshing: false, failed: false, asOf: this.props.hub.oldest } : { refreshing: false, failed: true });
    if (announce) this.announce(translator(this.locale())(complete ? "data.refreshed" : "refresh.partly"));
  }

  private onVisible = (): void => {
    if (!document.hidden && this.missed) void this.refresh(false);
  };

  private setAuto(seconds: number): void {
    if (this.autoTimer !== undefined) clearInterval(this.autoTimer);
    this.autoTimer = undefined;
    const allowed = (AUTO_REFRESH as readonly number[]).includes(seconds) ? seconds : 0;
    if (allowed > 0) {
      this.autoTimer = setInterval(() => {
        // Nobody looks at a hidden page: it is read again when it is shown.
        if (document.hidden) this.missed = true;
        else void this.refresh(false);
      }, allowed * 1000);
    }
    this.setState({ auto: allowed });
  }

  /**
   * Refresh, age of the figures and the automatic refresh. On phones it is one
   * line (`blocks.css`, ADR-0105): symbols instead of words, and the choice of
   * the automatic refresh behind a button. A screen without figures has no use for it there.
   */
  private dataBar(t: Translate, env: Env, screen: Screen): ComponentChild {
    if (this.props.options.editor !== undefined || this.props.screens.display !== undefined || !this.readsSources()) return null;
    const { asOf, auto, autoOpen, failed, refreshing } = this.state;
    const id = "pb-data-auto";
    const choice = t(`data.auto.${String(auto)}` as MessageKey);
    return html`<div class=${`pb-data-bar${showsSources(screen) ? "" : " pb-data-idle"}`}>
      <button type="button" class="pb-button pb-data-refresh" aria-disabled=${refreshing ? "true" : undefined} onClick=${() => {
        void this.refresh(true);
      }}><${BarMark} shape="refresh" /><span class="pb-data-word">${t("data.refresh")}</span></button>
      <button type="button" class=${`pb-button pb-data-more${auto > 0 ? " pb-data-on" : ""}`} aria-label=${`${t("data.auto")}: ${choice}`} aria-expanded=${autoOpen ? "true" : "false"} onClick=${() => {
        this.setState({ autoOpen: !autoOpen });
      }}><${BarMark} shape="clock" /></button>
      <div class=${`pb-data-choice${autoOpen ? " pb-data-choice-open" : ""}`}>
      <label for=${id}>${t("data.auto")}</label>
      <select id=${id} class="pb-input pb-data-auto" value=${String(this.state.auto)} onChange=${(event: Event) => {
        this.setAuto(Number((event.currentTarget as HTMLSelectElement).value));
      }}>
        ${AUTO_REFRESH.map((seconds) => html`<option value=${String(seconds)}>${t(`data.auto.${String(seconds)}` as MessageKey)}</option>`)}
      </select>
      </div>
      ${refreshing ? html`<span class="pb-data-state">${t("refresh.running")}</span>` : asOf === undefined ? null : html`<span class="pb-data-state">${t("data.as_of", { time: formatAsOf(asOf.toISOString(), env) })}</span>`}
      ${failed && !refreshing ? html`<span class="pb-data-state pb-data-partly">${t("refresh.partly")}</span>` : null}
    </div>`;
  }

  override componentDidUpdate(previous: AppProps, before: AppState): void {
    if (previous.hub !== this.props.hub) this.setState({ asOf: undefined, failed: false });
    if (previous.hub !== this.props.hub || before.screenId !== this.state.screenId) void this.watchLoading();
    const wanted = this.props.options.screenId;
    if (wanted !== undefined && wanted !== previous.options.screenId && wanted !== this.state.screenId) {
      this.setState({ screenId: wanted });
    }
  }

  private locale(): Locale {
    return this.props.options.locale ?? detectLocale();
  }

  /** Changes the filter choices of a screen; `change` gets the current ones. */
  private setFilters(screen: Screen, change: (current: FilterValues) => FilterValues): void {
    this.setState((state) => ({ filters: { ...state.filters, [screen.id]: change(state.filters[screen.id] ?? startValues(screen)) } }));
  }

  private setFilter(screen: Screen, field: string, value: FilterValue | undefined): void {
    this.setFilters(screen, (current) => {
      const others = Object.fromEntries(Object.entries(current).filter(([name]) => name !== field));
      return value === undefined ? others : { ...others, [field]: value };
    });
  }

  private dispatch(screen: Screen, request: VoiceRequest): VoiceOutcome {
    switch (request.kind) {
      case "screen":
        if (!this.shown().some((s) => s.id === request.screen)) return { status: "no_target" };
        this.choose(request.screen);
        return { status: "done" };
      case "filter": {
        const target = this.shown().find((s) => s.id === (request.screen ?? screen.id));
        if (target === undefined) return { status: "no_target" };
        this.setFilter(target, request.field, request.value);
        if (target.id !== screen.id) this.choose(target.id);
        return { status: "done" };
      }
      case "reset":
        this.setFilters(screen, () => startValues(screen));
        return { status: "done" };
      case "refresh":
        void this.refresh(false);
        return { status: "done" };
      case "read": {
        const target = this.targets.get(request.block);
        if (target?.read === undefined) return { status: "no_target" };
        const text = target.read();
        return text === undefined ? { status: "not_possible" } : { status: "done", text };
      }
      case "fill": {
        const target = this.targets.get(request.block);
        if (target?.fill === undefined) return { status: "no_target" };
        return { status: target.fill(request.column, request.text) ? "done" : "not_possible" };
      }
    }
  }

  private async listen(): Promise<Heard> {
    const { options, screens } = this.props;
    if (options.editor !== undefined) return { status: "failed", error: "voice.preview" };
    // The shell has one dialog; a second button press while it is open changes nothing.
    if (this.listening || this.state.killed) return { status: "nothing" };
    this.listening = true;
    try {
      const { text } = await options.client.media.listen({ language: screens.voice?.language ?? this.locale() });
      return text.trim() === "" ? { status: "nothing" } : { status: "heard", text: text.trim() };
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      if (code === "media_cancelled" || code === "cancelled") return { status: "nothing" };
      if (code === "unsupported" || code === "method_not_allowed") {
        this.setState({ speech: false });
        return { status: "failed", error: "voice.not_set_up" };
      }
      if (isKilled(error)) this.setState({ killed: true });
      return { status: "failed", error: errorKey(error, "voice.failed") };
    } finally {
      this.listening = false;
    }
  }

  private env(t: Translate, screen: Screen): Env {
    const { options, hub, screens } = this.props;
    const values = this.state.filters[screen.id] ?? startValues(screen);
    return {
      screenId: screen.id,
      ...(options.entryId !== undefined && screen.id === (options.screenId ?? screens.screens[0]?.id) ? { entryId: options.entryId } : {}),
      filters: {
        values,
        set: (field, value) => {
          this.setFilter(screen, field, value);
        },
        reset: () => {
          this.setFilters(screen, () => startValues(screen));
        },
        apply: (rows) => applyFilters(rows, values),
      },
      voice: {
        register: (blockId, target) => {
          this.targets.set(blockId, target);
          return () => {
            if (this.targets.get(blockId) === target) this.targets.delete(blockId);
          };
        },
        dispatch: (request) => this.dispatch(screen, request),
        canListen: this.state.speech,
        listen: () => this.listen(),
      },
      hub,
      screens,
      locale: this.locale(),
      t,
      editor: options.editor !== undefined,
      floor: screen.mode === "floor",
      heading: (depth) => headingTag((options.headingOffset ?? 1) + depth),
      modules: options.modules ?? {},
      isKilled: this.state.killed,
      reread: () => {
        void this.watchLoading();
      },
      announce: (message) => {
        this.announce(message);
      },
      killed: () => {
        this.setState({ killed: true });
      },
    };
  }

  private choose(id: string): void {
    this.setState({ screenId: id, moreOpen: false });
    // The bar on phones is always in reach: a new screen starts at its top, not where the last one was left.
    if (this.props.options.editor === undefined && window.scrollY > 0) window.scrollTo(0, 0);
    this.props.options.onScreenChange?.(id);
  }

  /**
   * The screens as tabs; on phones `blocks.css` moves them to the lower edge.
   * The list stays one list in every width: "More" only shows and hides the
   * screens that have no place in the bar.
   */
  private navigation(t: Translate, screen: Screen): ComponentChild {
    const screens = this.shown();
    if (screens.length < 2 || this.props.screens.display !== undefined) return null;
    const inBar = screens.length > BAR_PLACES ? BAR_PLACES - 1 : screens.length;
    const open = this.state.moreOpen;
    const hidden = screens.slice(inBar);
    const close = (event: KeyboardEvent): void => {
      if (event.key !== "Escape" || !open) return;
      event.preventDefault();
      this.setState({ moreOpen: false });
      (event.currentTarget as HTMLElement).querySelector<HTMLElement>(".pb-nav-more")?.focus();
    };
    return html`<nav class=${`pb-nav${open ? " pb-nav-open" : ""}`} aria-label=${t("nav.label")} onKeyDown=${close}>
      <ul>
        ${screens.map(
          (s, i) => html`<li key=${s.id} class=${i < inBar ? undefined : "pb-nav-rest"}>
            <button type="button" class=${`pb-tab${s.id === screen.id ? " pb-tab-active" : ""}`} aria-current=${s.id === screen.id ? "page" : undefined} onClick=${() => {
              this.choose(s.id);
            }}><span class="pb-tab-text">${words(s.title)}</span></button>
          </li>`,
        )}
        ${hidden.length === 0
          ? null
          : html`<li key="pb-more" class="pb-nav-more-item">
              <button type="button" class=${`pb-tab pb-nav-more${hidden.some((s) => s.id === screen.id) ? " pb-tab-active" : ""}`} aria-expanded=${open ? "true" : "false"} onClick=${() => {
                this.setState({ moreOpen: !open });
              }}><span class="pb-tab-text">${t("nav.more")}</span></button>
            </li>`}
      </ul>
    </nav>`;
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
    const visible = this.shown();
    const screen = visible.find((s) => s.id === this.state.screenId) ?? visible[0];
    if (this.state.rights === undefined && this.props.options.editor === undefined && screens.screens.some((s) => s.id === this.state.screenId && s.onlyFor !== undefined)) {
      // Asked for a screen that may not be for this person: neither it nor another one before that is known.
      return html`<div class="pb-app" lang=${this.locale()}><p class="pb-state" role="status">${t("loading")}</p></div>`;
    }
    if (screen === undefined) {
      return html`<div class="pb-app"><p class="pb-state pb-state-error" role="alert">${t("error.no_screen")}</p></div>`;
    }
    const floor = screen.mode === "floor";
    const env = this.env(t, screen);
    const editor = this.props.options.editor;
    const display = screens.display;
    // The one block frame in the tab order: the selected one, else the first.
    this.focusId = editor?.selected !== undefined && screen.blocks.some((b) => b.id === editor.selected) ? editor.selected : screen.blocks[0]?.id;
    const classes = ["pb-app", floor ? "pb-floor" : "", display === undefined ? "" : "pb-display", this.props.options.editor === undefined ? "" : "pb-editor"].filter((c) => c !== "").join(" ");
    return html`<div class=${classes} lang=${this.locale()}>
      <header class="pb-header">
        <${env.heading(0)} class="pb-title">${screen.title}<//>
        ${this.navigation(t, screen)}
      </header>
      ${this.dataBar(t, env, screen)}
      ${display !== undefined
        ? html`<${DisplayBar} display=${display} env=${env} still=${editor !== undefined} asOf=${this.state.asOf} failed=${this.state.failed} show=${(id: string) => {
            this.choose(id);
          }} refresh=${() => {
            void this.refresh(false);
          }} />`
        : null}
      ${screens.voice !== undefined && (editor === undefined || editor.interactive === true)
        ? html`<${VoiceBar} voice=${screens.voice} env=${editor === undefined ? env : { ...env, voice: { ...env.voice, canListen: false } }} />`
        : null}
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
