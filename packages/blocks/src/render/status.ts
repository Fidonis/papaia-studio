/**
 * Status block: entries of a source with a state each. The first rule that
 * matches decides; every state is a text with a shape of its own, and what
 * needs attention comes first.
 */
import type { ComponentChild } from "preact";

import type { StoreFigureGroup } from "@papaia-studio/sdk";

import type { StatusBlock, StatusRule, StatusTone, Table } from "../types.js";
import { cellText, html, tableOfSource, uid, type Env } from "./env.js";
import { formatNumber, toNumber, type DataRow, type Value } from "./format.js";
import { ToneMark } from "./marks.js";
import { Empty, SourceBlock, type SourceState } from "./source-block.js";
import { columnOf, isGroupable, MAX_GROUPS, question, type Choice, type Questions } from "./whole.js";

const DEFAULT_LIMIT = 20;
const ORDER: readonly StatusTone[] = ["bad", "warn", "neutral", "good"];

function matches(cell: Value, rule: StatusRule): boolean {
  if (rule.op === "eq" && typeof rule.value !== "number") {
    return (typeof cell === "string" || typeof cell === "number" || typeof cell === "boolean") && String(cell) === String(rule.value);
  }
  const value = toNumber(cell);
  const bound = typeof rule.value === "number" ? rule.value : undefined;
  if (value === undefined || bound === undefined) return false;
  switch (rule.op) {
    case "eq":
      return value === bound;
    case "gte":
      return value >= bound;
    case "lte":
      return value <= bound;
    case "gt":
      return value > bound;
    case "lt":
      return value < bound;
  }
}

export interface Entry {
  readonly label: string;
  /** Empty when the text of the rule already names the value. */
  readonly value: string;
  readonly tone: StatusTone;
  readonly text: string;
}

/** What comes first within a state: large values where the rules look for large ones, small ones where they look for small ones. */
export type OrderWithin = "high" | "low" | "source";

export function orderWithin(block: StatusBlock): OrderWithin {
  const worst = [...block.rules].sort(byUrgency).find((rule) => rule.op !== "eq");
  return worst === undefined ? "source" : worst.op === "gte" || worst.op === "gt" ? "high" : "low";
}

/** The state of a value: the first rule that matches, else that there is none. */
function stateOf(block: StatusBlock, value: Value, t: Env["t"]): { rule: StatusRule | undefined; tone: StatusTone; text: string } {
  const rule = block.rules.find((r) => matches(value, r));
  const empty = value === null || value === undefined || value === "";
  return { rule, tone: rule?.tone ?? "neutral", text: rule?.text ?? t(empty ? "status.no_value" : "status.none") };
}

const byUrgency = (a: { readonly tone: StatusTone }, b: { readonly tone: StatusTone }): number => ORDER.indexOf(a.tone) - ORDER.indexOf(b.tone);

/** Every entry with its state, the most urgent state first, within a state by `orderWithin`; entries without a number come last. */
export function statusEntries(block: StatusBlock, rows: readonly DataRow[], env: Pick<Env, "screens" | "locale" | "t">): Entry[] {
  const columns = tableOfSource(env.screens, block.source)?.columns;
  const text = (row: DataRow, field: string): string => cellText(env, field, row[field], columns?.find((c) => c.name === field)?.type);
  const order = orderWithin(block);
  const byValue = (a: number | undefined, b: number | undefined): number => {
    if (order === "source" || a === b) return 0;
    if (a === undefined || b === undefined) return a === undefined ? 1 : -1;
    return order === "high" ? b - a : a - b;
  };
  return rows
    .map((row) => {
      const { rule, tone, text: state } = stateOf(block, row[block.valueField], env.t);
      return {
        number: toNumber(row[block.valueField]),
        tone,
        entry: {
          label: text(row, block.labelField) || env.t("chart.empty_label"),
          value: rule?.op === "eq" ? "" : text(row, block.valueField),
          tone,
          text: state,
        },
      };
    })
    .sort((a, b) => byUrgency(a, b) || byValue(a.number, b.number))
    .map(({ entry }) => entry);
}

interface Count {
  readonly tone: StatusTone;
  readonly text: string;
  readonly count: number;
}

/** How many entries have which state, in the order of the entries. */
function counts(entries: readonly { readonly tone: StatusTone; readonly text: string; readonly count?: number }[]): Count[] {
  const found = new Map<string, Count>();
  for (const { tone, text, count = 1 } of entries) {
    const key = JSON.stringify([tone, text]);
    found.set(key, { tone, text, count: (found.get(key)?.count ?? 0) + count });
  }
  return [...found.values()];
}

/** How many entries of a whole table have which state, from its groups of the value. */
export function groupCounts(block: StatusBlock, groups: readonly StoreFigureGroup[], t: Env["t"]): Count[] {
  return counts(groups.map(({ keys, rows }) => ({ ...stateOf(block, keys[0], t), count: rows })).sort(byUrgency));
}

export class Status extends SourceBlock<StatusBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly titleId = uid("status-list");
  private unregister: (() => void) | undefined;

  override componentDidMount(): void {
    super.componentDidMount();
    this.unregister = this.props.env.voice.register(this.props.block.id, { read: () => this.read() });
  }

  override componentWillUnmount(): void {
    super.componentWillUnmount();
    this.unregister?.();
  }

  protected override questions(table: Table, choice: Choice): Questions | undefined {
    const { valueField } = this.props.block;
    return isGroupable(columnOf(table, valueField)) ? { states: question(choice.where, undefined, [{ column: valueField }], MAX_GROUPS) } : undefined;
  }

  /** The states of the whole table; `undefined` when there are too many values to know them all. */
  private states(): { readonly counts: readonly Count[]; readonly total: number } | undefined {
    const states = this.whole()?.results["states"];
    if (states === undefined || states.truncated) return undefined;
    return { counts: groupCounts(this.props.block, states.groups, this.props.env.t), total: states.total.rows };
  }

  protected override incomplete(): boolean {
    return this.states() === undefined && super.incomplete();
  }

  private title(): string {
    const { block, env } = this.props;
    return block.title ?? tableOfSource(env.screens, block.source)?.label ?? env.t("editor.kind.status");
  }

  private read(): string | undefined {
    if (this.state.status !== "ready" || this.waiting()) return undefined;
    const { block, env } = this.props;
    const summary = (this.states()?.counts ?? counts(statusEntries(block, this.filtered().rows, env))).map(({ text, count }) => env.t("status.read_part", { text, count }));
    const said = env.t("status.read", { title: this.title(), summary: summary.length === 0 ? env.t("empty.rows").replace(/\.$/u, "") : summary.join(", ") });
    return this.incomplete() ? `${said} ${this.cutText()}` : said;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { rows, ignored } = this.filtered();
    const entries = statusEntries(block, rows, env);
    const shown = entries.slice(0, block.limit ?? DEFAULT_LIMIT);
    const states = this.states();
    const order = env.t(`status.order.${orderWithin(block)}`);
    const whole = states !== undefined && states.total > entries.length ? states : undefined;
    const number = (n: number): string => (n > 999 ? formatNumber(n, env.locale) : String(n));
    const more =
      whole !== undefined
        ? [env.t("status.part", { shown: shown.length, count: number(entries.length), total: number(whole.total), order })]
        : shown.length < entries.length
          ? [env.t("status.shown", { shown: shown.length, total: entries.length, order })]
          : [];
    const body =
      this.stateView() ??
      (entries.length === 0
        ? html`<${Empty} text=${env.t(this.state.rows.length === 0 ? "empty.rows" : "empty.filter")} />`
        : html`<ul class="pb-state-counts">
              ${(states?.counts ?? counts(entries)).map(({ tone, text, count }) => html`<li key=${`${tone}-${text}`}><${ToneMark} tone=${tone} />${env.t("status.read_part", { text, count })}</li>`)}
            </ul>
            <ul class="pb-states">
              ${shown.map(
                (entry) => html`<li class="pb-states-item">
                  <span class="pb-states-label">${entry.label}</span>
                  ${entry.value === "" ? null : html`<span class="pb-states-value">${entry.value}</span>`}
                  <span class="pb-states-text"><${ToneMark} tone=${entry.tone} />${entry.text}</span>
                </li>`,
              )}
            </ul>`);
    return html`<section class="pb-card pb-status-block" aria-labelledby=${this.titleId}>
      <${env.heading(1)} class="pb-card-title" id=${this.titleId}>${this.title()}<//>
      ${body}
      ${this.notes(ignored, more)}
      ${this.dataFacts()}
    </section>`;
  }
}
