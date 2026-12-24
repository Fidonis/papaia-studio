/**
 * Status block: entries of a source with a state each. The first rule that
 * matches decides; every state is a text with a shape of its own, and what
 * needs attention comes first.
 */
import type { ComponentChild } from "preact";

import type { StatusBlock, StatusRule, StatusTone } from "../types.js";
import { cellText, html, tableOfSource, uid, type Env } from "./env.js";
import { toNumber, type DataRow, type Value } from "./format.js";
import { ToneMark } from "./marks.js";
import { Empty, SourceBlock, type SourceState } from "./source-block.js";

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

/** Every entry with its state, the most urgent first, else in the order of the source. */
export function statusEntries(block: StatusBlock, rows: readonly DataRow[], env: Pick<Env, "screens" | "locale" | "t">): Entry[] {
  const columns = tableOfSource(env.screens, block.source)?.columns;
  const text = (row: DataRow, field: string): string => cellText(env, field, row[field], columns?.find((c) => c.name === field)?.type);
  return rows
    .map((row) => {
      const rule = block.rules.find((r) => matches(row[block.valueField], r));
      const value = text(row, block.valueField);
      return {
        label: text(row, block.labelField) || env.t("chart.empty_label"),
        value: rule?.op === "eq" ? "" : value,
        tone: rule?.tone ?? ("neutral" as const),
        text: rule?.text ?? env.t(value === "" ? "status.no_value" : "status.none"),
      };
    })
    .sort((a, b) => ORDER.indexOf(a.tone) - ORDER.indexOf(b.tone));
}

/** How many entries have which state, in the order of the entries. */
function counts(entries: readonly Entry[]): { tone: StatusTone; text: string; count: number }[] {
  const found = new Map<string, { tone: StatusTone; text: string; count: number }>();
  for (const { tone, text } of entries) {
    const key = JSON.stringify([tone, text]);
    const group = found.get(key) ?? { tone, text, count: 0 };
    group.count += 1;
    found.set(key, group);
  }
  return [...found.values()];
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

  private title(): string {
    const { block, env } = this.props;
    return block.title ?? tableOfSource(env.screens, block.source)?.label ?? env.t("editor.kind.status");
  }

  private read(): string | undefined {
    if (this.state.status !== "ready") return undefined;
    const { block, env } = this.props;
    const entries = statusEntries(block, this.filtered().rows, env);
    const summary = counts(entries).map(({ text, count }) => env.t("status.read_part", { text, count }));
    const said = env.t("status.read", { title: this.title(), summary: summary.length === 0 ? env.t("empty.rows").replace(/\.$/u, "") : summary.join(", ") });
    return this.state.cut === true ? `${said} ${this.cutText()}` : said;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { rows, ignored } = this.filtered();
    const entries = statusEntries(block, rows, env);
    const shown = entries.slice(0, block.limit ?? DEFAULT_LIMIT);
    const more = shown.length < entries.length ? [env.t("status.shown", { shown: shown.length, total: entries.length })] : [];
    const body =
      this.stateView() ??
      (entries.length === 0
        ? html`<${Empty} text=${env.t(this.state.rows.length === 0 ? "empty.rows" : "empty.filter")} />`
        : html`<ul class="pb-state-counts">
              ${counts(entries).map(({ tone, text, count }) => html`<li key=${`${tone}-${text}`}><${ToneMark} tone=${tone} />${env.t("status.read_part", { text, count })}</li>`)}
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
