/** Base class of blocks that read a source (kpi, chart, table) and the shared states. */
import type { DataMetricResult } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import { measureColumn } from "./combine.js";
import { DataFacts, formatAsOf } from "./data-facts.js";
import type { Table } from "../types.js";
import { html, tableOfSource, type Env, type FilteredRows } from "./env.js";
import { filterLabel } from "./filter.js";
import { errorKey, formatNumber, isKilled, type DataRow } from "./format.js";
import type { LoadedRows } from "./hub.js";
import type { MessageKey } from "./i18n.js";
import { ToneMark } from "./marks.js";
import { isoDay } from "./periods.js";
import { chosen, type Choice, type Questions, type Whole } from "./whole.js";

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
  /** What the platform said about the whole of a table that is longer than what was loaded. */
  readonly whole?: Whole | undefined;
  /** The choices and the definition `whole` stands for, also when there was no answer. */
  readonly wholeKey?: string | undefined;
}

/** How long a text for searching rests before the platform is asked. */
const TYPING_MS = 300;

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
  /** Rows are being read; the choices are looked at again when they are there. */
  private loading = false;
  private askedKey: string | undefined;
  private askedSearch = "[]";
  private typing: ReturnType<typeof setTimeout> | undefined;
  /** Whether the block shows entries, so that a choice has to find old ones too. */
  protected readonly lists: boolean = true;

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
      return;
    }
    this.follow();
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    this.outdate();
  }

  /** The answer of a load that is still running no longer counts. */
  protected outdate(): void {
    this.generation += 1;
    this.loading = false;
    if (this.typing !== undefined) clearTimeout(this.typing);
  }

  /**
   * What the block wants to know about the whole table under `choice`; nothing
   * by default. `undefined` when the platform cannot answer it.
   */
  protected questions?(table: Table, choice: Choice, now: Date): Questions | undefined;

  /** "Now" for questions: the moment the rows were read, so that blocks ask the same and share the answer. */
  private now(): Date {
    const today = new Date();
    const read = this.props.env.hub.readAt(this.props.block.source);
    return read !== undefined && isoDay(read) === isoDay(today) ? read : today;
  }

  /** The table behind the block when it holds more entries than were loaded. */
  private longTable(cut: boolean | undefined = this.state.cut): Table | undefined {
    return cut === true ? tableOfSource(this.props.env.screens, this.props.block.source) : undefined;
  }

  private choice(table: Table): Choice | undefined {
    return chosen(this.props.env.filters.values, table, new Date());
  }

  private keyOf(table: Table): string {
    return JSON.stringify([this.choice(table)?.where ?? null, this.props.block, table, isoDay(new Date())]);
  }

  private searchText(): string {
    return JSON.stringify(Object.entries(this.props.env.filters.values).filter(([, value]) => value.kind === "search"));
  }

  /** Never rejects: without an answer the block stays with the loaded entries and says so. */
  private async ask(table: Table): Promise<Whole | undefined> {
    const { hub } = this.props.env;
    const now = this.now();
    const choice = chosen(this.props.env.filters.values, table, now);
    const questions = choice === undefined ? undefined : this.questions === undefined ? {} : this.questions(table, choice, now);
    if (choice === undefined || questions === undefined) return undefined;
    const names = Object.keys(questions);
    const searched = this.lists && Object.keys(choice.where).length > 0;
    if (names.length === 0 && !searched) return undefined;
    try {
      const [results, rows] = await Promise.all([
        names.length === 0 ? [] : hub.figures(table.name, Object.values(questions)),
        searched ? hub.matching(table.name, choice.where) : undefined,
      ]);
      return { where: choice.where, now, results: Object.fromEntries(names.map((name, i) => [name, results[i]])), rows };
    } catch (error) {
      if (isKilled(error)) this.props.env.killed();
      return undefined;
    }
  }

  /** Asks again when the choices, the definition or the day changed. */
  private follow(): void {
    const table = this.state.status === "ready" && !this.loading ? this.longTable() : undefined;
    if (table === undefined) return;
    const key = this.keyOf(table);
    if (key === this.askedKey) return;
    const search = this.searchText();
    const typed = search !== this.askedSearch;
    this.askedKey = key;
    this.askedSearch = search;
    const generation = ++this.generation;
    const run = (): void => {
      void this.ask(table).then((whole) => {
        if (generation === this.generation) this.setState({ whole, wholeKey: key } as Partial<SourceState & S>);
      });
    };
    if (this.typing !== undefined) clearTimeout(this.typing);
    if (typed) this.typing = setTimeout(run, TYPING_MS);
    else run();
  }

  /** The answer about the whole table, while the present choice can be answered at all. */
  protected whole(): Whole | undefined {
    const table = this.state.whole === undefined ? undefined : this.longTable();
    return table === undefined || this.choice(table) === undefined ? undefined : this.state.whole;
  }

  /** The answer to the present choice is still on its way; until then the block shows the one before. */
  protected waiting(): boolean {
    const table = this.state.status === "ready" ? this.longTable() : undefined;
    return table !== undefined && this.choice(table) !== undefined && this.keyOf(table) !== this.state.wholeKey;
  }

  /** Whether entries are missing in what the block shows. */
  protected incomplete(): boolean {
    return (this.whole()?.rows ?? this.state).cut === true;
  }

  /** Loads the rows; `showLoading` false keeps the old rows visible during a refresh. */
  protected load(showLoading: boolean): void {
    const { hub } = this.props.env;
    const id = this.props.block.source;
    this.loadedKey = `${id}|${hub.sourceKey(id)}`;
    this.outdate();
    this.loading = true;
    const { generation } = this;
    if (showLoading) {
      this.setState({ status: "loading", error: undefined } as Partial<SourceState & S>);
    }
    const show = ({ rows, cut, unclear, smallGroups, asOf, meta }: LoadedRows, whole: Whole | undefined, wholeKey: string | undefined): void => {
      if (generation !== this.generation) return;
      this.loading = false;
      this.setState({ status: "ready", rows, error: undefined, meta, cut, unclear, smallGroups, asOf, whole, wholeKey } as Partial<SourceState & S>);
    };
    hub.load(id).then(
      (loaded) => {
        if (generation !== this.generation) return;
        const table = this.longTable(loaded.cut);
        if (table === undefined) {
          show(loaded, undefined, undefined);
          return;
        }
        // Rows and figures appear together, never one of them alone.
        const key = this.keyOf(table);
        this.askedKey = key;
        this.askedSearch = this.searchText();
        void this.ask(table).then((whole) => {
          show(loaded, whole, key);
        });
      },
      (error: unknown) => {
        if (generation !== this.generation) return;
        this.loading = false;
        if (isKilled(error)) this.props.env.killed();
        // No old figures stay visible next to a failure (STU-18-A5).
        this.setState({ status: "error", rows: [], meta: undefined, cut: undefined, unclear: undefined, smallGroups: undefined, asOf: undefined, whole: undefined, wholeKey: undefined, error: errorKey(error, "error.load") } as Partial<SourceState & S>);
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
    return env.t("note.cut", { count: formatNumber((this.whole()?.rows ?? this.state).rows.length, env.locale) });
  }

  /** The rows after the filters of the screen: the loaded ones, or those the platform found in the whole table. */
  protected filtered(): FilteredRows {
    const whole = this.whole();
    if (whole === undefined) return this.props.env.filters.apply(this.state.rows);
    const table = this.longTable();
    return { rows: whole.rows?.rows ?? this.state.rows, ignored: (table === undefined ? undefined : this.choice(table)?.ignored) ?? [] };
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
    const incomplete = this.incomplete();
    const wait = this.waiting() ? html`<${Loading} env=${env} />` : null;
    if (plain.length === 0 && !incomplete) return wait;
    return html`${wait}<ul class="pb-notes">
      ${incomplete
        ? html`<li class="pb-note-cut" key="cut"><${ToneMark} tone="warn" />${this.cutText()}</li>`
        : null}
      ${plain.map((text) => html`<li key=${text}>${text}</li>`)}
    </ul>`;
  }
}
