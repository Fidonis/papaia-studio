/** Bar of a display app: rotation, clock, time of the figures and what is wrong with them (ADR-0089). */
import { Component, type ComponentChild } from "preact";

import type { Display } from "../types.js";
import { html, type Env } from "./env.js";
import { localeTag } from "./i18n.js";

export interface DisplayBarProps {
  readonly display: Display;
  readonly env: Env;
  /** Builder preview: looks like the display, but does not rotate, refresh or take keys. */
  readonly still?: boolean;
  /** Moment the figures were last read completely; `undefined` before the first time. */
  readonly asOf: Date | undefined;
  /** The last refresh did not bring every figure. */
  readonly failed: boolean;
  /** Shows another screen (rotation, arrow keys). */
  readonly show: (screenId: string) => void;
  /** Reads every source again (`display.refreshSeconds`). */
  readonly refresh: () => void;
}

interface State {
  readonly now: number;
  readonly playing: boolean;
  readonly online: boolean;
}

const TICK_MS = 1000;
const DEFAULT_REFRESH_SECONDS = 300;
/** After a failure the next attempt comes sooner than the usual refresh. */
const RETRY_SECONDS = 60;
/** Time a refresh may take before the figures count as old. */
const GRACE_SECONDS = 60;

function reducedMotion(): boolean {
  return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Keys pressed in a control that uses the arrows itself. */
function usesArrows(target: EventTarget | null): boolean {
  return target instanceof Element && target.closest("input, select, textarea, [contenteditable], .pb-table-wrap") !== null;
}

export class DisplayBar extends Component<DisplayBarProps, State> {
  override state: State = { now: Date.now(), playing: this.props.still !== true && this.props.display.rotateSeconds !== undefined && !reducedMotion(), online: navigator.onLine };
  private ticker: ReturnType<typeof setInterval> | undefined;
  /** Start of the time the current screen has been shown. */
  private shownAt = Date.now();
  /** Last attempt to read the figures; the blocks read them once when they appear. */
  private triedAt = Date.now();

  override componentDidMount(): void {
    if (this.props.still === true) return;
    this.ticker = setInterval(this.tick, TICK_MS);
    document.addEventListener("keydown", this.onKey);
    document.addEventListener("visibilitychange", this.tick);
    window.addEventListener("online", this.onNetwork);
    window.addEventListener("offline", this.onNetwork);
  }

  override componentDidUpdate(previous: DisplayBarProps): void {
    if (previous.env.screenId !== this.props.env.screenId) this.shownAt = Date.now();
  }

  override componentWillUnmount(): void {
    if (this.ticker !== undefined) clearInterval(this.ticker);
    document.removeEventListener("keydown", this.onKey);
    document.removeEventListener("visibilitychange", this.tick);
    window.removeEventListener("online", this.onNetwork);
    window.removeEventListener("offline", this.onNetwork);
  }

  private refreshSeconds(): number {
    const wanted = this.props.display.refreshSeconds ?? DEFAULT_REFRESH_SECONDS;
    return this.props.failed ? Math.min(wanted, RETRY_SECONDS) : wanted;
  }

  /**
   * One clock drives everything, compared with the time of day: after sleep or
   * a throttled background tab the figures are read at once.
   */
  private tick = (): void => {
    if (document.hidden) return;
    const now = Date.now();
    // The device clock was set back: start counting again.
    this.shownAt = Math.min(this.shownAt, now);
    this.triedAt = Math.min(this.triedAt, now);
    this.setState({ now });
    if (this.props.env.isKilled) return;
    if (this.state.online && now - this.triedAt >= this.refreshSeconds() * 1000) this.refresh();
    const { rotateSeconds } = this.props.display;
    if (rotateSeconds !== undefined && this.state.playing && now - this.shownAt >= rotateSeconds * 1000 && !this.inUse()) this.step(1);
  };

  private refresh(): void {
    this.triedAt = Date.now();
    this.props.refresh();
  }

  /** Someone has the keyboard focus inside the shown screen: it stays. */
  private inUse(): boolean {
    const focused = document.activeElement;
    return focused !== null && focused.closest(".pb-grid") !== null;
  }

  private onNetwork = (): void => {
    const online = navigator.onLine;
    this.setState({ online });
    if (online && !this.props.env.isKilled) this.refresh();
  };

  private onKey = (event: KeyboardEvent): void => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || usesArrows(event.target)) return;
    if (this.props.env.screens.screens.length < 2) return;
    if (event.key === "ArrowRight") this.turn(1);
    else if (event.key === "ArrowLeft") this.turn(-1);
    else return;
    event.preventDefault();
  };

  private step(by: 1 | -1): string | undefined {
    const { screens } = this.props.env.screens;
    const index = screens.findIndex((s) => s.id === this.props.env.screenId);
    const next = screens[(index + by + screens.length) % screens.length];
    this.shownAt = Date.now();
    if (next === undefined || next.id === this.props.env.screenId) return undefined;
    this.props.show(next.id);
    return next.title;
  }

  /** Changed by a person: say where they are now. The rotation stays silent. */
  private turn(by: 1 | -1): void {
    const title = this.step(by);
    if (title !== undefined) this.props.env.announce(title);
  }

  private toggle = (): void => {
    this.shownAt = Date.now();
    this.setState((state) => ({ playing: !state.playing }));
  };

  /** What is wrong with the figures; `undefined` while they are current. */
  private problem(): string | undefined {
    const { env, asOf, failed, still } = this.props;
    if (still === true) return undefined;
    const { now, online } = this.state;
    const wanted = this.props.display.refreshSeconds ?? DEFAULT_REFRESH_SECONDS;
    const old = asOf !== undefined && now - asOf.getTime() > (wanted + GRACE_SECONDS) * 1000;
    if (!failed && online && !old) return undefined;
    const state = asOf === undefined ? env.t("display.never") : env.t("display.stale", { time: this.moment(asOf) });
    return `${online ? "" : `${env.t("display.offline")} `}${state} ${env.t("display.retry")}`;
  }

  /** Time of day, with the date when it is not today. */
  private moment(value: Date): string {
    const today = value.toDateString() === new Date(this.state.now).toDateString();
    return new Intl.DateTimeFormat(localeTag(this.props.env.locale), today ? { timeStyle: "short" } : { dateStyle: "medium", timeStyle: "short" }).format(value);
  }

  override render(): ComponentChild {
    const { display, env, still } = this.props;
    // Sample rows are always of now.
    const asOf = still === true ? new Date(this.state.now) : this.props.asOf;
    const { now, playing } = this.state;
    const { t } = env;
    const { screens } = env.screens;
    const problem = env.isKilled ? undefined : this.problem();
    const index = screens.findIndex((s) => s.id === env.screenId);
    const clock = new Date(now);
    const format = (options: Intl.DateTimeFormatOptions): string => new Intl.DateTimeFormat(localeTag(env.locale), options).format(clock);
    return html`<section class="pb-display-bar" aria-label=${t("display.title")}>
      ${screens.length < 2
        ? null
        : html`<div class="pb-display-controls">
            <button type="button" class="pb-button" aria-label=${t("display.previous")} onClick=${() => {
              this.turn(-1);
            }}><span aria-hidden="true">←</span></button>
            <span class="pb-display-position">${t("display.position", { n: index + 1, count: screens.length })}</span>
            <button type="button" class="pb-button" aria-label=${t("display.next")} onClick=${() => {
              this.turn(1);
            }}><span aria-hidden="true">→</span></button>
            ${display.rotateSeconds === undefined || still === true ? null : html`<button type="button" class="pb-button" onClick=${this.toggle}>${t(playing ? "display.pause" : "display.play")}</button>`}
          </div>`}
      <div class="pb-display-times">
        ${asOf === undefined ? null : html`<span class="pb-display-as-of">${t("data.as_of", { time: this.moment(asOf) })}</span>`}
        ${display.clock === false
          ? null
          : html`<span class="pb-display-clock"><span class="pb-display-date">${format({ weekday: "long", day: "numeric", month: "long" })}</span> <span class="pb-display-time">${format({ hour: "2-digit", minute: "2-digit" })}</span></span>`}
      </div>
      <div class="pb-display-problem" role="alert">${problem === undefined ? null : html`<p><span aria-hidden="true">⚠ </span>${problem}</p>`}</div>
    </section>`;
  }
}
