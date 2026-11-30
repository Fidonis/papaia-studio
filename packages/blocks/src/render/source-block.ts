/** Base class of blocks that read a source (kpi, chart, table) and the shared states. */
import type { DataMetricResult } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import { DataFacts } from "./data-facts.js";
import type { Env } from "./env.js";
import { html } from "./env.js";
import { errorKey, isKilled, type DataRow } from "./format.js";
import { DATA_REFRESH } from "./hub.js";
import type { MessageKey } from "./i18n.js";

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
}

/** Failures after which trying again cannot bring figures: a decision, not an outage. */
const FINAL: ReadonlySet<MessageKey> = new Set<MessageKey>(["error.data_metric", "error.data_withdrawn", "error.data_refused"]);

/** Name of the measure column of a Data answer (`value`). */
export function measureOf(meta: DataMetricResult | undefined): string | undefined {
  return meta?.columns.find((c) => c.role === "measure")?.name;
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
    this.unsubscribe = this.props.env.hub.subscribe((table) => {
      const { hub } = this.props.env;
      const id = this.props.block.source;
      if (table === DATA_REFRESH ? hub.source(id)?.kind === "data" : hub.tableOf(id) === table) {
        this.load(false);
      }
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
    const loaded: Promise<{ rows: readonly DataRow[]; meta?: DataMetricResult }> =
      hub.source(id)?.kind === "data" ? hub.metric(id).then((meta) => ({ rows: meta.rows as DataRow[], meta })) : hub.rows(id).then((rows) => ({ rows }));
    loaded.then(
      ({ rows, meta }) => {
        if (generation === this.generation) this.setState({ status: "ready", rows, error: undefined, meta } as Partial<SourceState & S>);
      },
      (error: unknown) => {
        if (generation !== this.generation) return;
        if (isKilled(error)) this.props.env.killed();
        // No old figures stay visible next to a failure (STU-18-A5).
        this.setState({ status: "error", rows: [], meta: undefined, error: errorKey(error, "error.load") } as Partial<SourceState & S>);
      },
    );
  }

  protected retry = (): void => {
    this.load(true);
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
}
