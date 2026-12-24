/** Base class of blocks that read a source (kpi, chart, table) and the shared states. */
import type { DataMetricResult } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import { measureColumn } from "./combine.js";
import { DataFacts, formatAsOf } from "./data-facts.js";
import type { Env, FilteredRows } from "./env.js";
import { html } from "./env.js";
import { filterLabel } from "./filter.js";
import { errorKey, formatNumber, isKilled, type DataRow } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { ToneMark } from "./marks.js";

export interface SourceProps<B> {
  readonly block: B;
  readonly env: Env;
}

export interface SourceState {
  readonly status: "loading" | "ready" | "error";
  readonly rows: readonly DataRow[];
  readonly error: MessageKey | undefined;
  /** Data's answer for a `data` source (time, class, review status); only in memory. */
  readonly meta?: DataMetricResult | undefined;
  /** The source has more rows than were loaded. */
  readonly cut?: boolean | undefined;
  /** The only row is an answer with several lists. */
  readonly unclear?: boolean | undefined;
  /** The source leaves out groups below a minimum size. */
  readonly smallGroups?: boolean | undefined;
  /** Time of the file behind the rows, when the platform named one. */
  readonly asOf?: string | undefined;
}

/** Failures after which trying again cannot bring figures: a decision, not an outage. */
const FINAL: ReadonlySet<MessageKey> = new Set<MessageKey>(["error.data_metric", "error.data_withdrawn", "error.data_refused", "error.data_selection"]);

/** Name of the measure column of a Data answer (`value`). */
export function measureOf(meta: DataMetricResult | undefined): string | undefined {
  return measureColumn(meta)?.name;
}

export function Loading({ env }: { env: Env }): ComponentChild {
  return html`<p class="pb-state pb-state-loading"><span class="pb-spinner" aria-hidden="true"></span>${env.t("loading")}</p>`;
}

export function Failure({ env, error, retry }: { env: Env; error: MessageKey; retry?: () => void }): ComponentChild {
  return html`<div class="pb-state pb-state-error" role="alert">
    <p>${env.t(error)}</p>
    ${retry === undefined ? null : html`<button type="button" class="pb-button" onClick=${retry}>${env.locale === "de" ? "Erneut versuchen" : "Try again"}</button>`}
  </div>`;
}

export function Empty({ text }: { text: string }): ComponentChild {
  return html`<p class="pb-state pb-state-empty">${text}</p>`;
}

// S is the extra state of a subclass (the table keeps search, sort and paging there).
// eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
export abstract class SourceBlock<B extends { source: string }, S = object> extends Component<SourceProps<B>, SourceState & S> {
  private unsubscribe: (() => void) | undefined;
  private loadedKey = "";
  private generation = 0;

  override componentDidMount(): void {
    this.unsubscribe = this.props.env.hub.subscribe((changed) => {
      if (this.props.env.hub.concerns(this.props.block.source, changed)) this.reload();
    });
    this.load(true);
  }

  override componentDidUpdate(): void {
    const key = `${this.props.block.source}|${this.props.env.hub.sourceKey(this.props.block.source)}`;
    if (key !== this.loadedKey) {
      this.load(true);
    }
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    this.outdate();
  }

  /** The answer of a load that is still running no longer counts. */
  protected outdate(): void {
    this.generation += 1;
  }

  /** Loads the rows; `showLoading` false keeps the old rows visible during a refresh. */
  protected load(showLoading: boolean): void {
    const { hub } = this.props.env;
    const id = this.props.block.source;
    this.loadedKey = `${id}|${hub.sourceKey(id)}`;
    const generation = ++this.generation;
    if (showLoading) {
      this.setState({ status: "loading", error: undefined } as Partial<SourceState & S>);
    }
    hub.load(id).then(
      ({ rows, cut, unclear, smallGroups, asOf, meta }) => {
        if (generation === this.generation) this.setState({ status: "ready", rows, error: undefined, meta, cut, unclear, smallGroups, asOf } as Partial<SourceState & S>);
      },
      (error: unknown) => {
        if (generation !== this.generation) return;
        if (isKilled(error)) this.props.env.killed();
        // No old figures stay visible next to a failure (STU-18-A5).
        this.setState({ status: "error", rows: [], meta: undefined, cut: undefined, unclear: undefined, smallGroups: undefined, asOf: undefined, error: errorKey(error, "error.load") } as Partial<SourceState & S>);
      },
    );
  }

  /** The rows behind the block may have changed; a block with a search of its own repeats that instead. */
  protected reload(): void {
    this.load(false);
  }

  protected retry = (): void => {
    this.load(true);
    this.props.env.reread();
  };

  /** Loading and error states; `undefined` once rows are there. */
  protected stateView(): ComponentChild | undefined {
    const { env } = this.props;
    if (this.state.status === "loading") return html`<${Loading} env=${env} />`;
    if (this.state.status === "error") {
      const error = this.state.error ?? "error.load";
      return html`<${Failure} env=${env} error=${error} retry=${FINAL.has(error) ? undefined : this.retry} />`;
    }
    return undefined;
  }

  /** Time, data class, review status and versions of Data figures; nothing for other sources. */
  protected dataFacts(): ComponentChild {
    const meta = this.state.meta;
    return meta === undefined || this.state.status !== "ready" ? null : html`<${DataFacts} meta=${meta} env=${this.props.env} />`;
  }

  /** Says that rows are missing. */
  protected cutText(): string {
    const { env } = this.props;
    return env.t("note.cut", { count: formatNumber(this.state.rows.length, env.locale) });
  }

  /** The loaded rows after the filters of the screen. */
  protected filtered(): FilteredRows {
    return this.props.env.filters.apply(this.state.rows);
  }

  /**
   * What the reader has to know about the figures: rows are missing, a filter
   * does not apply, the file behind them has its own time. `more` are texts of
   * the block itself.
   */
  protected notes(ignored: readonly string[] = [], more: readonly string[] = []): ComponentChild {
    if (this.state.status !== "ready") return null;
    const { env } = this.props;
    const plain = [
      ...more,
      ...(this.state.unclear === true ? [env.t("note.unclear")] : []),
      ...(this.state.smallGroups === true ? [env.t("note.small_groups")] : []),
      ...(this.filtered().partMonths === true ? [env.t("note.part_months")] : []),
      ...(ignored.length === 0 ? [] : [env.t("note.not_filtered", { fields: ignored.map((field) => filterLabel(env, field)).join(", ") })]),
      ...(this.state.asOf === undefined ? [] : [env.t("data.as_of", { time: formatAsOf(this.state.asOf, env) })]),
    ];
    if (plain.length === 0 && this.state.cut !== true) return null;
    return html`<ul class="pb-notes">
      ${this.state.cut === true
        ? html`<li class="pb-note-cut" key="cut"><${ToneMark} tone="warn" />${this.cutText()}</li>`
        : null}
      ${plain.map((text) => html`<li key=${text}>${text}</li>`)}
    </ul>`;
  }
}
