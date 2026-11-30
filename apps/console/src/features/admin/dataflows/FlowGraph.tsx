/**
 * Layered flow diagram ("Sankey-like") in inline SVG.
 *
 * Nodes sit in columns; links connect nodes of neighbouring columns with a
 * band whose width follows the link's weight. The band colour states the risk
 * (violation, risky, blocked, ok), and the risk is also written in the link's
 * tooltip and in the matrix table next to the diagram, so colour is never the
 * only carrier (WCAG 1.4.1).
 *
 * The SVG is hidden from assistive technology: the matrix table and the flow
 * list on the same page carry the information and are keyboard operable.
 * Pointer users may click a band to drill down; it calls the same handler as
 * the table's buttons.
 */
import type { ReactNode } from "react";

import { cx } from "../../../lib/cx";
import type { FlowRisk } from "./flows";

export interface GraphNode {
  readonly id: string;
  readonly label: string;
  /** Second line (class name, kind). */
  readonly sublabel?: string;
  /** Extra class for colouring (e.g. `dc-personal`). */
  readonly tone?: string;
}

export interface GraphLink {
  readonly id: string;
  readonly from: string;
  readonly to: string;
  readonly weight: number;
  readonly risk: FlowRisk;
  readonly title: string;
}

export interface FlowGraphProps {
  readonly columns: readonly (readonly GraphNode[])[];
  readonly links: readonly GraphLink[];
  readonly onSelect?: (link: GraphLink) => void;
  readonly selected?: string | null;
  readonly height?: number;
}

const WIDTH = 760;
const NODE_W = 150;
const GAP = 10;

interface Placed {
  readonly node: GraphNode;
  readonly x: number;
  readonly y: number;
  readonly h: number;
}

/** Node positions: each column spread over the height, node height by total weight. */
export function layout(columns: readonly (readonly GraphNode[])[], links: readonly GraphLink[], height: number): Map<string, Placed> {
  const weight = new Map<string, number>();
  for (const l of links) {
    weight.set(`out:${l.from}`, (weight.get(`out:${l.from}`) ?? 0) + l.weight);
    weight.set(`in:${l.to}`, (weight.get(`in:${l.to}`) ?? 0) + l.weight);
  }
  const placed = new Map<string, Placed>();
  const step = columns.length > 1 ? (WIDTH - NODE_W) / (columns.length - 1) : 0;
  columns.forEach((column, ci) => {
    const sizes = column.map((n) => Math.max(1, weight.get(`out:${n.id}`) ?? 0, weight.get(`in:${n.id}`) ?? 0));
    const total = sizes.reduce((a, b) => a + b, 0);
    const usable = Math.max(20, height - GAP * Math.max(0, column.length - 1));
    let y = 0;
    column.forEach((node, ni) => {
      const h = Math.max(22, ((sizes[ni] ?? 1) / Math.max(1, total)) * usable);
      placed.set(node.id, { node, x: ci * step, y, h });
      y += h + GAP;
    });
  });
  return placed;
}

export function FlowGraph({ columns, links, onSelect, selected = null, height: requested }: FlowGraphProps): ReactNode {
  const rows = Math.max(1, ...columns.map((c) => c.length));
  const height = requested ?? Math.max(160, rows * 44);
  const placed = layout(columns, links, height);
  // Running offsets so bands leave and enter nodes stacked, not on top of each other.
  const outOffset = new Map<string, number>();
  const inOffset = new Map<string, number>();
  const totals = new Map<string, number>();
  for (const l of links) {
    totals.set(`out:${l.from}`, (totals.get(`out:${l.from}`) ?? 0) + l.weight);
    totals.set(`in:${l.to}`, (totals.get(`in:${l.to}`) ?? 0) + l.weight);
  }
  const bottom = Math.max(height, ...[...placed.values()].map((p) => p.y + p.h));
  return (
    <div className="flow-graph">
      <svg viewBox={`0 0 ${String(WIDTH)} ${String(bottom)}`} className="flow-graph__svg" aria-hidden="true">
        {links.map((l) => {
          const a = placed.get(l.from);
          const b = placed.get(l.to);
          if (a === undefined || b === undefined) return null;
          const aw = (l.weight / Math.max(1, totals.get(`out:${l.from}`) ?? 1)) * a.h;
          const bw = (l.weight / Math.max(1, totals.get(`in:${l.to}`) ?? 1)) * b.h;
          const ay = a.y + (outOffset.get(l.from) ?? 0) + aw / 2;
          const by = b.y + (inOffset.get(l.to) ?? 0) + bw / 2;
          outOffset.set(l.from, (outOffset.get(l.from) ?? 0) + aw);
          inOffset.set(l.to, (inOffset.get(l.to) ?? 0) + bw);
          const x1 = a.x + NODE_W;
          const x2 = b.x;
          const mid = (x1 + x2) / 2;
          return (
            <path
              key={l.id}
              d={`M${x1.toFixed(1)},${ay.toFixed(1)} C${mid.toFixed(1)},${ay.toFixed(1)} ${mid.toFixed(1)},${by.toFixed(1)} ${x2.toFixed(1)},${by.toFixed(1)}`}
              className={cx("flow-graph__link", `flow-graph__link--${l.risk}`, selected === l.id && "is-selected", onSelect !== undefined && "is-interactive")}
              strokeWidth={Math.max(2, Math.min(aw, bw))}
              onClick={onSelect === undefined ? undefined : () => { onSelect(l); }}
            >
              <title>{l.title}</title>
            </path>
          );
        })}
        {[...placed.values()].map((p) => (
          <g key={p.node.id} transform={`translate(${p.x.toFixed(1)},${p.y.toFixed(1)})`}>
            <rect width={NODE_W} height={p.h} rx={6} className={cx("flow-graph__node", p.node.tone !== undefined && `flow-graph__node--${p.node.tone}`)} />
            <text x={8} y={Math.min(p.h / 2, 16) + 4} className="flow-graph__label">
              {p.node.label.length > 22 ? `${p.node.label.slice(0, 21)}…` : p.node.label}
            </text>
            {p.node.sublabel === undefined || p.h < 36 ? null : (
              <text x={8} y={Math.min(p.h / 2, 16) + 20} className="flow-graph__sublabel">
                {p.node.sublabel.length > 26 ? `${p.node.sublabel.slice(0, 25)}…` : p.node.sublabel}
              </text>
            )}
          </g>
        ))}
      </svg>
    </div>
  );
}
