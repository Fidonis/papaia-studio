/** Heading, text and key-figure blocks. */
import type { ComponentChild } from "preact";

import type { HeadingBlock, KpiBlock, TextBlock } from "../types.js";
import { html, uid, type Env } from "./env.js";
import { aggregate, formatKpi } from "./format.js";
import { measureOf, SourceBlock, type SourceState } from "./source-block.js";

export function Heading({ block, env }: { block: HeadingBlock; env: Env }): ComponentChild {
  const level = block.level ?? 2;
  return html`<${env.heading(level)} class=${`pb-heading pb-heading-${String(level)}`}>${block.text}<//>`;
}

/** Plain text: blank lines separate paragraphs, single line breaks are kept. */
export function Text({ block }: { block: TextBlock; env: Env }): ComponentChild {
  const paragraphs = block.text
    .split(/\n\s*\n/u)
    .map((p) => p.trim())
    .filter((p) => p !== "");
  return html`<div class="pb-text">${paragraphs.map((p) => html`<p>${p}</p>`)}</div>`;
}

export class Kpi extends SourceBlock<KpiBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly labelId = uid("kpi");

  override render(): ComponentChild {
    const { block, env } = this.props;
    const pending = this.stateView();
    // A Data metric is one measure: its key figure is the sum over the groups.
    const meta = this.state.meta;
    const value = aggregate(this.state.rows, block.aggregate ?? (meta === undefined ? "count" : "sum"), block.field ?? measureOf(meta));
    return html`<section class="pb-card pb-kpi" aria-labelledby=${this.labelId}>
      <${env.heading(1)} class="pb-kpi-label" id=${this.labelId}>${block.label}<//>
      ${pending ??
      html`<p class="pb-kpi-value">${value === undefined ? env.t("kpi.none") : formatKpi(value, block.format ?? "number", block.unit, env.locale)}</p>`}
      ${this.dataFacts()}
    </section>`;
  }
}
